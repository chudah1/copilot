from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.holding import Holding
from app.models.monitoring_event import MonitoringEvent
from app.models.thesis import Thesis
from app.models.thesis_review import ThesisReview


async def _seed(db, test_user):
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
        confidence="high",
        review_cadence_days=30,
        source="user",
    )
    db.add(thesis)
    await db.flush()
    event = MonitoringEvent(
        holding_id=holding.id,
        thesis_id=thesis.id,
        event_type="gemini_news",
        severity="thesis_breaking",
        title="Ban announced",
        summary="A stated break condition occurred.",
        verdict="threatens",
        created_at=datetime.now(timezone.utc),
    )
    db.add(event)
    await db.commit()
    return holding, thesis, event


@pytest.mark.asyncio
async def test_check_in_returns_general_bucket_needing_review(client, db, test_user, auth_headers):
    _holding, thesis, _event = await _seed(db, test_user)

    response = await client.get(f"/api/theses/{thesis.id}/check-in", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["needs_review_count"] == 1
    general = body["claims"][0]
    assert general["claim_id"] is None
    assert general["case_section"] is None
    assert general["needs_review"] is True
    assert len(general["threatens"]) == 1
    assert general["threatens"][0]["calculation"] is None


async def test_calculation_is_consistent_across_check_in_and_monitoring(client, db, test_user, auth_headers):
    from app.services.calculation_engine import Plan, Step
    from app.services.calculation_grounding import verify_plan

    holding, thesis, event = await _seed(db, test_user)
    receipt = verify_plan(
        Plan(steps=[Step(operation="percentage", inputs=["r1", "r2"])], outputs=["s1"]),
        dict(condition_id="break1", metric="profit as a share of sales", threshold="10%",
             operator="<", kind="level", cadence="year", count=1, calculation="ratio",
             readings=[dict(fact_id="fact1", metric="profit", quantity="$8", period="2026", status="actual"),
                       dict(fact_id="fact2", metric="sales", quantity="$100", period="2026", status="actual")]),
        conditions={"break1": "I exit if annual profit as a share of sales is below 10%."},
        facts={"fact1": "Profit was $8 in 2026.", "fact2": "Sales were $100 in 2026."},
    )
    nested = {"evidence": {"calculation": receipt}, "private": "internal-only"}
    for severity, stored, expected in [
        ("thesis_breaking", {**nested, "calculation": receipt}, receipt),
        ("thesis_breaking", nested, None),
        ("thesis_breaking", {"calculation": {**receipt, "results": ["NaN"]}}, None),
        ("thesis_breaking", {"calculation": {**receipt, "version": 2}}, None),
        ("thesis_breaking", {"calculation": {**receipt, "plan": {"steps": [], "outputs": ["s99"]}}}, None),
        ("warning", {"calculation": receipt}, None),
    ]:
        event.severity = severity
        event.raw_data = stored
        await db.commit()
        check = await client.get(f"/api/theses/{thesis.id}/check-in", headers=auth_headers)
        events = await client.get(f"/api/monitoring/holdings/{holding.id}/events", headers=auth_headers)
        detail = await client.get(f"/api/monitoring/events/{event.id}", headers=auth_headers)
        assert check.status_code == events.status_code == detail.status_code == 200
        for item in (check.json()["claims"][0]["threatens"][0], events.json()[0], detail.json()):
            assert item["calculation"] == expected
            assert "raw_data" not in item and "internal-only" not in str(item)


@pytest.mark.asyncio
async def test_weakened_lowers_once_and_rejects_stale_or_replayed_evidence(client, db, test_user, auth_headers):
    holding, thesis, event = await _seed(db, test_user)
    path = f"/api/theses/{thesis.id}/claim-reviews"
    decision = {"status": "weakened", "claim_id": None, "evidence_ids": []}
    assert (await client.post(path, headers=auth_headers, json={"decisions": [decision]})).status_code == 400
    decision["evidence_ids"] = [str(event.id)]
    response = await client.post(path, headers=auth_headers, json={"decisions": [decision]})
    assert response.status_code == 200
    assert response.json()["thesis_confidence"] == "medium"
    replay = await client.post(path, headers=auth_headers, json={"decisions": [decision]})
    assert replay.status_code == 400 and "already reviewed" in replay.json()["detail"]
    await db.refresh(thesis)
    assert thesis.confidence == "medium"
    events = await client.get(f"/api/monitoring/holdings/{holding.id}/events", headers=auth_headers)
    assert events.json()[0]["review_action"] == "lowered_confidence"


@pytest.mark.asyncio
async def test_rewrite_is_not_a_confidence_change_and_dismissal_does_not_reactivate(client, db, test_user, auth_headers):
    holding, thesis, event = await _seed(db, test_user)
    response = await client.post(
        f"/api/theses/{thesis.id}/claim-reviews", headers=auth_headers,
        json={"decisions": [{"status": "broken", "evidence_ids": [str(event.id)]}], "thesis_action": "rewrite"},
    )
    assert response.json()["thesis_status"] == "needs_review"
    assert response.json()["thesis_confidence"] == "high"
    events = await client.get(f"/api/monitoring/holdings/{holding.id}/events", headers=auth_headers)
    assert events.json()[0]["review_action"] == "rewrite"
    item = MonitoringEvent(
        holding_id=holding.id, thesis_id=thesis.id, event_type="gemini_news",
        title="Different story", summary="Another article", severity="thesis_breaking", verdict="review",
    )
    db.add(item)
    await db.commit()
    flagged = await client.post(
        f"/api/monitoring/events/{item.id}/review", headers=auth_headers, json={"action": "not_relevant"},
    )
    assert flagged.status_code == 200
    await db.refresh(thesis)
    assert thesis.status == "needs_review"


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["retired", "rewritten"])
async def test_old_evidence_cannot_be_dismissed_after_a_case_change(client, db, test_user, auth_headers, change):
    _, thesis, event = await _seed(db, test_user)
    if change == "retired":
        thesis.status = "invalidated"
    else:
        thesis.status = "needs_review"
        thesis.case_changed_at = event.created_at + timedelta(seconds=1)
    await db.commit()

    response = await client.post(
        f"/api/monitoring/events/{event.id}/review", headers=auth_headers, json={"action": "not_relevant"},
    )
    assert response.status_code == 409
    assert await db.scalar(select(ThesisReview.id)) is None
    await db.refresh(thesis)
    assert thesis.status == ("invalidated" if change == "retired" else "needs_review")


@pytest.mark.asyncio
@pytest.mark.parametrize("prior_status", ["active", "draft"])
async def test_dismissal_restores_only_after_the_last_challenge_and_never_counts_twice(
    client, db, test_user, auth_headers, prior_status,
):
    holding, thesis, first = await _seed(db, test_user)
    thesis.status = "needs_review"
    first.raw_data = {"opened_evidence_review": prior_status}
    second = MonitoringEvent(
        holding_id=holding.id, thesis_id=thesis.id, event_type="gemini_news",
        title="Second material warning", summary="Another article", severity="thesis_breaking", verdict="threatens",
    )
    db.add(second)
    await db.commit()

    async def dismiss(event):
        return await client.post(f"/api/monitoring/events/{event.id}/review", headers=auth_headers, json={"action": "not_relevant"})

    assert (await dismiss(first)).status_code == 200
    await db.refresh(thesis)
    assert thesis.status == "needs_review"
    assert (await dismiss(first)).status_code == 409
    assert (await dismiss(second)).status_code == 200
    await db.refresh(thesis)
    assert thesis.status == prior_status
    entries = (await client.get("/api/monitoring/decisions", headers=auth_headers)).json()["entries"]
    assert len(entries) == 2
    history = await client.get(f"/api/portfolio/holdings/{holding.id}/conviction-log", headers=auth_headers)
    assert history.json()["review_count"] == 0


@pytest.mark.asyncio
async def test_dismissing_legacy_breaking_alert_clears_only_automatic_pressure(client, db, test_user, auth_headers):
    _, thesis, event = await _seed(db, test_user)
    thesis.status = "needs_review"
    await db.commit()
    response = await client.post(
        f"/api/monitoring/events/{event.id}/review", headers=auth_headers, json={"action": "not_relevant"},
    )
    assert response.status_code == 200
    assert response.json()["thesis"]["status"] == "active"
    pulse = (await client.get("/api/portfolio/pulse", headers=auth_headers)).json()["pulses"][0]
    assert pulse["pulse_status"] == "intact" and pulse["unresolved_event_count"] == 0


@pytest.mark.asyncio
async def test_submit_claim_reviews_roundtrip(client, db, test_user, auth_headers):
    holding, thesis, _event = await _seed(db, test_user)

    response = await client.post(
        f"/api/theses/{thesis.id}/claim-reviews",
        headers=auth_headers,
        json={"decisions": [{"claim_id": None, "status": "holds", "notes": "Still fine"}]},
    )

    assert response.status_code == 200
    assert response.json()["thesis_status"] == "active"

    check_in = await client.get(f"/api/theses/{thesis.id}/check-in", headers=auth_headers)
    general = check_in.json()["claims"][0]
    assert general["status"] == "holds"
    assert general["needs_review"] is False
    assert general["threatens"] == []

    events = await client.get(
        f"/api/monitoring/holdings/{holding.id}/events",
        headers=auth_headers,
    )
    assert events.json()[0]["review_action"] == "reaffirmed"

    pulse = await client.get("/api/portfolio/pulse", headers=auth_headers)
    position = pulse.json()["pulses"][0]
    assert position["pulse_status"] == "intact"
    assert position["unresolved_event_count"] == 0


@pytest.mark.asyncio
async def test_submit_broken_without_thesis_action_is_400(client, db, test_user, auth_headers):
    _holding, thesis, _event = await _seed(db, test_user)

    response = await client.post(
        f"/api/theses/{thesis.id}/claim-reviews",
        headers=auth_headers,
        json={"decisions": [{"claim_id": None, "status": "broken"}]},
    )

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_event_review_endpoint_only_accepts_flagging(client, db, test_user, auth_headers):
    _holding, _thesis, event = await _seed(db, test_user)

    rejected = await client.post(
        f"/api/monitoring/events/{event.id}/review",
        headers=auth_headers,
        json={"action": "reaffirmed"},
    )
    assert rejected.status_code == 400

    flagged = await client.post(
        f"/api/monitoring/events/{event.id}/review",
        headers=auth_headers,
        json={"action": "not_relevant"},
    )
    assert flagged.status_code == 200
