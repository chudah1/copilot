"""A next check is a private note, separate from the research snapshot and subscriptions."""
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

from app.models import ResearchFollow, User
from app.services import research_follows
from app.services.auth import create_access_token
from app.services.following_email import render_following
from app.sqlite_dev_compat import ensure_sqlite_dev_compatibility
from tests.test_quarterly_research import payload
from tests.test_research_follows import URL as FOLLOWING
from tests.test_research_idea_tracks import SHIP, detail, filings
from tests.test_saved_research_ideas import IDEA, URL as IDEAS


async def test_next_check_stays_with_the_saved_idea_across_follow_changes(client, auth_headers, detail, filings):
    note = "Check operating margin after freight rates rise."
    path = detail + "/next-check"
    saved = await client.put(path, headers=auth_headers, json={"next_check": f"  {note}  "})
    assert saved.status_code == 200, saved.text
    assert saved.json()["next_check"] == note and saved.json()["idea"] == IDEA
    assert "no-store" in saved.headers["cache-control"]
    filings.assert_not_awaited()
    followed = await client.put(detail + "/follow", headers=auth_headers, json={"selections": [SHIP]})
    assert followed.json()["next_check"] == note
    await client.delete(detail + "/follow", headers=auth_headers)
    [item] = (await client.get(IDEAS, headers=auth_headers)).json()
    assert item == (await client.get(detail, headers=auth_headers)).json()
    assert item["next_check"] == note and item["tracks"] == []
    cleared = await client.put(path, headers=auth_headers, json={"next_check": None})
    assert cleared.json()["next_check"] is None
    assert (await client.get(detail, headers=auth_headers)).json().get("next_check") is None


async def test_follow_returns_the_note_edited_while_loading_filings(client, auth_headers, detail, filings):
    note = {"next_check": "Compare cash from operations."}

    async def edit_during_lookup(ticker):
        updated = await client.put(detail + "/next-check", headers=auth_headers, json=note)
        assert updated.status_code == 200
        return "1", {**payload(), "entityName": "Shipping Co"}

    filings.side_effect = edit_during_lookup
    response = await client.put(detail + "/follow", headers=auth_headers, json={"selections": [SHIP]})
    assert response.status_code == 200 and response.json().get("next_check") == note["next_check"]


@pytest.fixture
async def company(client, auth_headers, monkeypatch):
    monkeypatch.setattr(research_follows, "get_company_facts", AsyncMock(return_value=("1", payload())))
    result = await client.post(FOLLOWING, headers=auth_headers, json={"ticker": "TEST"})
    assert result.status_code == 200
    return result.json()


async def test_company_next_check_survives_refresh_and_review_but_is_not_emailed(
    client, auth_headers, company, db, test_user, job_session_factory, monkeypatch,
):
    note = "Revisit after Q4 earnings."
    path = FOLLOWING + "/TEST/next-check"
    saved = await client.put(path, headers=auth_headers, json={"next_check": note})
    assert saved.status_code == 200, saved.text
    assert saved.json() == {**company, "next_check": note}
    assert "no-store" in saved.headers["cache-control"]
    monkeypatch.setattr(research_follows, "async_session", job_session_factory)
    await research_follows.refresh_follows()
    listing = await client.get(FOLLOWING, headers=auth_headers)
    assert "no-store" in listing.headers["cache-control"]
    [row] = listing.json()
    assert row["next_check"] == note and row["checked_at"] > company["checked_at"]
    reviewed = await client.post(FOLLOWING + "/TEST/review", headers=auth_headers, json={"checked_at": row["checked_at"]})
    assert reviewed.json() == row
    follow = await db.get(ResearchFollow, (test_user.id, "TEST"))
    assert follow.next_check == note and note not in render_following([follow])[2]
    cleared = await client.put(path, headers=auth_headers, json={"next_check": "  "})
    assert cleared.json()["next_check"] is None
    assert (await client.get(FOLLOWING, headers=auth_headers)).json()[0]["next_check"] is None


async def test_only_the_owner_can_edit_and_the_note_never_enters_the_snapshot(
    client, auth_headers, db, company, detail, filings,
):
    other = User(email="another-owner@example.test", password_hash="unused")
    db.add(other)
    await db.commit()
    other_headers = {"Authorization": f"Bearer {create_access_token(str(other.id))}"}
    body = {"next_check": "Private account note"}
    for entity in (detail, FOLLOWING + "/TEST"):
        path = entity + "/next-check"
        assert (await client.put(path, headers=auth_headers, json=body)).status_code == 200
        assert (await client.put(path, json=body)).status_code == 403
        assert (await client.put(path, headers=other_headers, json={"next_check": None})).status_code == 404
    assert (await client.get(IDEAS, headers=other_headers)).json() == []
    assert (await client.get(FOLLOWING, headers=other_headers)).json() == []
    assert (await client.get(detail, headers=auth_headers)).json()["next_check"] == body["next_check"]
    assert (await client.get(FOLLOWING, headers=auth_headers)).json()[0]["next_check"] == body["next_check"]
    other_idea = (await client.post(IDEAS, headers=other_headers, json={"idea": IDEA})).json()
    assert other_idea.get("next_check") is None and other_idea["idea"] == IDEA
    other_company = (await client.post(FOLLOWING, headers=other_headers, json={"ticker": "TEST"})).json()
    assert other_company["next_check"] is None
    filings.assert_not_awaited()


async def test_invalid_next_checks_cannot_overwrite_an_existing_note(client, auth_headers, detail, company):
    for entity in (detail, FOLLOWING + "/TEST"):
        path = entity + "/next-check"
        note = {"next_check": "x" * 240}
        assert (await client.put(path, headers=auth_headers, json=note)).status_code == 200
        for bad in ({}, {**note, "tracks": []}, {"next_check": 3}, {"next_check": "x" * 241},
                    {"next_check": "a\r\nb"}, {"next_check": "a\u2028b"}, {"next_check": "a\x00b"}):
            response = await client.put(path, headers=auth_headers, json=bad)
            assert response.status_code == 422, response.text
        current = ((await client.get(detail, headers=auth_headers)).json() if entity == detail
                   else (await client.get(FOLLOWING, headers=auth_headers)).json()[0])
        assert current["next_check"] == note["next_check"]
        replaced = await client.put(path, headers=auth_headers, json={"next_check": "New question"})
        assert replaced.json()["next_check"] == "New question"
    assert (await client.get(detail, headers=auth_headers)).json()["next_check"] == "New question"
    assert (await client.get(FOLLOWING, headers=auth_headers)).json()[0]["next_check"] == "New question"


def test_add_next_check_to_existing_ideas_and_follows_without_losing_data(monkeypatch):
    scripts = ScriptDirectory(str(Path(__file__).resolve().parents[1] / "alembic"))
    migration = scripts.get_revision("20261231_next_check").module
    tables = ("research_follows", "saved_research_ideas")
    with create_engine("sqlite:///:memory:").begin() as conn:
        for table in tables:
            conn.execute(text(f"CREATE TABLE {table} (user_id TEXT PRIMARY KEY)"))
            conn.execute(text(f"INSERT INTO {table} VALUES ('owner')"))
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
        migration.upgrade()
        migration.upgrade()
        for table in tables:
            assert conn.execute(text(f"SELECT user_id, next_check FROM {table}")).one() == ("owner", None)
        migration.downgrade()
        for table in tables:
            assert [c["name"] for c in inspect(conn).get_columns(table)] == ["user_id"]
        ensure_sqlite_dev_compatibility(conn)
        ensure_sqlite_dev_compatibility(conn)
        for table in tables:
            assert conn.execute(text(f"SELECT user_id, next_check FROM {table}")).one() == ("owner", None)
