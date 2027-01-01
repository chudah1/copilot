"""Write-time story-anchor guard.

Concurrent passes (check-now + edgar_watch + monitoring_run) each load their
dedup keys before the others commit, so read-at-start filtering alone lets the
same story persist twice. The guard re-checks anchors inside the write path.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.holding import Holding
from app.models.monitoring_event import MonitoringEvent
from app.models.thesis import Thesis
from app.services.monitoring_pipeline import (
    _acquire_story_anchor_lock,
    classify_candidates_for_thesis,
    persist_classified_candidates,
)


@pytest.mark.parametrize("provider,keep", [("filing", True), ("yahoo_finance", False)])
async def test_only_verified_calculations_survive_classification_and_routing(
    db, test_user, monkeypatch, provider, keep,
):
    holding, thesis = await _setup(db, test_user)
    monkeypatch.setattr("app.services.monitoring_pipeline.determine_verdict", lambda *_: "threatens")
    receipt = {"version": 1, "results": ["30"]}
    classified_result = SimpleNamespace(severity="thesis_breaking", direction="threatens",
                                        calculation=receipt, analysis="Reported revenue fell.")
    monkeypatch.setattr("app.services.monitoring_pipeline.classify_event", AsyncMock(return_value=classified_result))
    item = _candidate("new")
    item["event_type"] = "edgar_8k"
    item["evidence"]["provider"] = provider
    item["_verified_calculation"] = {"results": ["999"]}
    classified = await classify_candidates_for_thesis(thesis, [item])
    stored = []
    await persist_classified_candidates(
        db, thesis=thesis, holding=holding, classified=classified, claims_by_id={}, signals_by_id={},
        now=datetime.now(timezone.utc), persisted_events_out=stored,
    )
    assert stored[0].raw_data.get("calculation") == (receipt if keep else None)


@pytest.mark.asyncio
async def test_postgres_anchor_guard_uses_transaction_lock():
    db = AsyncMock()
    db.get_bind = MagicMock(
        return_value=SimpleNamespace(
            dialect=SimpleNamespace(name="postgresql")
        )
    )
    holding_id = uuid.uuid4()

    await _acquire_story_anchor_lock(
        db,
        holding_id=holding_id,
        story_anchor="gemini_news:source:stable123",
    )

    statement, params = db.execute.await_args.args
    assert "pg_advisory_xact_lock" in str(statement)
    assert params["anchor_lock_key"].startswith(str(holding_id))


async def _setup(db, test_user):
    holding = Holding(
        user_id=test_user.id,
        ticker="NOW",
        name="ServiceNow",
        quantity=1,
        average_cost_basis=100,
    )
    db.add(holding)
    await db.flush()
    thesis = Thesis(
        user_id=test_user.id,
        holding_id=holding.id,
        status="active",
        thesis_kind="company",
        why_own_it="Workflow lock-in.",
        confidence="medium",
        review_cadence_days=7,
        source="user",
    )
    db.add(thesis)
    await db.flush()
    return holding, thesis


def _candidate(article_id: str) -> dict:
    return {
        "event_type": "gemini_news",
        "description": "NOW: Headline about renewals — summary text",
        "evidence": {
            "article_id": article_id,
            "headline": "Headline about renewals",
            "url": "https://real.example/article",
            "signal_direction": "supports",
        },
    }


@pytest.mark.parametrize("verdict", ["supports", "neutral", "threatens", "review"])
async def test_only_actionable_breaks_open_a_review(db, test_user, monkeypatch, verdict):
    holding, thesis = await _setup(db, test_user)
    monkeypatch.setattr("app.services.monitoring_pipeline.determine_verdict", lambda *_: verdict)
    event = _candidate("new")
    event["event_type"] = "edgar_8k"
    stored = []
    await persist_classified_candidates(
        db, thesis=thesis, holding=holding, classified=[(event, "thesis_breaking", "analysis")],
        claims_by_id={}, signals_by_id={}, now=datetime.now(timezone.utc), persisted_events_out=stored,
    )
    actionable = verdict in {"threatens", "review"}
    assert thesis.status == ("needs_review" if actionable else "active")
    assert stored[0].raw_data.get("opened_evidence_review") == ("active" if actionable else None)


@pytest.mark.asyncio
async def test_same_anchor_not_persisted_twice_across_calls(db, test_user):
    holding, thesis = await _setup(db, test_user)
    now = datetime.now(timezone.utc)

    first = await persist_classified_candidates(
        db, thesis=thesis, holding=holding,
        classified=[(_candidate("stable123"), "info", "analysis")],
        claims_by_id={}, signals_by_id={}, now=now,
    )
    await db.commit()
    second = await persist_classified_candidates(
        db, thesis=thesis, holding=holding,
        classified=[(_candidate("stable123"), "info", "analysis")],
        claims_by_id={}, signals_by_id={}, now=now,
    )
    await db.commit()

    assert len(first) == 1
    assert second == []
    total = (await db.execute(MonitoringEvent.__table__.select())).all()
    assert len(total) == 1


@pytest.mark.asyncio
async def test_same_anchor_within_one_batch_persists_once(db, test_user):
    holding, thesis = await _setup(db, test_user)
    now = datetime.now(timezone.utc)

    created = await persist_classified_candidates(
        db, thesis=thesis, holding=holding,
        classified=[
            (_candidate("stable123"), "info", "analysis"),
            (_candidate("stable123"), "info", "analysis"),
        ],
        claims_by_id={}, signals_by_id={}, now=now,
    )
    await db.commit()

    assert len(created) == 1


@pytest.mark.asyncio
async def test_different_anchor_still_persists(db, test_user):
    holding, thesis = await _setup(db, test_user)
    now = datetime.now(timezone.utc)

    await persist_classified_candidates(
        db, thesis=thesis, holding=holding,
        classified=[(_candidate("stable123"), "info", "analysis")],
        claims_by_id={}, signals_by_id={}, now=now,
    )
    await db.commit()
    created = await persist_classified_candidates(
        db, thesis=thesis, holding=holding,
        classified=[(_candidate("other456"), "info", "analysis")],
        claims_by_id={}, signals_by_id={}, now=now,
    )
    await db.commit()

    assert len(created) == 1


@pytest.mark.asyncio
async def test_directional_unlinked_analyst_revision_persists(db, test_user):
    holding, thesis = await _setup(db, test_user)
    now = datetime.now(timezone.utc)

    created = await persist_classified_candidates(
        db,
        thesis=thesis,
        holding=holding,
        classified=[
            (
                {
                    "event_type": "analyst_revision",
                    "description": "12 net analyst upgrades in the past 30 days.",
                    "evidence": {
                        "analyst_revision_id": "NOW",
                        "net_changes_30d": 12,
                        "signal_direction": "supports",
                    },
                },
                "info",
                "Analyst sentiment is reinforcing the thesis right now.",
            )
        ],
        claims_by_id={},
        signals_by_id={},
        now=now,
    )
    await db.commit()

    assert len(created) == 1

    events = (await db.execute(MonitoringEvent.__table__.select())).all()
    assert len(events) == 1
    row = events[0]
    assert row.event_type == "analyst_revision"
    assert row.verdict == "supports"


@pytest.mark.asyncio
async def test_generic_unlinked_analyst_revision_still_skips(db, test_user):
    holding, thesis = await _setup(db, test_user)
    now = datetime.now(timezone.utc)

    created = await persist_classified_candidates(
        db,
        thesis=thesis,
        holding=holding,
        classified=[
            (
                {
                    "event_type": "analyst_revision",
                    "description": "12 net analyst upgrades in the past 30 days.",
                    "evidence": {
                        "analyst_revision_id": "NOW",
                        "net_changes_30d": 12,
                    },
                },
                "info",
                "Generic analyst revision with no thesis direction.",
            )
        ],
        claims_by_id={},
        signals_by_id={},
        now=now,
    )
    await db.commit()

    assert created == []
