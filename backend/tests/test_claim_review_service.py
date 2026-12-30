from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.claim_review import ClaimReview
from app.models.conviction_log_entry import ConvictionLogEntry
from app.models.decision_snapshot import DecisionSnapshot
from app.models.holding import Holding
from app.models.monitoring_event import MonitoringEvent
from app.models.thesis import Thesis
from app.models.thesis_claim import ThesisClaim
from app.models.thesis_decomposition import ThesisDecomposition
from app.models.thesis_entity import ThesisEntity
from app.models.thesis_review import ThesisReview
from app.models.thesis_signal import ThesisSignal
from app.services.claim_review import (
    GENERAL_BUCKET,
    compute_check_in,
    submit_claim_reviews,
)
from app.services.decision_journal import get_journal


async def _make_thesis(db, test_user, *, with_decomposition=True):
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
        why_own_it="Workflow lock-in plus AI upsell.",
        must_remain_true="Subscription revenue keeps growing above 20%.",
        what_would_change_my_mind="Customers stop expanding their spending.",
        confidence="high",
        review_cadence_days=30,
        source="user",
    )
    db.add(thesis)
    await db.flush()

    claim = signal = None
    if with_decomposition:
        decomposition = ThesisDecomposition(thesis_id=thesis.id, version=1, status="confirmed")
        db.add(decomposition)
        await db.flush()
        claim = ThesisClaim(
            decomposition_id=decomposition.id,
            claim_text="Subscription revenue keeps growing above 20%",
            raw_extraction_json={"source_field": "must_remain_true"},
            position=0,
        )
        db.add(claim)
        await db.flush()
        entity = ThesisEntity(claim_id=claim.id, entity_name="ServiceNow")
        db.add(entity)
        await db.flush()
        signal = ThesisSignal(
            entity_id=entity.id,
            signal_type="metric",
            signal_label="NOW subscription revenue growth",
            active=True,
        )
        db.add(signal)
        await db.flush()
    return holding, thesis, claim, signal


def _event(thesis, holding, *, severity="warning", verdict="threatens", claim_id=None, signal_id=None, created_at=None):
    return MonitoringEvent(
        holding_id=holding.id,
        thesis_id=thesis.id,
        event_type="gemini_news",
        severity=severity,
        title="Event",
        summary="Summary",
        verdict=verdict,
        claim_id=claim_id,
        signal_id=signal_id,
        created_at=created_at or datetime.now(timezone.utc),
    )


@pytest.mark.asyncio
async def test_check_in_ignores_prior_revision_reviews_and_events(db, test_user):
    holding, thesis, _, _ = await _make_thesis(db, test_user, with_decomposition=False)
    now = datetime.now(timezone.utc)
    thesis.case_changed_at = now - timedelta(minutes=10)
    current = _event(thesis, holding, created_at=now)
    db.add_all([
        ClaimReview(
            thesis_id=thesis.id, session_id=uuid.uuid4(), status="broken",
            created_at=now - timedelta(hours=1),
        ),
        _event(thesis, holding, severity="thesis_breaking", created_at=now - timedelta(minutes=30)),
        current,
    ])
    await db.commit()
    state, = await compute_check_in(db, thesis)
    assert state.status == "holds"
    assert state.last_reviewed_at is None
    assert state.threatens_events == [current]
    assert not state.needs_review


@pytest.mark.asyncio
async def test_check_in_follow_up_is_scoped_to_the_original_assumption(client, auth_headers, db, test_user):
    holding, thesis, claim, signal = await _make_thesis(db, test_user)
    second = ThesisClaim(decomposition_id=claim.decomposition_id, position=1, claim_text="AI sales grow")
    db.add(second)
    await db.flush()
    first = _event(thesis, holding, signal_id=signal.id, severity="thesis_breaking")
    db.add(first)
    rule = {"kind": "metric_threshold", "metric": "pe_ratio", "operator": "<=", "threshold": 30}
    thesis.interpretation = {"watch_hints": [
        {**rule, "claim_id": str(claim.id)},
        {**rule, "claim_id": str(second.id)},
    ]}
    await db.flush()
    await submit_claim_reviews(
        db, thesis=thesis, holding=holding, user_id=test_user.id,
        decisions=[{"claim_id": claim.id, "status": "holds", "evidence_ids": [first.id]}], notes="Demand still looks solid.",
    )
    snap = await db.scalar(select(DecisionSnapshot).where(DecisionSnapshot.thesis_id == thesis.id))
    assert snap.condition_snapshot["watch_hints"] == [{**rule, "claim_id": str(claim.id)}]
    # Older reads omitted claim IDs. A known different answer must never be
    # pulled in, even when the metric names are identical.
    snap.resolved_at = datetime.now(timezone.utc)
    snap.resolution_json = {"conditions": [
        {**rule, "held": True, "value_now": 22},
        {**rule, "held": False, "value_now": 34, "claim_id": str(second.id)},
    ], "read": "Growth was within the limit."}
    entry = await db.scalar(select(ConvictionLogEntry).where(ConvictionLogEntry.thesis_id == thesis.id))
    # Exercise the pre-snapshot-id check-in log format.
    entry.metadata_json = {"session_id": entry.metadata_json["session_id"], "decisions": entry.metadata_json["decisions"]}
    thesis.what_would_change_my_mind = "Different condition after an edit"
    for claim_id in (claim.id, second.id, None):
        db.add(_event(thesis, holding, claim_id=claim_id, severity="thesis_breaking"))
    await db.commit()
    response = await client.get(f"/api/theses/{thesis.id}/check-in", headers=auth_headers)
    assert response.status_code == 200
    results = {item["claim_id"]: item["prior_decision"] for item in response.json()["claims"]}
    prior = results[str(claim.id)]
    assert prior["verdict"] == "holds" and prior["resolved_at"]
    assert [c["value_now"] for c in prior["conditions"]] == [22]
    assert results[str(second.id)] is None and results[None] is None
    history = (await client.get(f"/api/portfolio/holdings/{holding.id}/conviction-log", headers=auth_headers)).json()
    assert history["review_count"] == 1
    item, = history["entries"]
    assert item["metadata_json"]["notes"] == "Demand still looks solid."
    assert item["what_would_change_my_mind"] == "Customers stop expanding their spending."
    assert item["resolution_read"] == "Growth was within the limit."
    assert item["follow_up_at"] is None and item["bet_text"] == claim.claim_text


@pytest.mark.asyncio
async def test_check_in_shows_prior_dismissal_via_parent_signal(db, test_user):
    from app.services.decision_mirror import get_prior_claim_decisions
    from app.services.decision_snapshots import capture_event_decision

    holding, thesis, claim, signal = await _make_thesis(db, test_user)
    event = _event(thesis, holding, signal_id=signal.id)
    db.add(event)
    await db.flush()
    snap = await capture_event_decision(db, thesis=thesis, event=event, action="not_relevant")
    assert snap.claim_id == claim.id
    snap.resolved_at = datetime.now(timezone.utc)
    snap.resolution_json = {"claim_followthrough": {"claim_id": str(claim.id), "broke_after": True}}
    prior = await get_prior_claim_decisions(db, thesis, {claim.id})
    assert prior[claim.id].later_warning and prior[claim.id].verdict == "not_relevant"
    other_holding, other_thesis, _, _ = await _make_thesis(db, test_user)
    assert not await get_prior_claim_decisions(db, other_thesis, {claim.id})


@pytest.mark.asyncio
async def test_journal_follows_signal_to_reviewed_claim(db, test_user):
    holding, thesis, claim, signal = await _make_thesis(db, test_user)
    await submit_claim_reviews(
        db, thesis=thesis, holding=holding, user_id=test_user.id,
        decisions=[{"claim_id": claim.id, "status": "weakened"}],
    )
    db.add(_event(thesis, holding, signal_id=signal.id))
    db.add(_event(thesis, holding))  # General evidence is not about this claim.
    await db.commit()

    page = await get_journal(db, test_user.id)
    assert len(page["entries"][0]["evidence"]) == 1


@pytest.mark.asyncio
async def test_signal_bound_event_resolves_to_parent_claim(db, test_user):
    holding, thesis, claim, signal = await _make_thesis(db, test_user)
    db.add(_event(thesis, holding, signal_id=signal.id))
    await db.commit()

    states = await compute_check_in(db, thesis)
    claim_state = next(s for s in states if s.claim_id == claim.id)
    assert len(claim_state.threatens_events) == 1
    assert claim_state.case_section == "must_remain_true"


@pytest.mark.asyncio
async def test_supports_evidence_never_triggers_review(db, test_user):
    holding, thesis, claim, _ = await _make_thesis(db, test_user)
    for _i in range(5):
        db.add(_event(thesis, holding, severity="info", verdict="supports", claim_id=claim.id))
    await db.commit()

    states = await compute_check_in(db, thesis)
    claim_state = next(s for s in states if s.claim_id == claim.id)
    assert claim_state.needs_review is False
    assert len(claim_state.supports_events) == 5


@pytest.mark.asyncio
async def test_thesis_breaking_event_asks_immediately(db, test_user):
    holding, thesis, claim, _ = await _make_thesis(db, test_user)
    db.add(_event(thesis, holding, severity="thesis_breaking", claim_id=claim.id))
    await db.commit()

    states = await compute_check_in(db, thesis)
    claim_state = next(s for s in states if s.claim_id == claim.id)
    assert claim_state.needs_review is True


@pytest.mark.asyncio
async def test_warning_threatens_threshold_is_two(db, test_user):
    holding, thesis, claim, _ = await _make_thesis(db, test_user)
    db.add(_event(thesis, holding, severity="warning", claim_id=claim.id))
    await db.commit()

    states = await compute_check_in(db, thesis)
    assert next(s for s in states if s.claim_id == claim.id).needs_review is False

    db.add(_event(thesis, holding, severity="warning", claim_id=claim.id))
    await db.commit()

    states = await compute_check_in(db, thesis)
    assert next(s for s in states if s.claim_id == claim.id).needs_review is True


@pytest.mark.asyncio
async def test_any_threatens_threshold_is_four(db, test_user):
    holding, thesis, claim, _ = await _make_thesis(db, test_user)
    for _i in range(3):
        db.add(_event(thesis, holding, severity="info", claim_id=claim.id))
    await db.commit()

    states = await compute_check_in(db, thesis)
    assert next(s for s in states if s.claim_id == claim.id).needs_review is False

    db.add(_event(thesis, holding, severity="info", claim_id=claim.id))
    await db.commit()

    states = await compute_check_in(db, thesis)
    assert next(s for s in states if s.claim_id == claim.id).needs_review is True


@pytest.mark.asyncio
async def test_flagged_events_are_excluded(db, test_user):
    holding, thesis, claim, _ = await _make_thesis(db, test_user)
    event_one = _event(thesis, holding, severity="warning", claim_id=claim.id)
    event_two = _event(thesis, holding, severity="warning", claim_id=claim.id)
    db.add_all([event_one, event_two])
    await db.flush()
    db.add(
        ThesisReview(
            thesis_id=thesis.id,
            monitoring_event_id=event_one.id,
            action="not_relevant",
        )
    )
    await db.commit()

    states = await compute_check_in(db, thesis)
    claim_state = next(s for s in states if s.claim_id == claim.id)
    assert len(claim_state.threatens_events) == 1
    assert claim_state.needs_review is False


@pytest.mark.asyncio
async def test_new_aware_event_after_a_reloaded_review_is_visible(db, test_user):
    holding, thesis, claim, _ = await _make_thesis(db, test_user)
    now = datetime.now(timezone.utc)
    db.add(ClaimReview(
        thesis_id=thesis.id, claim_id=claim.id, session_id=uuid.uuid4(),
        status="holds", created_at=now - timedelta(days=1),
    ))
    await db.commit()
    event = _event(thesis, holding, severity="thesis_breaking", claim_id=claim.id, created_at=now)
    db.add(event)
    states = await compute_check_in(db, thesis)
    assert next(state for state in states if state.claim_id == claim.id).threatens_events == [event]


@pytest.mark.asyncio
async def test_events_before_last_review_are_excluded(db, test_user):
    holding, thesis, claim, _ = await _make_thesis(db, test_user)
    now = datetime.now(timezone.utc)
    db.add(_event(thesis, holding, severity="warning", claim_id=claim.id, created_at=now - timedelta(days=3)))
    db.add(_event(thesis, holding, severity="warning", claim_id=claim.id, created_at=now - timedelta(days=3)))
    db.add(
        ClaimReview(
            thesis_id=thesis.id,
            claim_id=claim.id,
            session_id=uuid.uuid4(),
            status="holds",
            created_at=now - timedelta(days=1),
        )
    )
    await db.commit()

    states = await compute_check_in(db, thesis)
    claim_state = next(s for s in states if s.claim_id == claim.id)
    assert claim_state.needs_review is False
    assert claim_state.threatens_events == []
    assert claim_state.status == "holds"
    assert claim_state.last_reviewed_at is not None


@pytest.mark.asyncio
async def test_unbound_events_land_in_general_bucket(db, test_user):
    holding, thesis, _claim, _ = await _make_thesis(db, test_user)
    db.add(_event(thesis, holding, severity="thesis_breaking"))
    await db.commit()

    states = await compute_check_in(db, thesis)
    general = next(s for s in states if s.claim_id is None)
    assert general.label == GENERAL_BUCKET
    assert general.needs_review is True


@pytest.mark.asyncio
async def test_thesis_without_decomposition_gets_single_bucket(db, test_user):
    holding, thesis, _claim, _ = await _make_thesis(db, test_user, with_decomposition=False)
    db.add(_event(thesis, holding, severity="warning"))
    await db.commit()

    states = await compute_check_in(db, thesis)
    assert len(states) == 1
    assert states[0].claim_id is None


@pytest.mark.asyncio
async def test_submit_writes_rows_and_conviction_log(db, test_user):
    holding, thesis, claim, _ = await _make_thesis(db, test_user)
    await db.commit()

    session_id = await submit_claim_reviews(
        db,
        thesis=thesis,
        holding=holding,
        user_id=test_user.id,
        decisions=[{"claim_id": claim.id, "status": "holds", "notes": None}],
    )
    await db.commit()

    rows = (await db.execute(ClaimReview.__table__.select())).all()
    assert len(rows) == 1
    assert rows[0].session_id == session_id
    log_rows = (await db.execute(ConvictionLogEntry.__table__.select())).all()
    assert len(log_rows) == 1


@pytest.mark.asyncio
async def test_submit_broken_requires_thesis_action(db, test_user):
    holding, thesis, claim, _ = await _make_thesis(db, test_user)
    await db.commit()

    with pytest.raises(ValueError):
        await submit_claim_reviews(
            db,
            thesis=thesis,
            holding=holding,
            user_id=test_user.id,
            decisions=[{"claim_id": claim.id, "status": "broken", "notes": None}],
        )


@pytest.mark.asyncio
async def test_submit_broken_with_invalidate_invalidates_thesis(db, test_user):
    holding, thesis, claim, _ = await _make_thesis(db, test_user)
    await db.commit()

    await submit_claim_reviews(
        db,
        thesis=thesis,
        holding=holding,
        user_id=test_user.id,
        decisions=[{"claim_id": claim.id, "status": "broken", "notes": "Growth stalled"}],
        thesis_action="invalidate",
    )
    await db.commit()

    assert thesis.status == "invalidated"
    assert thesis.invalidated_at is not None


@pytest.mark.asyncio
async def test_submit_captures_decision_snapshot(db, test_user):
    from app.models.decision_snapshot import DecisionSnapshot

    holding, thesis, claim, _ = await _make_thesis(db, test_user)
    await db.commit()

    await submit_claim_reviews(
        db,
        thesis=thesis,
        holding=holding,
        user_id=test_user.id,
        decisions=[{"claim_id": claim.id, "status": "holds", "notes": None}],
    )
    await db.commit()

    snaps = (await db.execute(DecisionSnapshot.__table__.select())).all()
    assert len(snaps) == 1
    assert snaps[0].bucket == "held"
    assert snaps[0].decision_source == "thesis_check_in"
    assert snaps[0].bet_text == "Subscription revenue keeps growing above 20%"


@pytest.mark.asyncio
async def test_submit_broken_with_keep_lowered_downgrades_confidence(db, test_user):
    holding, thesis, claim, _ = await _make_thesis(db, test_user)
    await db.commit()

    await submit_claim_reviews(
        db,
        thesis=thesis,
        holding=holding,
        user_id=test_user.id,
        decisions=[{"claim_id": claim.id, "status": "broken", "notes": None}],
        thesis_action="keep_lowered",
    )
    await db.commit()

    assert thesis.confidence == "medium"
    assert thesis.status == "active"


@pytest.mark.asyncio
async def test_submit_broken_with_rewrite_keeps_thesis_needing_revision(db, test_user):
    holding, thesis, claim, _ = await _make_thesis(db, test_user)
    await db.commit()

    await submit_claim_reviews(
        db,
        thesis=thesis,
        holding=holding,
        user_id=test_user.id,
        decisions=[{"claim_id": claim.id, "status": "broken", "notes": None}],
        thesis_action="rewrite",
    )
    await db.commit()

    assert thesis.status == "needs_review"


@pytest.mark.asyncio
async def test_submit_rejects_duplicate_claim_decisions(db, test_user):
    holding, thesis, claim, _ = await _make_thesis(db, test_user)
    await db.commit()

    with pytest.raises(ValueError, match="only be reviewed once"):
        await submit_claim_reviews(
            db,
            thesis=thesis,
            holding=holding,
            user_id=test_user.id,
            decisions=[
                {"claim_id": claim.id, "status": "holds", "notes": None},
                {"claim_id": claim.id, "status": "weakened", "notes": None},
            ],
        )


@pytest.mark.asyncio
async def test_submit_rejects_claim_from_another_thesis(db, test_user):
    holding, thesis, _claim, _ = await _make_thesis(db, test_user)
    other_holding, _other_thesis, other_claim, _ = await _make_thesis(db, test_user)
    del other_holding
    await db.commit()

    with pytest.raises(ValueError, match="do not belong"):
        await submit_claim_reviews(
            db,
            thesis=thesis,
            holding=holding,
            user_id=test_user.id,
            decisions=[{"claim_id": other_claim.id, "status": "holds", "notes": None}],
        )
