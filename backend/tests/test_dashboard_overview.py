"""Exercise the authenticated dashboard route; gate on SQL, report wall time."""
import uuid
from datetime import datetime, timezone

import pytest

from app.models import Holding, MonitoringEvent, Thesis
from tests.benchmark import measure_request


@pytest.mark.parametrize("evidence", [False, True], ids=["no-events", "with-events"])
async def test_overview_matches_separate_views_and_has_flat_read_cost(client, auth_headers, db, test_user, evidence):
    async def add_positions(start, end):
        for i in range(start, end):
            holding = Holding(id=uuid.uuid4(), user_id=test_user.id, ticker=f"T{i}", name=f"Business {i}",
                              quantity=1, average_cost_basis=100, current_value=100+i, currency="GBP")
            thesis = Thesis(id=uuid.uuid4(), user_id=test_user.id, holding_id=holding.id, status="active",
                            why_own_it="Strong renewals.", what_would_change_my_mind="Customers leave.",
                            confidence="medium")
            db.add_all([holding, thesis])
            if evidence:
                await db.flush()
                db.add(MonitoringEvent(holding_id=holding.id, thesis_id=thesis.id, title="Customers leave",
                                       event_type="news_or_earnings_candidate", severity="thesis_breaking",
                                       summary="Renewals fell.", created_at=datetime.now(timezone.utc)))
        await db.commit()

    counts = []
    previous = 0
    for size in (1, 10, 50):
        await add_positions(previous, size)
        previous = size
        response, reads, ms = await measure_request(
            db, client.get("/api/dashboard/overview", headers=auth_headers)
        )
        print(f"dashboard holdings={size} evidence={evidence} reads={reads} wall_ms={ms:.1f}")
        assert response.status_code == 200
        data = response.json()
        assert len(data["pulse"]["pulses"]) == size
        assert data["workspace"]["summary_metrics"]["needs_decision_count"] == (size if evidence else 0)
        counts.append(reads)
        if size == 1:
            for key, route in (("workspace", "dashboard/workspace"), ("command_center", "dashboard/command-center"),
                               ("pulse", "portfolio/pulse"), ("open_loops", "dashboard/open-loops")):
                view = await client.get("/api/" + route, headers=auth_headers)
                assert data[key] == view.json()
    assert 0 < min(counts) and max(counts) <= 20, counts
    assert max(counts) == counts[0], counts


async def test_only_latest_current_map_can_ask_for_confirmation(db, client, auth_headers, test_user):
    from app.models import ThesisDecomposition, ThesisClaim, ThesisEntity
    holding = Holding(id=uuid.uuid4(), user_id=test_user.id, ticker="T", name="Test",
                      quantity=1, average_cost_basis=100, currency="GBP")
    thesis = Thesis(id=uuid.uuid4(), user_id=test_user.id, holding_id=holding.id, status="active",
                    why_own_it="Strong renewals.", what_would_change_my_mind="Customers leave.", confidence="medium")
    mapping = ThesisDecomposition(thesis_id=thesis.id, version=1, status="draft",
        claims=[ThesisClaim(claim_text="New sales", position=0, entities=[ThesisEntity(entity_name="Test")])])
    db.add_all([holding, thesis, mapping])
    await db.commit()

    async def pending():
        response = await client.get("/api/dashboard/command-center", headers=auth_headers)
        return any(item["workflow_state"] == "signals_unconfirmed"
                   for section in response.json()["sections"] for item in section["items"])

    assert await pending()
    thesis.case_changed_at = datetime.now(timezone.utc)
    await db.commit()
    assert not await pending()
    db.add(ThesisDecomposition(thesis_id=thesis.id, version=2, status="partially_confirmed"))
    await db.commit()
    assert await pending()
    db.add(ThesisDecomposition(thesis_id=thesis.id, version=3, status="confirmed"))
    await db.commit()
    assert not await pending()
