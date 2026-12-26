"""Decision telemetry measures browser milestones, never account histories."""
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, select, text

from app.config import settings
from app.limiter import limiter
from app.models.activation import Activation
from app.models.coverage_pass import CoveragePass
from app.services.activation import activation_report, purge_activations, record
from app.sqlite_dev_compat import ensure_sqlite_dev_compatibility
from tests.test_activation import DAY, INGEST, MINUTE, REPORT, TOKEN
from tests.test_claim_review_routes import _seed
from tests.test_quarterly_review import _create_holding, _create_thesis


@pytest.fixture(autouse=True)
def metrics(monkeypatch):
    monkeypatch.setattr(settings, "metrics_token", "test-only")
    monkeypatch.setattr(limiter, "enabled", False)


def consent(visitor):
    return {"X-Penkeep-Usage": "decisions-v2", "X-Penkeep-Visitor": str(visitor)}


def test_migration_and_local_bootstrap_leave_existing_browsers_out_of_the_new_cohort(monkeypatch):
    path = Path(__file__).resolve().parents[1] / "alembic/versions/20261226_decision_metrics.py"
    spec = importlib.util.spec_from_file_location("decision_metrics", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with create_engine("sqlite:///:memory:").begin() as conn:
        conn.execute(text("CREATE TABLE activations (visitor_id TEXT PRIMARY KEY, visited_at DATETIME NOT NULL)"))
        conn.execute(text("INSERT INTO activations VALUES ('legacy', CURRENT_TIMESTAMP)"))
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
        migration.upgrade()
        migration.upgrade()
        assert conn.execute(text("SELECT decision_metrics, profile, decided_at FROM activations")).one() == (None,) * 3
        migration.downgrade()
        assert {c["name"] for c in inspect(conn).get_columns("activations")} == {"visitor_id", "visited_at"}
        ensure_sqlite_dev_compatibility(conn)
        ensure_sqlite_dev_compatibility(conn)
        assert conn.execute(text("SELECT decision_metrics, profile, decided_at FROM activations")).one() == (None,) * 3


async def test_only_fresh_opt_ins_can_be_segmented_and_product_actions_are_not_public(client, db, auth_headers):
    legacy, opted_in = uuid4(), uuid4()
    await client.post(INGEST, headers={"X-Penkeep-Visitor": str(legacy)}, json={"stage": "visit"})
    path = "/api/onboarding/profile"
    body = {"investor_profile": "thesis_driven"}
    for extra in ({"DNT": "1"}, {"Sec-GPC": "1"}, {"X-Penkeep-Usage": "allow"},
                  {"X-Penkeep-Visitor": "invalid"}, consent(legacy)):
        assert (await client.post(path, headers=auth_headers | consent(uuid4()) | extra, json=body)).status_code == 200
    assert (await db.scalars(select(Activation.visitor_id))).all() == [legacy]
    for stage in ("profile", "monitored", "evidence_reviewed", "decided", "followup_closed"):
        assert (await client.post(INGEST, headers=consent(opted_in), json={"stage": stage})).status_code == 422

    headers = auth_headers | consent(opted_in)
    await client.get("/api/onboarding/state", headers=headers)
    await client.post(path, headers=headers, json={"investor_profile": "hearsay_driven"})
    assert (await client.get(REPORT, headers=headers)).status_code == 403
    report = await client.get(REPORT, headers=TOKEN)
    assert report.headers["cache-control"] == "no-store"
    assert str(opted_in) not in report.text
    assert report.json()["visitors"] == 2
    loop = report.json()["decision_loop"]
    assert loop["all"]["visitors"] == loop["thesis_driven"]["visitors"] == 1
    assert loop["hearsay_driven"]["visitors"] == 0
    assert not ({"user_id", "ticker", "thesis_id", "holding_id", "notes"} & set(Activation.__table__.columns.keys()))


async def test_expired_browser_cannot_extend_or_update_its_record(db, monkeypatch, job_session_factory):
    monkeypatch.setattr("app.services.activation.async_session", job_session_factory)
    now, visitor = datetime.now(timezone.utc), uuid4()
    await record(db, visitor, "reason_saved", now - 91 * DAY, decisions=True)
    await record(db, visitor, "decided", now, decisions=True)
    await record(db, visitor, "monitored", now, decisions=True, check_finished=now)
    row = await db.get(Activation, visitor)
    assert row.monitored_at is row.decided_at is None
    assert (await activation_report(db, 90, now))["decision_loop"]["all"]["visitors"] == 0
    await purge_activations()
    assert await db.scalar(select(Activation.visitor_id)) is None


async def test_only_a_live_check_after_permission_counts_and_does_not_record_a_visit(
    client, db, auth_headers, test_user,
):
    holding, thesis, _ = await _seed(db, test_user)
    visitor = uuid4()
    now = datetime.now(timezone.utc)
    await record(db, visitor, "reason_saved", now - 8 * DAY, decisions=True)
    url = f"/api/monitoring/theses/{thesis.id}/coverage/passes?live_only=true&limit=1"
    headers = auth_headers | consent(visitor)
    for i, (trigger, status, age) in enumerate((
        ("check_now", "complete", 9), ("historical_audit", "complete", 7),
        ("monitoring_run", "unavailable", 6), ("check_now", "partial", 5),
        ("monitoring_run", "complete", 4),
    )):
        finished = now - age * DAY
        db.add(CoveragePass(thesis_id=thesis.id, holding_id=holding.id, run_id=str(i),
                            triggered_by=trigger, started_at=finished - MINUTE,
                            finished_at=finished, payload={"status": status}))
        await db.commit()
        assert (await client.get(url, headers=headers)).status_code == 200
        row = await db.get(Activation, visitor, populate_existing=True)
        assert (row.monitored_at is not None) == (i >= 3)
        if i == 3:
            first = row.monitored_at
        if i == 4:
            assert row.monitored_at == first
        assert row.returned_at is row.returned_after_save_at is None
    assert (await client.get(url, headers=auth_headers | consent(uuid4()))).status_code == 200
    assert (await db.scalars(select(Activation.visitor_id))).all() == [visitor]


async def test_reviewed_evidence_and_decision_share_a_sitting_but_rewrite_stays_open(
    client, db, auth_headers, test_user,
):
    _, thesis, event = await _seed(db, test_user)
    visitor = uuid4()
    headers = auth_headers | consent(visitor)
    url = f"/api/theses/{thesis.id}/claim-reviews"
    decision = {"status": "broken", "evidence_ids": []}
    payload = {"decisions": [decision], "thesis_action": "rewrite"}
    assert (await client.post(url, headers=headers, json=payload)).status_code == 400
    assert await db.get(Activation, visitor) is None
    decision["evidence_ids"] = [str(event.id)]
    assert (await client.post(url, headers=headers, json=payload)).status_code == 200
    row = await db.get(Activation, visitor)
    assert row.decided_at and row.evidence_reviewed_at == row.decided_at and row.followup_closed_at is None
    first = row.decided_at
    assert (await client.post(f"/api/theses/{thesis.id}/reaffirm", headers=headers)).status_code == 200
    await db.refresh(row)
    assert row.followup_closed_at >= first and row.decided_at == first


async def test_flagging_noise_is_a_review_but_not_a_decision_or_closure(client, db, auth_headers, test_user):
    _, _, event = await _seed(db, test_user)
    visitor = uuid4()
    response = await client.post(f"/api/monitoring/events/{event.id}/review", json={"action": "not_relevant"},
                                 headers=auth_headers | consent(visitor))
    assert response.status_code == 200
    row = await db.get(Activation, visitor)
    assert row.evidence_reviewed_at and row.decided_at is row.followup_closed_at is None


async def test_quarterly_uncertainty_counts_a_decision_not_a_closure(client, db, auth_headers, test_user):
    holding = await _create_holding(db, test_user, ticker="EXAMPLE")
    await _create_thesis(db, test_user, holding)
    await db.commit()
    visitor = uuid4()
    response = await client.post("/api/quarterly-review/current/respond", headers=auth_headers | consent(visitor),
                                 json={"holding_id": str(holding.id), "response": "not_sure"})
    assert response.status_code == 200
    row = await db.get(Activation, visitor)
    assert row.decided_at and row.evidence_reviewed_at is row.followup_closed_at is None
    response = await client.post("/api/quarterly-review/current/respond", headers=auth_headers | consent(visitor),
                                 json={"holding_id": str(holding.id), "response": "yes_absolutely"})
    assert response.status_code == 200
    await db.refresh(row)
    assert row.followup_closed_at >= row.decided_at and row.evidence_reviewed_at is None


async def test_complete_loop_and_mature_return_windows_have_distinct_denominators(db):
    now, first, other, recent = datetime.now(timezone.utc), uuid4(), uuid4(), uuid4()
    start = now - 10 * DAY
    await record(db, first, "profile", start, decisions=True, profile="hearsay_driven")
    await record(db, first, "reason_saved", start + MINUTE, decisions=True)
    await record(db, first, "monitored", start + 3 * MINUTE, decisions=True, check_finished=start + 2 * MINUTE)
    await record(db, first, "decided", start + 4 * MINUTE, decisions=True, also=("evidence_reviewed", "followup_closed"))
    await record(db, first, "visit", start + DAY + MINUTE, decisions=True)
    # Independent milestones mustn't be mistaken for a completed ordered loop.
    await record(db, other, "decided", start, decisions=True)
    await record(db, other, "reason_saved", start + MINUTE, decisions=True)
    await record(db, other, "visit", start + 7 * DAY + 2 * MINUTE, decisions=True)
    await record(db, recent, "reason_saved", now - timedelta(hours=1), decisions=True)
    await record(db, uuid4(), "reason_saved", now - 31 * DAY, decisions=True)
    loop = (await activation_report(db, 30, now))["decision_loop"]
    assert loop["all"] == {
        "visitors": 3, "activated": 3, "monitored": 1, "evidence_reviewed": 1, "decided": 2,
        "followup_closed": 1, "ordered_loop": 1,
        "seven_day_return_after_save": {"eligible": 2, "pending": 1, "returned": 1, "rate": 0.5},
    }
    assert loop["unknown"]["ordered_loop"] == 0
    assert loop["unknown"]["seven_day_return_after_save"]["rate"] == 0
    assert loop["hearsay_driven"]["seven_day_return_after_save"]["rate"] == 1
    assert loop["thesis_driven"]["seven_day_return_after_save"]["rate"] is None
