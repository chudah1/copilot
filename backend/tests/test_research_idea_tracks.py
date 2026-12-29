from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, select, text

from app.limiter import limiter
from app.models import Holding, IdeaTrack, MonitoringEvent, ResearchFollow, Thesis, User, UserNotification
from app.models.saved_research_idea import SavedResearchIdea
from app.schemas.research_idea import ResearchIdea
from app.services.auth import create_access_token
from app.services.research_receipt import with_receipt
from tests.test_quarterly_research import payload
from tests.test_saved_research_ideas import IDEA, URL

SHIP = {"ticker": "SHIP", "key": "revenue", "period": "ttm"}
SHOP = {"ticker": "SHOP", "key": "operating_margin", "period": "annual"}


@pytest.fixture
def filings(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)
    names = {c["ticker"]: c["name"] for c in IDEA["companies"]}
    fetch = AsyncMock(side_effect=lambda ticker: (
        "1" if ticker == "SHIP" else "2", {**payload(), "entityName": names[ticker]},
    ))
    monkeypatch.setattr("app.routes.research_ideas.get_company_facts", fetch)
    return fetch


@pytest.fixture
async def detail(client, auth_headers, filings):
    saved = (await client.post(URL, headers=auth_headers, json={"idea": IDEA})).json()
    return f"{URL}/{saved['id']}"


async def test_owner_only_and_no_provider_lookup_for_other_users(client, detail, filings, db):
    other = User(email="other@example.com", password_hash="unused")
    db.add(other)
    await db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(str(other.id))}"}
    for method, path, body in (
        ("PUT", "/follow", {"selections": [SHIP]}),
        ("DELETE", "/follow", None),
        ("POST", "/review", {"items": [{"ticker": "SHIP", "checked_at": "2025-01-01T00:00:00Z"}]}),
    ):
        assert (await client.request(method, detail + path, json=body)).status_code == 403
        assert (await client.request(method, detail + path, json=body, headers=headers)).status_code == 404
    filings.assert_not_awaited()


async def test_follow_is_private_to_the_idea_and_stop_keeps_the_snapshot(client, detail, auth_headers, db):
    original = (await client.get(detail, headers=auth_headers)).json()
    follow = detail + "/follow"
    result = await client.put(follow, headers=auth_headers, json={"selections": [SHOP, SHIP]})
    assert result.status_code == 200, result.text
    assert "no-store" in result.headers["cache-control"]
    saved = result.json()
    ship, shop = saved["tracks"]
    assert set(ship) == {"ticker", "reviewed", "latest", "checked_at"}
    assert ship["ticker"] == "SHIP" and ship["reviewed"] == ship["latest"]
    assert ship["latest"]["value"] == 500 and ship["latest"]["period"] == "ttm"
    assert all(s["url"].startswith("https://www.sec.gov/Archives/edgar/data/1/") for s in ship["latest"]["sources"])
    assert shop["ticker"] == "SHOP" and shop["latest"]["key"] == "operating_margin"
    assert shop["latest"]["period"] == "annual" and shop["latest"]["value"] == 20
    assert (await client.get(detail, headers=auth_headers)).json() == saved
    assert (await client.get(URL, headers=auth_headers)).json() == [saved]
    assert (await client.post(URL, headers=auth_headers, json={"idea": IDEA})).json() == saved
    for model in (Holding, ResearchFollow, Thesis, MonitoringEvent, UserNotification):
        assert await db.scalar(select(model)) is None
    assert (await client.delete(follow, headers=auth_headers)).json() == original
    assert (await client.get(detail, headers=auth_headers)).json() == original
    assert await db.scalar(select(IdeaTrack)) is None
    await client.put(follow, headers=auth_headers, json={"selections": [SHIP]})
    assert (await client.delete(detail, headers=auth_headers)).status_code == 204
    assert await db.scalar(select(IdeaTrack)) is None  # SQLite without FK enforcement


async def test_distinct_company_subset_and_server_verified_figures_only(client, auth_headers, detail, filings):
    follow = detail + "/follow"
    for selections in (
        [], [SHIP, {**SHIP, "period": "annual"}], [SHIP, {**SHOP, "ticker": "OTHER"}],
        [{**SHIP, "period": "quarterly"}], [{**SHIP, "key": "current_ratio"}],
        [{**SHIP, "value": 999}], [{**SHOP, "sources": []}],
    ):
        result = await client.put(follow, headers=auth_headers, json={"selections": selections})
        assert result.status_code == 422, result.text
    filings.assert_not_awaited()

    saved = (await client.put(follow, headers=auth_headers, json={"selections": [SHIP]})).json()
    change = {"selections": [{**SHIP, "period": "annual"}, SHOP]}
    nonfinite = payload()
    nonfinite["entityName"] = "Store Co"
    for row in nonfinite["facts"]["us-gaap"]["OperatingIncomeLoss"]["units"]["USD"]:
        row["val"] = float("inf")
    for bad, code in (
        (None, 422), (("2", {}), 422), (("2", nonfinite), 422),
        (("2", {**payload(), "cik": 3}), 422), (TimeoutError(), 503),
    ):
        filings.side_effect = [("1", payload()), bad]
        result = await client.put(follow, headers=auth_headers, json=change)
        assert result.status_code == code, result.text
        assert (await client.get(detail, headers=auth_headers)).json() == saved


async def test_do_not_follow_a_reassigned_ticker_in_a_saved_guide(client, auth_headers, filings):
    first, second = IDEA["companies"]
    filing = "https://www.sec.gov/Archives/edgar/data/3/000000000325000001/ship.htm"
    idea = {**IDEA, "companies": [{**first, "filing_url": filing}, second]}
    saved = (await client.post(URL, headers=auth_headers, json={"idea": idea})).json()
    follow = f"{URL}/{saved['id']}/follow"
    result = await client.put(follow, headers=auth_headers, json={"selections": [SHIP]})
    assert result.status_code == 422


@pytest.mark.parametrize("mode", ["generated", "web", "market", "filing"])
async def test_first_follow_and_refollow_use_the_original_company(client, auth_headers, filings, mode):
    company = {**IDEA["companies"][0], "cik": "3"}
    answer = {**IDEA, "mode": mode, "companies": [company]}
    if mode != "generated":
        url = {
            "web": "https://news.example.com/earnings",
            "market": "https://www.alphavantage.co/documentation/#dailyadj",
            "filing": "https://www.sec.gov/Archives/edgar/data/3/000000000325000001/ship.htm",
        }[mode]
        answer.update(checked_on="2025-04-10", sources=[{"title": "SHIP · Filed", "url": url}])
    signed = with_receipt(ResearchIdea.model_validate(answer)).model_dump(exclude_none=True)
    result = await client.post(URL, headers=auth_headers, json={"idea": signed})
    assert result.status_code == 200, result.text
    follow = f"{URL}/{result.json()['id']}/follow"
    request = {"selections": [SHIP]}
    assert (await client.put(follow, headers=auth_headers, json=request)).status_code == 422
    filings.side_effect = [("0003", {**payload(), "entityName": "Renamed Inc."})]
    assert (await client.put(follow, headers=auth_headers, json=request)).status_code == 200
    assert (await client.delete(follow, headers=auth_headers)).status_code == 200
    filings.side_effect = [("1", {**payload(), "entityName": company["name"]})]
    assert (await client.put(follow, headers=auth_headers, json=request)).status_code == 422


async def test_legacy_filing_answer_is_pinned_by_each_tickers_own_sources(client, auth_headers, filings):
    idea = ResearchIdea.model_validate({
        **IDEA, "mode": "filing", "checked_on": "2025-04-10",
        "sources": [
            {"title": f"{ticker} · Filed 10 Apr 2025",
             "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/000000000325000001/report.htm"}
            for ticker, cik in [("SHOP", "2"), ("SHIP", "3")]
        ],
    })
    signed = with_receipt(idea).model_dump(exclude_none=True)
    saved = (await client.post(URL, headers=auth_headers, json={"idea": signed})).json()
    follow = f"{URL}/{saved['id']}/follow"
    assert (await client.put(follow, headers=auth_headers, json={"selections": [SHOP, SHIP]})).status_code == 422
    assert (await client.get(f"{URL}/{saved['id']}", headers=auth_headers)).json()["tracks"] == []
    assert (await client.put(follow, headers=auth_headers, json={"selections": [SHOP]})).status_code == 200


async def test_unpinned_legacy_answer_needs_a_matching_issuer_name(client, auth_headers, filings, db, test_user):
    saved = SavedResearchIdea(user_id=test_user.id, question_key="legacy", idea={**IDEA, "mode": "generated"})
    db.add(saved)
    await db.commit()
    detail = f"{URL}/{saved.id}"
    assert (await client.get(detail, headers=auth_headers)).json()["idea"] == saved.idea
    follow = detail + "/follow"
    for name, status in [("Replacement Inc.", 422), (None, 422), ("SHIPPING COMPANY", 200)]:
        filings.side_effect = [("1", {**payload(), "entityName": name})]
        result = await client.put(follow, headers=auth_headers, json={"selections": [SHIP]})
        assert result.status_code == status, result.text


async def test_only_changed_selections_reset_their_own_baseline(client, auth_headers, detail, filings, db):
    follow = detail + "/follow"
    await client.put(follow, headers=auth_headers, json={"selections": [SHIP, SHOP]})
    ship = await db.scalar(select(IdeaTrack).where(IdeaTrack.ticker == "SHIP"))
    ship.latest = {**ship.reviewed, "value": 750}
    ship.notified = {**ship.reviewed, "value": 640}
    ship.failed_at = ship.checked_at + timedelta(hours=1)
    await db.commit()
    before = (await client.get(detail, headers=auth_headers)).json()
    filings.reset_mock()
    repeated = await client.put(follow, headers=auth_headers, json={"selections": [SHOP, SHIP]})
    assert repeated.json() == before
    filings.assert_not_awaited()

    changed = await client.put(follow, headers=auth_headers, json={"selections": [SHIP, {**SHOP, "key": "revenue"}]})
    filings.assert_awaited_once_with("SHOP")
    first, second = changed.json()["tracks"]
    assert first == before["tracks"][0]
    assert second["latest"] == second["reviewed"] and second["reviewed"]["value"] == 460
    subset = await client.put(follow, headers=auth_headers, json={"selections": [SHIP]})
    assert subset.json()["tracks"] == [first]
    await db.refresh(ship)
    assert ship.notified["value"] == 640
    assert (await db.scalars(select(IdeaTrack.ticker))).all() == ["SHIP"]


async def test_review_is_atomic_and_requires_the_exact_observed_changes(client, auth_headers, detail, db):
    review = detail + "/review"
    saved = (await client.put(detail + "/follow", headers=auth_headers, json={"selections": [SHIP, SHOP]})).json()
    items = [{"ticker": t["ticker"], "checked_at": t["checked_at"]} for t in saved["tracks"]]
    ship, shop = (await db.scalars(select(IdeaTrack).order_by(IdeaTrack.ticker))).all()
    ship.latest = {**ship.reviewed, "period_end": "2025-06-30"}
    await db.commit()
    assert (await client.post(review, headers=auth_headers, json={"items": items[:1]})).status_code == 409
    ship.latest = {**ship.latest, "value": 600}
    shop.latest = {**shop.reviewed, "value": 22}
    shop.checked_at += timedelta(hours=1)
    await db.commit()
    assert (await client.post(review, headers=auth_headers, json={"items": items})).status_code == 409
    before = (await client.get(detail, headers=auth_headers)).json()["tracks"]
    assert before[0]["reviewed"]["value"] == 500
    result = await client.post(review, headers=auth_headers, json={"items": items[:1]})
    first, second = result.json()["tracks"]
    assert first["reviewed"] == first["latest"] == before[0]["latest"]
    assert second == before[1]
    await db.refresh(ship)
    await db.refresh(shop)
    assert ship.notified == ship.reviewed and shop.notified == shop.reviewed != shop.latest
    assert (await client.post(review, headers=auth_headers, json={"items": items[:1]})).status_code == 409


async def test_in_flight_reconfiguration_cannot_restore_an_unfollow(client, auth_headers, detail, filings):
    follow = detail + "/follow"
    await client.put(follow, headers=auth_headers, json={"selections": [SHIP]})

    async def unfollow_during_fetch(ticker):
        assert (await client.delete(follow, headers=auth_headers)).status_code == 200
        return "2", {**payload(), "entityName": "Store Co"}

    filings.side_effect = unfollow_during_fetch
    result = await client.put(follow, headers=auth_headers, json={"selections": [SHIP, SHOP]})
    assert result.status_code == 409, result.text
    assert (await client.get(detail, headers=auth_headers)).json()["tracks"] == []


def test_tracks_migration_cascades_and_downgrade_keeps_saved_ideas(monkeypatch):
    scripts = ScriptDirectory(str(Path(__file__).resolve().parents[1] / "alembic"))
    saved = scripts.get_revision("20261226_saved_research_ideas").module
    tracks = scripts.get_revision("20261226_research_idea_tracks").module
    assert tracks.down_revision == saved.revision
    with create_engine("sqlite:///:memory:").begin() as conn:
        conn.execute(text("PRAGMA foreign_keys = ON"))
        conn.execute(text("CREATE TABLE users (id VARCHAR(36) PRIMARY KEY)"))
        conn.execute(text("INSERT INTO users VALUES ('owner'), ('other')"))
        for migration in (saved, tracks):
            monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
            migration.upgrade()
        tracks.upgrade()
        assert ["ticker"] in [index["column_names"] for index in inspect(conn).get_indexes("research_idea_tracks")]
        conn.execute(text(
            "INSERT INTO saved_research_ideas (id, user_id, question_key, idea) "
            "VALUES ('1', 'owner', 'key', '{}'), ('2', 'other', 'key', '{}')"
        ))
        conn.execute(text(
            "INSERT INTO research_idea_tracks (idea_id, ticker, cik, reviewed, notified, checked_at) "
            "SELECT id, 'SHIP', '1', '{}', '{}', CURRENT_TIMESTAMP FROM saved_research_ideas"
        ))
        conn.execute(text("DELETE FROM users WHERE id = 'owner'"))
        assert conn.scalars(text("SELECT idea_id FROM research_idea_tracks")).all() == ["2"]
        tracks.downgrade()
        assert not inspect(conn).has_table("research_idea_tracks")
        assert conn.scalar(text("SELECT user_id FROM saved_research_ideas")) == "other"
