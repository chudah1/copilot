"""Only opted-in browsers contribute to aggregate weekly returns."""
import importlib.util
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, select, text

from app.config import settings
from app.limiter import limiter
from app.models.activation import Activation
from app.models import IdeaTrack, ResearchFollow
from app.services.activation import activation_report, record
from app.sqlite_dev_compat import ensure_sqlite_dev_compatibility
from tests.test_activation import DAY, INGEST, MINUTE, REPORT, TOKEN
from tests.test_claim_review_routes import _seed
from tests.test_quarterly_research import payload
from tests.test_research_follows import URL as FOLLOW
from tests.test_research_idea_tracks import SHIP, detail, filings


@pytest.fixture(autouse=True)
def metrics(monkeypatch):
    monkeypatch.setattr(settings, "metrics_token", "test-only")
    monkeypatch.setattr(limiter, "enabled", False)


def consent(visitor):
    return {"X-Penkeep-Usage": "returns-v3", "X-Penkeep-Visitor": str(visitor)}


def test_useful_return_migration_preserves_old_data_without_enrolling_anyone(monkeypatch):
    path = Path(__file__).resolve().parents[1] / "alembic/versions/20261231_useful_returns.py"
    spec = importlib.util.spec_from_file_location("useful_returns", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with create_engine("sqlite:///:memory:").begin() as conn:
        conn.execute(text("CREATE TABLE activations (visitor_id TEXT PRIMARY KEY, visited_at DATETIME NOT NULL)"))
        conn.execute(text("INSERT INTO activations VALUES ('legacy', CURRENT_TIMESTAMP)"))
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
        migration.upgrade()
        migration.upgrade()
        check = text("SELECT return_metrics, idea_followed_at, follow_weeks, idea_weeks, save_weeks FROM activations")
        assert conn.execute(check).one() == (None,) * 5
        migration.downgrade()
        assert {c["name"] for c in inspect(conn).get_columns("activations")} == {"visitor_id", "visited_at"}
        ensure_sqlite_dev_compatibility(conn)
        assert conn.execute(check).one() == (None,) * 5


async def test_week_one_distinguishes_useful_actions_from_reopens(client, db):
    now = datetime.now(timezone.utc)
    useful, passive, pending, legacy = (uuid4() for _ in range(4))
    for visitor in (useful, passive, pending, legacy):
        age = 2 if visitor == pending else 6
        await record(db, visitor, "followed", now - age * DAY, decisions=True, returns=visitor != legacy)
        await record(db, visitor, "visit", now - DAY, decisions=True, returns=visitor != legacy)
    for visitor in (useful, useful, pending, legacy):
        response = await client.post(INGEST, headers=consent(visitor), json={"stage": "comparison"})
        assert response.status_code == 204
    report = await activation_report(db, 30, now + DAY)
    assert report["seven_day_return"]["after_follow"]["returned"] == 3
    week = report["useful_returns"]["after_follow"]["week_1"]
    assert (week["eligible"], week["pending"], week["visited"]) == (2, 1, 2)
    assert (week["useful"], week["passive"], week["rate"], week["comparison"]) == (1, 1, .5, 1)
    assert report["useful_returns"]["after_save"]["week_1"]["rate"] is None


@pytest.mark.parametrize("failed", [False, True, "stale"])
async def test_first_idea_follow_has_its_own_clock_and_only_successful_reviews_count(client, auth_headers, db, detail, failed):
    visitor = uuid4()
    headers = auth_headers | consent(visitor)
    follow = detail + "/follow"
    response = await client.put(follow, json={"selections": [SHIP]}, headers=headers)
    assert response.status_code == 200
    [item] = response.json()["tracks"]
    report = (await client.get(REPORT, headers=TOKEN)).json()["useful_returns"]
    assert report["after_follow"]["week_1"]["pending"] == 0
    assert report["after_idea_follow"]["week_1"]["pending"] == 1
    # Storing the same choices from a different browser is not a new follow.
    await client.put(follow, json={"selections": [SHIP]}, headers=auth_headers | consent(uuid4()))
    now = datetime.now(timezone.utc)
    await record(db, visitor, "visit", now + DAY, returns=True)
    await record(db, visitor, "idea_followed", now + 5 * DAY, returns=True)
    report = await activation_report(db, 30, now + 8 * DAY)
    week = report["useful_returns"]["after_idea_follow"]["week_1"]
    assert (week["eligible"], week["pending"], week["passive"]) == (1, 0, 1)

    # Start a separate, mature saved-reason cohort to observe the review now.
    reviewer = uuid4()
    headers = auth_headers | consent(reviewer)
    await record(db, reviewer, "reason_saved", now - 4 * DAY, returns=True)
    review = detail + "/review"
    body = {"items": [{"ticker": item["ticker"], "checked_at": item["checked_at"]}]}
    assert (await client.post(review, headers=headers, json=body)).status_code == 409
    report = await activation_report(db, 30, now + 5 * DAY)
    assert report["useful_returns"]["after_save"]["week_1"]["useful"] == 0
    track = (await db.scalars(select(IdeaTrack))).one()
    track.latest = {**track.reviewed, "value": 600}
    if failed == "stale":
        track.checked_at = now - 3 * DAY
        body["items"][0]["checked_at"] = track.checked_at.isoformat()
    elif failed:
        track.failed_at = now
    await db.commit()
    assert (await client.post(review, headers=headers, json=body)).status_code == 200
    report = await activation_report(db, 30, now + 5 * DAY)
    week = report["useful_returns"]["after_save"]["week_1"]
    assert (week["useful"], week["update_reviewed"], week["visited"]) == (int(not failed),) * 3


@pytest.mark.parametrize("failed", [False, True, "stale"])
async def test_company_follow_noop_review_and_retries_do_not_inflate_returns(client, db, auth_headers, monkeypatch, failed):
    now = datetime.now(timezone.utc)
    visitor = uuid4()
    await record(db, visitor, "reason_saved", now - 5 * DAY, returns=True)
    headers = auth_headers | consent(visitor)
    monkeypatch.setattr("app.services.research_follows.get_company_facts", AsyncMock(return_value=("1", payload())))
    result = await client.post(FOLLOW, headers=headers, json={"ticker": "TEST"})
    checked = {"checked_at": result.json()["checked_at"]}
    review = FOLLOW + "/TEST/review"
    assert (await client.post(review, headers=headers, json=checked)).status_code == 200
    report = await activation_report(db, 30, now + 3 * DAY)
    assert report["useful_returns"]["after_follow"]["week_1"]["pending"] == 1
    assert report["useful_returns"]["after_save"]["week_1"]["useful"] == 0
    row = (await db.scalars(select(ResearchFollow))).one()
    row.latest = [{**figure, "value": figure["value"] + 1} for figure in row.latest]
    if failed == "stale":
        row.checked_at = now - 3 * DAY
        checked["checked_at"] = row.checked_at.isoformat()
    elif failed:
        row.failed_at = now
    await db.commit()
    assert (await client.post(review, headers=headers, json=checked)).status_code == 200
    retry = uuid4()
    await record(db, retry, "reason_saved", now - 5 * DAY, returns=True)
    assert (await client.post(review, headers=auth_headers | consent(retry), json=checked)).status_code == 200
    report = await activation_report(db, 30, now + 3 * DAY)
    week = report["useful_returns"]["after_save"]["week_1"]
    assert week["eligible"] == 2
    assert (week["visited"], week["update_reviewed"], week["useful"]) == (int(not failed),) * 3


async def test_return_clocks_measure_whole_weeks_once_without_absorbing_the_gaps(db):
    now, visitor = datetime.now(timezone.utc), uuid4()
    start = now - 28 * DAY
    await record(db, visitor, "followed", start, returns=True)
    await record(db, visitor, "idea_followed", start + 7 * DAY, returns=True)
    for age, action in [
        (DAY - MINUTE, "seen_gap"), (DAY, "seen_quiet"), (7 * DAY, "comparison"),
        (7 * DAY + MINUTE, "seen_update"), (14 * DAY, "decided"), (14 * DAY + MINUTE, "comparison"),
        (21 * DAY, "comparison"), (21 * DAY + MINUTE, "seen_gap"), (28 * DAY, "decided"),
    ]:
        await record(db, visitor, action, start + age, returns=True)
    report = await activation_report(db, 30, now)
    clocks = report["useful_returns"]
    w1, w2, w4 = (clocks["after_follow"][f"week_{week}"] for week in (1, 2, 4))
    assert (w1["seen_quiet"], w1["comparison"], w1["seen_gap"], w1["seen_update"]) == (1, 1, 0, 0)
    assert (w2["seen_update"], w2["comparison"], w2["decided"]) == (1, 0, 1)
    assert (w4["seen_gap"], w4["comparison"], w4["decided"]) == (1, 0, 1)
    assert all(week["useful"] == week["visited"] == 1 for week in (w1, w2, w4))
    assert clocks["after_idea_follow"]["week_1"]["seen_update"] == 0
    assert clocks["after_idea_follow"]["week_2"]["comparison"] == 1
    assert clocks["after_idea_follow"]["week_4"]["pending"] == 1


async def test_repeated_saves_do_not_restart_a_clock_or_erase_a_return(db):
    now, visitor = datetime.now(timezone.utc), uuid4()
    start = now - 29 * DAY
    for stage in ("followed", "reason_saved", "idea_followed"):
        await record(db, visitor, stage, start, returns=True)
    for week in (2, 8, 24):
        for event in ("visit", "seen_update", "seen_gap", "seen_quiet", "comparison", "update_reviewed", "decided"):
            await record(db, visitor, event, start + week * DAY, returns=True)
        for stage in ("followed", "reason_saved", "idea_followed", "decided"):
            await record(db, visitor, stage, start + week * DAY + MINUTE, returns=True)
    report = await activation_report(db, 30, now)
    assert report["seven_day_return"]["after_follow"]["returned"] == 1
    for clock in report["useful_returns"].values():
        for week in clock.values():
            assert week["eligible"] == week["useful"] == week["visited"] == 1
            assert week["seen_update"] == week["seen_gap"] == week["seen_quiet"] == 1
            assert week["comparison"] == week["update_reviewed"] == week["decided"] == 1
    assert report["decision_loop"]["all"]["decided"] == 1


async def test_expiry_limits_new_actions_even_if_follow_was_recent(db):
    now, visitor = datetime.now(timezone.utc), uuid4()
    await record(db, visitor, "visit", now - 90 * DAY, returns=True)
    await record(db, visitor, "followed", now - 7 * DAY, returns=True)
    for stage in ("comparison", "seen_update", "decided", "visit"):
        await record(db, visitor, stage, now, returns=True)
    report = await activation_report(db, 90, now)
    assert report["useful_returns"]["after_follow"]["week_1"]["visited"] == 0
    assert report["seven_day_return"]["after_follow"]["returned"] == 0


async def test_multiple_activities_count_once_and_decisions_require_a_committed_action(client, db, auth_headers, test_user):
    now, visitor = datetime.now(timezone.utc), uuid4()
    await record(db, visitor, "reason_saved", now - 2 * DAY, returns=True)
    await record(db, visitor, "decided", now - 2 * DAY, returns=True)
    headers = auth_headers | consent(visitor)
    _, thesis, _ = await _seed(db, test_user)
    assert (await client.post(f"/api/theses/{thesis.id}/reaffirm", headers=headers)).status_code == 200
    for stage in ("comparison", "seen_gap", "seen_quiet", "seen_update"):
        assert (await client.post(INGEST, json={"stage": stage}, headers=headers)).status_code == 204
    report = await activation_report(db, 30, now + 6 * DAY)
    week = report["useful_returns"]["after_save"]["week_1"]
    assert (week["useful"], week["decided"], week["comparison"], week["passive"]) == (1, 1, 1, 0)
    assert week["seen_update"] == week["seen_quiet"] == week["seen_gap"] == 1


async def test_new_events_require_fresh_consent_never_collect_payloads_or_upgrade_an_old_id(client, db):
    now, visitor, old = datetime.now(timezone.utc), uuid4(), uuid4()
    await record(db, visitor, "followed", now - 3 * DAY, returns=True)
    await record(db, old, "followed", now - 3 * DAY, decisions=True)
    for stage in ("idea_followed", "decided", "update_reviewed"):
        assert (await client.post(INGEST, headers=consent(visitor), json={"stage": stage})).status_code == 422
    assert (await client.post(INGEST, headers=consent(visitor),
                              json={"stage": "comparison", "ticker": "TEST"})).status_code == 422
    for headers in (consent(visitor) | {"DNT": "1"}, consent(visitor) | {"Sec-GPC": "1"},
                    consent(visitor) | {"X-Penkeep-Usage": "decisions-v2"}, consent(old),
                    {"X-Penkeep-Visitor": str(visitor)}, consent(uuid4()) | {"X-Penkeep-Usage": "allow"}):
        for stage in ("seen_update", "comparison"):
            assert (await client.post(INGEST, headers=headers, json={"stage": stage})).status_code == 204
    report = await activation_report(db, 30, now + 6 * DAY)
    assert report["visitors"] == 2
    week = report["useful_returns"]["after_follow"]["week_1"]
    assert (week["eligible"], week["useful"], week["seen_update"]) == (1, 0, 0)
    assert str(visitor) not in str(report)
    assert not ({"user_id", "ticker", "company", "question", "idea_id", "url", "thesis_id", "notes"}
                & set(Activation.__table__.columns.keys()))
