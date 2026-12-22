import logging
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.config import settings
from app.limiter import limiter
from app.models.activation import Activation
from app.services.activation import activation_report, purge_activations, record

INGEST = "/api/research/activation"
REPORT = "/api/monitoring/activation"
TOKEN = {"X-Metrics-Token": "test-only"}
DAY = timedelta(days=1)
MINUTE = timedelta(minutes=1)


@pytest.fixture(autouse=True)
def metrics(monkeypatch):
    monkeypatch.setattr(settings, "metrics_token", "test-only")
    monkeypatch.setattr(limiter, "enabled", False)


async def test_only_browser_stages_are_public_and_report_is_private(client):
    visitor = str(uuid4())
    headers = {"X-Penkeep-Visitor": visitor}
    for body in ({"stage": "signed_up"}, {"stage": "followed"}, {"stage": "reason_saved"},
                 {"stage": "visit", "ticker": "TEST"}):
        assert (await client.post(INGEST, headers=headers, json=body)).status_code == 422
    for stage in ("report", "research_started", "visit", "report"):
        assert (await client.post(INGEST, headers=headers, json={"stage": stage})).status_code == 204
    assert (await client.get(REPORT)).status_code == 403
    assert (await client.get(REPORT, headers={"X-Metrics-Token": "wrong"})).status_code == 403
    assert (await client.get(REPORT + "?days=91", headers=TOKEN)).status_code == 422
    result = await client.get(REPORT, headers=TOKEN)
    assert result.headers["cache-control"] == "no-store"
    assert visitor not in result.text
    assert result.json()["visitors"] == 1
    assert result.json()["milestones"] == {
        "research_started": 1, "report": 1, "signed_up": 0, "followed": 0, "reason_saved": 0,
    }


async def test_privacy_and_disabled_collection(client, db, monkeypatch):
    valid = {"X-Penkeep-Visitor": str(uuid4())}
    for headers in ({}, {"X-Penkeep-Visitor": "bad"}, valid | {"DNT": "1"}, valid | {"Sec-GPC": "1"}):
        assert (await client.post(INGEST, headers=headers, json={"stage": "visit"})).status_code == 204
    empty = (await client.get(REPORT, headers=TOKEN)).json()
    assert empty["visitors"] == 0
    assert all(step["conversion"] is None for step in empty["ordered_funnel"])
    assert all(group["rate"] is None for group in empty["seven_day_return"].values())
    for token in ("", "   "):
        monkeypatch.setattr(settings, "metrics_token", token)
        assert (await client.get(REPORT, headers=TOKEN)).status_code == 404
        assert (await client.post(INGEST, headers=valid, json={"stage": "visit"})).status_code == 204
    assert await db.scalar(select(Activation.visitor_id)) is None


async def test_timing_requires_explicit_choice_and_respects_privacy_signals(client, monkeypatch):
    url = "/api/research/timing"
    allow = {"X-Penkeep-Usage": "allow"}
    body = {"stage": "report", "elapsed_ms": 4000}
    with patch.object(logging.getLogger("uvicorn.error"), "info") as log:
        for headers in ({}, {"X-Penkeep-Usage": "decline"}, allow | {"DNT": "1"}, allow | {"Sec-GPC": "1"}):
            assert (await client.post(url, headers=headers, json=body)).status_code == 204
        assert (await client.post(url, headers=allow, json=body | {"ticker": "TEST"})).status_code == 422
        log.assert_not_called()
        assert (await client.post(url, headers=allow, json=body)).status_code == 204
        log.assert_called_once_with("research_timing stage=%s elapsed_ms=%d", "report", 4000)
        monkeypatch.setattr(settings, "metrics_token", "")
        assert (await client.post(url, headers=allow, json=body)).status_code == 204
        assert log.call_count == 1


async def test_ordered_funnel_is_distinct_from_independent_milestones(db):
    now = datetime.now(timezone.utc)
    first = now - 12 * DAY
    full, reversed_order, recent, old = (uuid4() for _ in range(4))
    for i, stage in enumerate(("visit", "research_started", "report", "follow_auth", "signed_up", "followed", "reason_saved")):
        await record(db, full, stage, first + i * MINUTE)
    await record(db, full, "visit", first + DAY - MINUTE)
    await record(db, full, "visit", first + DAY + 6 * MINUTE)
    await record(db, full, "followed", now)  # repeat action cannot change the order
    for i, stage in enumerate(("report", "reason_saved", "followed")):
        await record(db, reversed_order, stage, first + i * MINUTE)
    await record(db, reversed_order, "visit", first + 7 * DAY + 2 * MINUTE)
    await record(db, recent, "research_started", now - 2 * DAY)
    await record(db, recent, "follow_auth", now - 2 * DAY + MINUTE)
    await record(db, recent, "visit", now)
    await record(db, old, "report", now - 31 * DAY)
    await record(db, old, "visit", now)
    result = await activation_report(db, 30, now)
    assert result["visitors"] == 3
    assert result["follow_auth"] == {
        "sent_to_sign_in": 2, "signed_up_after": 1, "followed_after": 1, "conversion": 0.5,
    }
    assert result["milestones"] == {
        "research_started": 3, "report": 2, "signed_up": 1, "followed": 2, "reason_saved": 2,
    }
    assert result["ordered_funnel"] == [
        {"stage": "research_started", "count": 3, "lost": 0, "conversion": 1},
        {"stage": "report", "count": 2, "lost": 1, "conversion": 0.6667},
        {"stage": "followed", "count": 2, "lost": 0, "conversion": 1},
        {"stage": "reason_saved", "count": 1, "lost": 1, "conversion": 0.5},
    ]
    assert result["seven_day_return"] == {
        "after_visit": {"eligible": 2, "pending": 1, "returned": 1, "rate": 0.5},
        "after_follow": {"eligible": 2, "pending": 0, "returned": 2, "rate": 1},
        "after_save": {"eligible": 2, "pending": 0, "returned": 1, "rate": 0.5},
        "after_ordered_save": {"eligible": 1, "pending": 0, "returned": 1, "rate": 1},
    }


async def test_return_windows_use_foreground_visits_and_independent_clocks(db):
    now = datetime.now(timezone.utc)
    first = now - 15 * DAY
    visitor = uuid4()
    await record(db, visitor, "visit", first)
    await record(db, visitor, "visit", first + DAY - MINUTE)
    await record(db, visitor, "report", first + DAY)
    assert (await activation_report(db, 30, now))["seven_day_return"]["after_visit"]["returned"] == 0
    await record(db, visitor, "visit", first + 7 * DAY)
    await record(db, visitor, "reason_saved", now - 2 * DAY)
    await record(db, visitor, "visit", now - DAY)
    groups = (await activation_report(db, 30, now))["seven_day_return"]
    assert groups["after_visit"]["returned"] == 1
    assert groups["after_save"] == {"eligible": 0, "pending": 1, "returned": 0, "rate": None}
    groups = (await activation_report(db, 30, now + 5 * DAY))["seven_day_return"]
    assert groups["after_save"]["returned"] == 1


async def test_first_follow_has_its_own_window_even_without_a_position(db):
    start = datetime.now(timezone.utc) - 10 * DAY
    early, day_one, day_seven, late, no_visit = (uuid4() for _ in range(5))
    for visitor in (early, day_one, day_seven, late, no_visit):
        await record(db, visitor, "visit", start - 8 * DAY)
        await record(db, visitor, "followed", start)
    await record(db, early, "visit", start + DAY - MINUTE)
    await record(db, day_one, "visit", start + DAY)
    await record(db, day_one, "followed", start + 2 * DAY)
    await record(db, no_visit, "report", start + 3 * DAY)
    pending = await activation_report(db, 30, start + 7 * DAY - MINUTE)
    assert pending["seven_day_return"]["after_follow"] == {
        "eligible": 0, "pending": 5, "returned": 0, "rate": None,
    }

    await record(db, day_seven, "visit", start + 7 * DAY)
    mature = await activation_report(db, 30, start + 7 * DAY)
    assert mature["seven_day_return"]["after_follow"] == {
        "eligible": 5, "pending": 0, "returned": 2, "rate": 0.4,
    }
    assert mature["seven_day_return"]["after_visit"]["returned"] == 0
    assert mature["seven_day_return"]["after_save"]["eligible"] == 0
    await record(db, late, "followed", start + 7 * DAY)
    await record(db, late, "visit", start + 7 * DAY + MINUTE)
    assert (await activation_report(db, 30, start + 9 * DAY))["seven_day_return"] == mature["seven_day_return"]


async def test_follow_before_tracking_started_stays_out_of_retention(db):
    first = datetime.now(timezone.utc) - 10 * DAY
    legacy = uuid4()
    db.add(Activation(visitor_id=legacy, visited_at=first, followed_at=first))
    await db.commit()
    await record(db, legacy, "followed", first + MINUTE)
    await record(db, legacy, "visit", first + DAY)
    for days in (3, 9):
        result = await activation_report(db, 30, first + days * DAY)
        assert result["milestones"]["followed"] == 1
        assert result["seven_day_return"]["after_follow"] == {
            "eligible": 0, "pending": 0, "returned": 0, "rate": None,
        }


async def test_purge_is_based_on_first_visit(db, job_session_factory, monkeypatch):
    monkeypatch.setattr("app.services.activation.async_session", job_session_factory)
    now = datetime.now(timezone.utc)
    current, expired = uuid4(), uuid4()
    await record(db, current, "visit", now - 89 * DAY)
    await record(db, expired, "visit", now - 91 * DAY)
    await record(db, expired, "report", now)
    await purge_activations()
    assert (await db.scalars(select(Activation.visitor_id))).all() == [current]
