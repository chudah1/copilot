from datetime import timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.services.ai_thesis import ThesisAssistOutput
from app.services.reasoning.types import ReasoningResult


@pytest.fixture
async def holding(client, auth_headers):
    response = await client.post(
        "/api/portfolio/holdings",
        json={"ticker": "AAPL", "name": "Apple Inc", "quantity": 10, "average_cost_basis": 150.50},
        headers=auth_headers,
    )
    return response.json()


class MockGateway:
    def __init__(self, result: ReasoningResult):
        self._result = result
        self.run = AsyncMock(return_value=result)


@pytest.fixture
def audit(monkeypatch):
    run = AsyncMock()
    monkeypatch.setattr("app.services.check_now.run_historical_audit", run)
    return run


async def test_create_thesis(client, auth_headers, holding):
    response = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "I own Apple for ecosystem strength.",
            "must_remain_true": "Services growth stays healthy.",
            "what_would_change_my_mind": "Margin compression without recovery.",
            "confidence": "high",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()
    assert data["why_own_it"] == "I own Apple for ecosystem strength."
    assert data["status"] == "active"
    assert data["source"] == "user"


async def test_assist_thesis_does_not_persist(client, auth_headers, holding):
    mock_output = ThesisAssistOutput(
        why_own_it="Apple's ecosystem keeps users locked in and supports durable cash generation.",
        must_remain_true="Services growth and retention stay strong.",
        what_would_change_my_mind="A sustained ecosystem weakening or services slowdown.",
        ai_summary="Apple is held for ecosystem durability.",
        interpretation={
            "labels": ["quality"],
            "monitorability": "high",
            "watch_hints": [{"kind": "price_move_pct", "threshold": 10.0, "rationale": "Review sharp moves."}],
            "ambiguity_note": "",
        },
    )
    with patch("app.routes.thesis.assist_thesis", new_callable=AsyncMock, return_value=mock_output):
        response = await client.post(
            "/api/theses/assist",
            json={"holding_id": holding["id"], "draft_text": "I like the ecosystem"},
            headers=auth_headers,
        )
    assert response.status_code == 200
    data = response.json()
    assert data["why_own_it"].startswith("Apple")
    assert data["must_remain_true"] == "Services growth and retention stay strong."
    assert data["ai_summary"] == "Apple is held for ecosystem durability."

    theses_response = await client.get(f"/api/theses/holding/{holding['id']}", headers=auth_headers)
    assert theses_response.status_code == 200
    assert theses_response.json() == []


async def test_assist_thesis_returns_502_when_live_assist_fails(client, auth_headers, holding):
    with patch("app.routes.thesis.assist_thesis", new_callable=AsyncMock, return_value=None):
        response = await client.post(
            "/api/theses/assist",
            json={"holding_id": holding["id"], "draft_text": "I like the ecosystem"},
            headers=auth_headers,
        )

    assert response.status_code == 502
    assert response.json()["detail"] == "Failed to assist thesis draft"


async def test_debug_decompose_returns_provider_and_gateway_results(client, auth_headers):
    debug_payload = {
        "providers": [
            {
                "provider": "openai",
                "model": "gpt-4.1-mini",
                "success": True,
                "status": "success",
                "latency_ms": 1200,
                "failure_reason": None,
                "raw_output": {"reason_type": "business_performance"},
                "normalized_output": {
                    "reason_type": "business_performance",
                    "monitorability": "high",
                    "decomposition_confidence": 0.9,
                    "claims": [],
                },
                "valid": True,
                "validation_error": None,
            }
        ],
        "gateway_result": {
            "success": True,
            "status": "success",
            "provider": "openai",
            "model": "gpt-4.1-mini",
            "confidence": 0.9,
            "latency_ms": 1200,
            "failure_reason": None,
            "normalized_output": {
                "reason_type": "business_performance",
                "monitorability": "high",
                "decomposition_confidence": 0.9,
                "claims": [],
            },
        },
    }

    with patch(
        "app.routes.thesis.debug_compare_decomposition_providers",
        new_callable=AsyncMock,
        return_value=debug_payload,
    ):
        response = await client.post(
            "/api/theses/debug/decompose",
            json={
                "ticker": "AAPL",
                "name": "Apple Inc",
                "why_own_it": "I own Apple because services revenue is resilient.",
                "must_remain_true": "Services growth stays healthy.",
                "what_would_change_my_mind": "Margin deterioration.",
            },
            headers=auth_headers,
        )

    assert response.status_code == 200
    data = response.json()
    assert len(data["providers"]) == 1
    assert data["providers"][0]["provider"] == "openai"
    assert data["providers"][0]["valid"] is True
    assert data["gateway_result"]["provider"] == "openai"
    assert data["gateway_result"]["success"] is True


async def test_update_thesis_rebuilds_case_map(client, auth_headers, holding, db, monkeypatch):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "draft",
            "thesis_kind": "company",
            "why_own_it": "Initial draft.",
            "what_would_change_my_mind": "Weak demand and lower margins.",
            "confidence": "medium",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]

    from app.models.thesis import Thesis
    from app.models.thesis_decomposition import ThesisDecomposition
    thesis = await db.get(Thesis, thesis_id)
    thesis.historical_audit_status = "ready"
    thesis.historical_audit_results = [{"description": "old"}]
    db.add(ThesisDecomposition(
        thesis_id=thesis.id,
        version=1,
        status="confirmed",
    ))
    await db.commit()

    fake_rebuild = AsyncMock()
    monkeypatch.setattr(
        "app.services.decomposition.rebuild_decomposition_for_thesis",
        fake_rebuild,
    )

    response = await client.put(
        f"/api/theses/{thesis_id}",
        json={
            "why_own_it": "Updated thesis.",
            "must_remain_true": "Demand remains strong.",
            "what_would_change_my_mind": "Weak demand and lower margins.",
            "confidence": "high",
            "status": "active",
        },
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "active"
    assert response.json()["confidence"] == "high"
    assert response.json()["must_remain_true"] == "Demand remains strong."
    fake_rebuild.assert_awaited_once()
    assert str(fake_rebuild.await_args.args[0]) == thesis_id

    await db.refresh(thesis)
    assert thesis.historical_audit_status is None
    assert thesis.historical_audit_results is None
    assert fake_rebuild.await_args.kwargs["revision"] == thesis.case_changed_at.replace(tzinfo=timezone.utc)

    # The first job has not published a map: a second edit still needs its own job.
    response = await client.put(
        f"/api/theses/{thesis_id}", json={"why_own_it": "A newer case."}, headers=auth_headers,
    )
    assert response.status_code == 200
    await db.refresh(thesis)
    assert fake_rebuild.await_count == 2
    assert fake_rebuild.await_args.kwargs["revision"] == thesis.case_changed_at.replace(tzinfo=timezone.utc)
    assert fake_rebuild.await_args_list[0].kwargs["revision"] != fake_rebuild.await_args.kwargs["revision"]


async def test_rebuild_decomposition_supersedes_the_old_case_map(
    client, auth_headers, db, job_session_factory, test_user, monkeypatch,
):
    from sqlalchemy import select

    from app.config import settings
    from app.models.background_work import BackgroundWork
    from app.models.holding import Holding
    from app.models.thesis import Thesis
    from app.models.thesis_decomposition import ThesisDecomposition
    from app.services import decomposition as service
    from app.services.background_work import run_work

    holding = Holding(
        ticker="NOW",
        name="ServiceNow",
        quantity=1,
        average_cost_basis=500,
        currency="GBP",
        user_id=test_user.id,
    )
    db.add(holding)
    await db.flush()
    thesis = Thesis(
        holding_id=holding.id,
        user_id=test_user.id,
        status="active",
        why_own_it="Workflow lock-in",
        must_remain_true="Customers keep expanding",
        what_would_change_my_mind="Core workflows are replaced",
        confidence="medium",
    )
    db.add(thesis)
    await db.flush()
    old = ThesisDecomposition(
        thesis_id=thesis.id,
        version=1,
        status="confirmed",
    )
    db.add(old)
    await db.commit()
    thesis_id = thesis.id

    monkeypatch.setattr(settings, "run_work_inline", False)
    response = await client.put(
        f"/api/theses/{thesis_id}", json={"why_own_it": "A new case."}, headers=auth_headers,
    )
    assert response.status_code == 200
    job = (await db.scalars(select(BackgroundWork))).one()
    assert job.kind == "rebuild" and job.status == "pending"
    revision = job.revision
    await db.refresh(old)
    assert old.status == "superseded"
    gateway = MockGateway(ReasoningResult(
        success=False, status="failed", provider="test", model=None, prompt_version=None,
        normalized_output=None, raw_output=None, confidence=None, latency_ms=None,
        failure_reason="No model result", retryable=False,
    ))
    monkeypatch.setattr(service, "get_reasoning_gateway", lambda: gateway)
    await service.rebuild_decomposition_for_thesis(thesis_id, job_session_factory, revision=None)
    gateway.run.assert_not_awaited()
    gateway.run.side_effect = RuntimeError("transient failure")
    with pytest.raises(RuntimeError, match="transient failure"):
        await service.rebuild_decomposition_for_thesis(thesis_id, job_session_factory, revision=revision)
    gateway.run.side_effect = None
    gateway.run.reset_mock()
    assert await run_work(job_session_factory, job.id) == "completed"
    # Losing the acknowledgement after publication must not create version 3.
    await service.rebuild_decomposition_for_thesis(thesis_id, job_session_factory, revision=revision)
    gateway.run.assert_awaited_once()

    db.expire_all()
    rows = await db.execute(
        select(ThesisDecomposition)
        .where(ThesisDecomposition.thesis_id == thesis_id)
        .order_by(ThesisDecomposition.version)
    )
    versions = list(rows.scalars().all())
    assert [item.status for item in versions] == ["superseded", "partially_confirmed"]


async def test_list_current_theses_returns_latest_current_per_holding(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "draft",
            "thesis_kind": "company",
            "why_own_it": "Initial draft.",
            "what_would_change_my_mind": "Material slowdown in services revenue.",
            "confidence": "medium",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]

    await client.put(
        f"/api/theses/{thesis_id}",
        json={"status": "needs_review"},
        headers=auth_headers,
    )

    response = await client.get("/api/theses/current", headers=auth_headers)
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["holding_id"] == holding["id"]
    assert data[0]["status"] == "needs_review"


async def test_retired_reason_cannot_overwrite_its_replacement(client, auth_headers, holding):
    base = {"holding_id": holding["id"], "status": "active", "why_own_it": "Old case",
            "what_would_change_my_mind": "Demand falls."}
    old = (await client.post("/api/theses", json=base, headers=auth_headers)).json()
    path = f"/api/theses/{old['id']}"
    assert (await client.post(path + "/invalidate", json={"reason": "No longer true."},
                              headers=auth_headers)).status_code == 200
    replacement = await client.post("/api/theses", json={**base, "why_own_it": "New case"}, headers=auth_headers)
    assert replacement.status_code == 201
    stale = await client.put(path, json={"status": "active", "why_own_it": "Lost edit"}, headers=auth_headers)
    assert stale.status_code == 409
    assert (await client.get(path, headers=auth_headers)).json()["why_own_it"] == "Old case"
    assert (await client.get("/api/theses/current", headers=auth_headers)).json() == [replacement.json()]


async def test_conflicting_edit_preserves_the_newer_case(client, auth_headers, holding):
    base = {"holding_id": holding["id"], "why_own_it": "Original", "what_would_change_my_mind": "Demand falls."}
    old = (await client.post("/api/theses", json=base, headers=auth_headers)).json()
    path = f"/api/theses/{old['id']}"
    change = {"expected_updated_at": old["updated_at"], "must_remain_true": "Contracts renew."}
    edit = await client.put(path, json=change, headers=auth_headers)
    assert edit.status_code == 200 and edit.json()["case_changed_at"]
    assert edit.json()["updated_at"] != old["updated_at"]
    stale = await client.put(path, json={**change, "must_remain_true": "Oops"}, headers=auth_headers)
    assert stale.status_code == 409
    status = await client.put(path, json={"status": "active"}, headers=auth_headers)
    assert status.json()["case_changed_at"] == edit.json()["case_changed_at"]
    assert status.json()["must_remain_true"] == "Contracts renew."
    for value in ("invalidated", "arbitrary"):
        assert (await client.put(path, json={"status": value}, headers=auth_headers)).status_code == 422


async def test_slow_case_map_cannot_replace_a_newer_reason(client, auth_headers, holding, monkeypatch):
    base = {"holding_id": holding["id"], "why_own_it": "Original", "what_would_change_my_mind": "Demand falls."}
    old = (await client.post("/api/theses", json=base, headers=auth_headers)).json()
    path = f"/api/theses/{old['id']}"

    async def delayed_reply(_request):
        assert (await client.put(path, json={"why_own_it": "Changed"}, headers=auth_headers)).status_code == 200
        return ReasoningResult(success=False, status="failed", provider="offline", model=None, prompt_version=None,
                               normalized_output=None, raw_output=None, confidence=None, latency_ms=None,
                               failure_reason="unavailable", retryable=False)

    gateway = AsyncMock()
    gateway.run.side_effect = delayed_reply
    monkeypatch.setattr("app.services.decomposition.get_reasoning_gateway", lambda: gateway)
    result = await client.post(path + "/decompose", headers=auth_headers)
    assert result.status_code == 409
    assert (await client.get(path + "/decomposition", headers=auth_headers)).status_code == 404


async def test_invalidate_thesis(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "Hold for platform strength.",
            "what_would_change_my_mind": "Material deterioration in fundamentals.",
            "confidence": "medium",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    response = await client.post(
        f"/api/theses/{thesis_id}/invalidate",
        json={"reason": "The original thesis broke."},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "invalidated"
    assert response.json()["invalidation_reason"] == "The original thesis broke."


async def test_reaffirm_thesis_resets_status_to_active(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "needs_review",
            "thesis_kind": "company",
            "why_own_it": "Hold for platform strength.",
            "what_would_change_my_mind": "Material deterioration in fundamentals.",
            "confidence": "medium",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]

    response = await client.post(f"/api/theses/{thesis_id}/reaffirm", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["status"] == "active"


async def test_decompose_thesis_persists_nested_records(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "AI demand should support Apple services and device upgrades.",
            "must_remain_true": "Demand remains healthy.",
            "what_would_change_my_mind": "Demand slows materially.",
            "confidence": "high",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "business_performance",
            "monitorability": "high",
            "decomposition_confidence": 0.91,
            "claims": [
                {
                    "claim_text": "Demand remains healthy.",
                    "claim_type": "demand",
                    "confidence": 0.88,
                    "entities": [
                        {
                            "entity_name": "Apple Inc",
                            "entity_ticker": "AAPL",
                            "entity_type": "held_company",
                            "relation_type": "validated_by",
                            "rationale": "Apple execution matters directly.",
                            "confidence": 0.95,
                            "confirmation_required": False,
                            "signals": [
                                {
                                    "signal_type": "revenue_growth",
                                    "signal_label": "Apple revenue growth",
                                    "signal_config_json": {"operator": ">=", "threshold": 0.0},
                                    "rationale": "Revenue growth should stay positive.",
                                    "confidence": 0.92,
                                    "confirmation_required": False,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.91,
        latency_ms=120,
        failure_reason=None,
    )
    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    envelope = response.json()
    assert envelope["status"] == "confirmed"
    data = envelope["decomposition"]
    assert data["version"] == 1
    assert data["reason_type"] == "business_performance"
    assert len(data["claims"]) == 1
    assert data["claims"][0]["claim_type"] == "demand"
    assert data["claims"][0]["entities"][0]["entity_ticker"] == "AAPL"
    assert data["claims"][0]["entities"][0]["signals"][0]["signal_type"] == "revenue_growth"
    assert data["claims"][0]["entities"][0]["signals"][0]["active"] is True


async def test_decomposition_version_increments_on_rerun(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "I own Apple for ecosystem strength.",
            "what_would_change_my_mind": "Material deterioration in fundamentals.",
            "confidence": "high",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "business_performance",
            "monitorability": "medium",
            "decomposition_confidence": 0.7,
            "claims": [
                {
                    "claim_text": "Ecosystem strength remains durable.",
                    "claim_type": "other",
                    "confidence": 0.7,
                    "entities": [],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.7,
        latency_ms=120,
        failure_reason=None,
    )
    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        first = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)
        second = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["decomposition"]["version"] == 1
    assert second.json()["decomposition"]["version"] == 2


async def test_get_latest_decomposition_returns_nested_structure(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "I own Apple because services are resilient.",
            "what_would_change_my_mind": "Material deterioration in fundamentals.",
            "confidence": "medium",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]

    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "business_performance",
            "monitorability": "medium",
            "decomposition_confidence": 0.65,
            "claims": [
                {
                    "claim_text": "Services remain resilient.",
                    "claim_type": "other",
                    "confidence": 0.65,
                    "entities": [],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.65,
        latency_ms=120,
        failure_reason=None,
    )
    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    response = await client.get(f"/api/theses/{thesis_id}/decomposition", headers=auth_headers)
    assert response.status_code == 200
    envelope = response.json()
    assert envelope["status"] == "draft"
    data = envelope["decomposition"]
    assert data["thesis_id"] == thesis_id
    assert isinstance(data["claims"], list)
    if data["claims"]:
        assert "entities" in data["claims"][0]


async def test_get_latest_decomposition_returns_confirmed_decomposition(client, auth_headers, holding, audit):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "Apple benefits from stronger supply chain demand.",
            "what_would_change_my_mind": "Material deterioration in fundamentals.",
            "confidence": "medium",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]

    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "macro_theme",
            "monitorability": "medium",
            "decomposition_confidence": 0.7,
            "claims": [
                {
                    "claim_text": "Upstream demand remains strong.",
                    "claim_type": "demand",
                    "confidence": 0.7,
                    "entities": [
                        {
                            "entity_name": "TSMC",
                            "entity_ticker": "TSM",
                            "entity_type": "supplier",
                            "relation_type": "validated_by",
                            "rationale": "TSMC is a proxy for supply chain demand.",
                            "confidence": 0.7,
                            "confirmation_required": True,
                            "signals": [
                                {
                                    "signal_type": "news_topic",
                                    "signal_label": "TSMC demand commentary",
                                    "signal_config_json": {},
                                    "rationale": "Proxy commentary matters.",
                                    "confidence": 0.7,
                                    "confirmation_required": True,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.7,
        latency_ms=120,
        failure_reason=None,
    )

    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        decompose_response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    decomposition = decompose_response.json()["decomposition"]
    entity = decomposition["claims"][0]["entities"][0]
    signal = entity["signals"][0]

    confirm_response = await client.post(
        f"/api/theses/{thesis_id}/decomposition/confirm",
        json={
            "decomposition_id": decomposition["id"],
            "entities": [{"id": entity["id"], "user_confirmed": True}],
            "signals": [{"id": signal["id"], "user_confirmed": True, "active": True}],
        },
        headers=auth_headers,
    )
    assert confirm_response.status_code == 200
    audit.assert_awaited_once()
    assert str(audit.await_args.args[0]) == thesis_id

    latest_response = await client.get(f"/api/theses/{thesis_id}/decomposition", headers=auth_headers)
    assert latest_response.status_code == 200
    envelope = latest_response.json()
    assert envelope["status"] == "confirmed"
    assert envelope["decomposition"] is not None
    assert envelope["decomposition"]["status"] == "confirmed"
    assert envelope["decomposition"]["claims"][0]["entities"][0]["signals"][0]["active"] is True


async def test_get_latest_decomposition_returns_404_when_missing(client, auth_headers):
    response = await client.get("/api/theses/00000000-0000-0000-0000-000000000000/decomposition", headers=auth_headers)
    assert response.status_code == 404


async def test_confirmation_and_audit_share_one_commit(
    client, auth_headers, db, holding, test_user, job_session_factory, monkeypatch, audit,
):
    from fastapi import HTTPException
    from sqlalchemy import select

    from app.config import settings
    from app.models.background_work import BackgroundWork
    from app.models.thesis import Thesis
    from app.models.thesis_decomposition import ThesisDecomposition
    from app.services.background_work import enqueue_work, run_work

    monkeypatch.setattr(settings, "run_work_inline", False)
    thesis = Thesis(
        user_id=test_user.id, holding_id=holding["id"], status="active", why_own_it="Sales grow.",
        interpretation={"watch_hints": ["old"]}, historical_audit_status="ready",
        historical_audit_results=[{"description": "old"}],
    )
    db.add(thesis)
    await db.flush()
    old = ThesisDecomposition(thesis_id=thesis.id, version=1, status="confirmed")
    db.add(old)
    await db.commit()
    url = f"/api/theses/{thesis.id}/decomposition/confirm"
    body = {"decomposition_id": str(old.id)}

    async def fail_after_enqueue(*args, **kwargs):
        await enqueue_work(*args, **kwargs)
        raise HTTPException(503, "Save interrupted")

    with patch("app.routes.thesis.enqueue_work", side_effect=fail_after_enqueue):
        assert (await client.post(url, headers=auth_headers, json=body)).status_code == 503
    await db.refresh(thesis)
    await db.refresh(old)
    assert old.status == "confirmed" and thesis.interpretation == {"watch_hints": ["old"]}
    assert thesis.historical_audit_status == "ready"
    assert await db.scalar(select(BackgroundWork.id)) is None

    assert (await client.post(url, headers=auth_headers, json=body)).status_code == 200
    await db.refresh(thesis)
    assert thesis.interpretation is None
    assert thesis.historical_audit_status is None and thesis.historical_audit_results is None
    job = (await db.scalars(select(BackgroundWork))).one()
    assert (job.kind, job.thesis_id, job.status) == ("historical_audit", thesis.id, "pending")
    audit.assert_not_awaited()

    # A completed audit must survive a delayed job and an identical confirmation.
    thesis.historical_audit_status = "empty"
    await db.commit()
    assert await run_work(job_session_factory, job.id) == "completed"
    assert (await client.post(url, headers=auth_headers, json=body)).status_code == 200
    await db.refresh(thesis)
    assert thesis.historical_audit_status == "empty"
    assert (await db.scalars(select(BackgroundWork.id))).one() == job.id
    audit.assert_not_awaited()


async def test_decompose_failure_falls_back_to_monitorable_floor(client, auth_headers, holding):
    """Never-fail: an unusable gateway result no longer dead-ends the thesis.

    Instead of returning 'failed' with no decomposition, the system persists a
    monitorable baseline floor (an active coarse price-move signal) so the
    thesis is still watched.
    """
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "draft",
            "thesis_kind": "company",
            "why_own_it": "They make iPhones.",
            "what_would_change_my_mind": "Material deterioration in fundamentals.",
            "confidence": "medium",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]

    gateway_result = ReasoningResult(
        success=False,
        status="pending",
        provider="gemini",
        model="gemini-test",
        prompt_version="v1",
        normalized_output=None,
        raw_output=None,
        confidence=None,
        latency_ms=500,
        failure_reason="All providers failed or returned unusable output.",
        retryable=True,
    )
    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    envelope = response.json()
    assert envelope["status"] == "partially_confirmed"
    assert envelope["decomposition"] is not None
    assert "baseline monitoring" in (envelope["message"] or "")

    decomp = envelope["decomposition"]
    assert decomp["monitorability"] == "low"
    signals = [
        s
        for claim in decomp["claims"]
        for entity in claim["entities"]
        for s in entity["signals"]
    ]
    assert any(s["signal_type"] == "price_move" and s["active"] for s in signals)

    # The thesis is monitorable: interpretation is populated.
    thesis_response = await client.get(f"/api/theses/{thesis_id}", headers=auth_headers)
    assert thesis_response.json()["interpretation"] is not None

    decomposition_response = await client.get(f"/api/theses/{thesis_id}/decomposition", headers=auth_headers)
    assert decomposition_response.status_code == 200
    assert decomposition_response.json()["status"] == "partially_confirmed"


@pytest.mark.parametrize("assessment", ["legacy", "direct", "proxy"])
async def test_decompose_auto_activates_direct_high_confidence_signal_and_syncs_interpretation(
    client, auth_headers, holding, assessment,
):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "Revenue should keep growing.",
            "what_would_change_my_mind": "Material deterioration in fundamentals.",
            "confidence": "high",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "business_performance",
            "monitorability": "high",
            "decomposition_confidence": 0.89,
            "claims": [
                {
                    "claim_text": "Revenue should keep growing.",
                    "claim_type": "growth",
                    "confidence": 0.9,
                    "entities": [
                        {
                            "entity_name": "Apple Inc",
                            "entity_ticker": "AAPL",
                            "entity_type": "held_company",
                            "relation_type": "validated_by",
                            "rationale": "Direct company execution matters.",
                            "confidence": 0.96,
                            "confirmation_required": False,
                            "signals": [
                                {
                                    "signal_type": "revenue_growth",
                                    "signal_label": "Apple revenue growth",
                                    "signal_config_json": {"operator": ">=", "threshold": 0.0},
                                    "rationale": "Revenue growth should stay positive.",
                                    "confidence": 0.91,
                                    "confirmation_required": False,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.89,
        latency_ms=120,
        failure_reason=None,
    )
    if assessment != "legacy":
        gateway_result.raw_output["assessment"] = {"kind": "direct"}
        signals = gateway_result.normalized_output["claims"][0]["entities"][0]["signals"]
        signals[0]["signal_config_json"].update(metric="revenue_growth_yoy", central_test=True)
        signals.append({
            "signal_type": "earnings_growth",
            "signal_label": "Apple gross margin trend" if assessment == "proxy" else "Apple earnings growth",
            "signal_config_json": {"metric": "gross_margin" if assessment == "proxy" else "earnings_growth_yoy"},
            "confidence": 0.93, "confirmation_required": False, "central_test": True,
        })
    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    decomposition = response.json()["decomposition"]
    saved = decomposition["claims"][0]["entities"][0]["signals"]
    signal = next(s for s in saved if s["signal_type"] == "revenue_growth")
    assert signal["active"] is True
    assert signal["user_confirmed"] is True
    if assessment == "direct":
        assert decomposition["monitorability"] == "high"
        central = next(s for s in saved if s["signal_type"] == "earnings_growth")
        thesis = (await client.get(f"/api/theses/{thesis_id}", headers=auth_headers)).json()
        assert thesis["interpretation"]["watch_hints"][0]["signal_id"] == central["id"]
        confirm = await client.post(
            f"/api/theses/{thesis_id}/decomposition/confirm",
            json={"decomposition_id": decomposition["id"],
                  "signals": [{"id": central["id"], "user_confirmed": False, "active": False}]},
            headers=auth_headers,
        )
        assert confirm.status_code == 200
        decomposition = (await client.get(f"/api/theses/{thesis_id}/decomposition", headers=auth_headers)).json()["decomposition"]
    if assessment == "legacy":
        assert response.json()["status"] == "confirmed"
    expected = "high" if assessment == "legacy" else "medium"
    assert decomposition["monitorability"] == expected

    thesis_response = await client.get(f"/api/theses/{thesis_id}", headers=auth_headers)
    interpretation = thesis_response.json()["interpretation"]
    assert interpretation is not None
    assert interpretation["monitorability"] == expected
    assert interpretation["watch_hints"][0]["metric"] == "revenue_growth_yoy"
    assert interpretation["watch_hints"][0]["claim_id"] == decomposition["claims"][0]["id"]
    if assessment == "direct":
        restored = await client.post(
            f"/api/theses/{thesis_id}/decomposition/confirm",
            json={"decomposition_id": decomposition["id"],
                  "signals": [{"id": central["id"], "user_confirmed": True, "active": True}]},
            headers=auth_headers,
        )
        assert restored.status_code == 200
        thesis = (await client.get(f"/api/theses/{thesis_id}", headers=auth_headers)).json()
        assert thesis["interpretation"]["monitorability"] == "high"


async def test_decompose_with_mixed_direct_and_review_required_signals_returns_partially_confirmed(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "Revenue should keep growing while supplier demand stays healthy.",
            "what_would_change_my_mind": "Material deterioration in fundamentals.",
            "confidence": "medium",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "business_performance",
            "monitorability": "medium",
            "decomposition_confidence": 0.81,
            "claims": [
                {
                    "claim_text": "Revenue should keep growing.",
                    "claim_type": "growth",
                    "confidence": 0.9,
                    "entities": [
                        {
                            "entity_name": "Apple Inc",
                            "entity_ticker": "AAPL",
                            "entity_type": "held_company",
                            "relation_type": "validated_by",
                            "rationale": "Direct company execution matters.",
                            "confidence": 0.96,
                            "confirmation_required": False,
                            "signals": [
                                {
                                    "signal_type": "revenue_growth",
                                    "signal_label": "Apple revenue growth",
                                    "signal_config_json": {"operator": ">=", "threshold": 0.0},
                                    "rationale": "Revenue growth should stay positive.",
                                    "confidence": 0.91,
                                    "confirmation_required": False,
                                }
                            ],
                        },
                        {
                            "entity_name": "TSMC",
                            "entity_ticker": "TSM",
                            "entity_type": "supplier",
                            "relation_type": "validated_by",
                            "rationale": "Supplier demand is a proxy check.",
                            "confidence": 0.7,
                            "confirmation_required": True,
                            "signals": [
                                {
                                    "signal_type": "news_topic",
                                    "signal_label": "TSMC demand commentary",
                                    "signal_config_json": {},
                                    "rationale": "Proxy commentary needs review first.",
                                    "confidence": 0.68,
                                    "confirmation_required": True,
                                }
                            ],
                        },
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.81,
        latency_ms=120,
        failure_reason=None,
    )
    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    envelope = response.json()
    assert envelope["status"] == "partially_confirmed"
    signals = [
        signal
        for claim in envelope["decomposition"]["claims"]
        for entity in claim["entities"]
        for signal in entity["signals"]
    ]
    assert any(signal["signal_type"] == "revenue_growth" and signal["active"] is True for signal in signals)
    assert any(signal["signal_type"] == "news_topic" and signal["active"] is False for signal in signals)

    latest = await client.get(f"/api/theses/{thesis_id}/decomposition", headers=auth_headers)
    assert latest.status_code == 200
    assert latest.json()["status"] == "partially_confirmed"


async def test_proxy_signal_remains_inactive_and_not_projected(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "Apple benefits from stronger supply chain demand.",
            "what_would_change_my_mind": "Material deterioration in fundamentals.",
            "confidence": "medium",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "macro_theme",
            "monitorability": "medium",
            "decomposition_confidence": 0.61,
            "claims": [
                {
                    "claim_text": "Upstream demand remains strong.",
                    "claim_type": "demand",
                    "confidence": 0.64,
                    "entities": [
                        {
                            "entity_name": "TSMC",
                            "entity_ticker": "TSM",
                            "entity_type": "supplier",
                            "relation_type": "validated_by",
                            "rationale": "TSMC is a proxy for supply chain demand.",
                            "confidence": 0.62,
                            "confirmation_required": True,
                            "signals": [
                                {
                                    "signal_type": "news_topic",
                                    "signal_label": "TSMC demand commentary",
                                    "signal_config_json": {},
                                    "rationale": "Proxy commentary matters.",
                                    "confidence": 0.6,
                                    "confirmation_required": True,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.61,
        latency_ms=120,
        failure_reason=None,
    )
    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    assert response.json()["status"] == "draft"
    signal = response.json()["decomposition"]["claims"][0]["entities"][0]["signals"][0]
    assert signal["active"] is False
    assert signal["user_confirmed"] is None

    thesis_response = await client.get(f"/api/theses/{thesis_id}", headers=auth_headers)
    assert thesis_response.json()["interpretation"] is None


async def test_margin_proxy_signal_requires_review_and_does_not_auto_activate(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "Gross margins should stay healthy.",
            "what_would_change_my_mind": "Gross margin compression would weaken the case.",
            "confidence": "medium",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "unit_economics",
            "monitorability": "high",
            "decomposition_confidence": 0.84,
            "claims": [
                {
                    "claim_text": "Gross margins stay healthy.",
                    "claim_type": "profitability",
                    "confidence": 0.86,
                    "entities": [
                        {
                            "entity_name": "Apple Inc",
                            "entity_ticker": "AAPL",
                            "entity_type": "held_company",
                            "relation_type": "validated_by",
                            "rationale": "Company margin trend matters directly.",
                            "confidence": 0.93,
                            "confirmation_required": False,
                            "signals": [
                                {
                                    "signal_type": "earnings_growth",
                                    "signal_label": "Apple gross margin trend",
                                    "signal_config_json": {"metric": "gross_margin", "operator": ">="},
                                    "rationale": "Gross margin compression would weaken the case.",
                                    "confidence": 0.92,
                                    "confirmation_required": False,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.84,
        latency_ms=120,
        failure_reason=None,
    )
    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    signal = response.json()["decomposition"]["claims"][0]["entities"][0]["signals"][0]
    assert signal["active"] is False
    assert signal["user_confirmed"] is None
    assert signal["confirmation_required"] is True
    assert signal["signal_config_json"]["proxy_review_required"] is True
    assert response.json()["decomposition"]["monitorability"] != "high"

    thesis_response = await client.get(f"/api/theses/{thesis_id}", headers=auth_headers)
    assert thesis_response.json()["interpretation"] is None


async def test_internal_kpi_proxy_requires_review_and_does_not_auto_activate(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "Capacity should convert into signed customer demand.",
            "what_would_change_my_mind": "Contracted demand stops showing up.",
            "confidence": "medium",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="openai",
        model="gpt-5.5",
        prompt_version="v1",
        normalized_output={
            "reason_type": "business_performance",
            "monitorability": "medium",
            "decomposition_confidence": 0.82,
            "claims": [
                {
                    "claim_text": "Capacity expansion keeps converting into signed customer demand.",
                    "claim_type": "demand",
                    "confidence": 0.82,
                    "entities": [
                        {
                            "entity_name": "Apple Inc",
                            "entity_ticker": "AAPL",
                            "entity_type": "held_company",
                            "relation_type": "validated_by",
                            "rationale": "Buildout must become contracted demand.",
                            "confidence": 0.86,
                            "confirmation_required": False,
                            "signals": [
                                {
                                    "signal_type": "revenue_growth",
                                    "signal_label": "ORCL remaining performance obligations growth",
                                    "signal_config_json": {},
                                    "rationale": "RPO indicates contracted future revenue.",
                                    "confidence": 0.82,
                                    "confirmation_required": False,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "openai"},
        confidence=0.82,
        latency_ms=120,
        failure_reason=None,
    )
    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    signal = response.json()["decomposition"]["claims"][0]["entities"][0]["signals"][0]
    assert signal["active"] is False
    assert signal["confirmation_required"] is True
    assert signal["signal_config_json"]["proxy_source_metric"] == "remaining_performance_obligations_growth"
    assert signal["signal_config_json"]["proxy_review_required"] is True


async def test_confirm_decomposition_activates_proxy_signal_and_updates_status(client, auth_headers, holding, audit):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "Apple benefits from stronger supply chain demand.",
            "what_would_change_my_mind": "Material deterioration in fundamentals.",
            "confidence": "medium",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "macro_theme",
            "monitorability": "medium",
            "decomposition_confidence": 0.7,
            "claims": [
                {
                    "claim_text": "Upstream demand remains strong.",
                    "claim_type": "demand",
                    "confidence": 0.7,
                    "entities": [
                        {
                            "entity_name": "TSMC",
                            "entity_ticker": "TSM",
                            "entity_type": "supplier",
                            "relation_type": "validated_by",
                            "rationale": "TSMC is a proxy for supply chain demand.",
                            "confidence": 0.7,
                            "confirmation_required": True,
                            "signals": [
                                {
                                    "signal_type": "news_topic",
                                    "signal_label": "TSMC demand commentary",
                                    "signal_config_json": {},
                                    "rationale": "Proxy commentary matters.",
                                    "confidence": 0.7,
                                    "confirmation_required": True,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.7,
        latency_ms=120,
        failure_reason=None,
    )
    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        decompose_response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    decomposition = decompose_response.json()["decomposition"]
    entity = decomposition["claims"][0]["entities"][0]
    signal = entity["signals"][0]

    response = await client.post(
        f"/api/theses/{thesis_id}/decomposition/confirm",
        json={
            "decomposition_id": decomposition["id"],
            "entities": [{"id": entity["id"], "user_confirmed": True}],
            "signals": [{"id": signal["id"], "user_confirmed": True, "active": True}],
        },
        headers=auth_headers,
    )

    assert response.status_code == 200
    envelope = response.json()
    assert envelope["status"] == "confirmed"
    confirmed_signal = envelope["decomposition"]["claims"][0]["entities"][0]["signals"][0]
    assert confirmed_signal["user_confirmed"] is True
    assert confirmed_signal["active"] is True


async def test_decompose_auto_activates_strong_held_company_transcript_signal(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "Blackwell deployment keeps strengthening demand.",
            "what_would_change_my_mind": "Deployment bottlenecks emerge.",
            "confidence": "high",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "business_performance",
            "monitorability": "high",
            "decomposition_confidence": 0.88,
            "claims": [
                {
                    "claim_text": "Blackwell deployment continues on plan.",
                    "claim_type": "growth",
                    "confidence": 0.9,
                    "entities": [
                        {
                            "entity_name": holding["name"],
                            "entity_ticker": holding["ticker"],
                            "entity_type": "held_company",
                            "relation_type": "validated_by",
                            "rationale": "Management commentary confirms rollout health.",
                            "confidence": 0.95,
                            "confirmation_required": False,
                            "signals": [
                                {
                                    "signal_type": "transcript_topic",
                                    "signal_label": "NVDA Blackwell deployment",
                                    "signal_config_json": {"topic": "Blackwell deployment"},
                                    "rationale": "Transcript discussion should confirm rollout progress.",
                                    "confidence": 0.93,
                                    "confirmation_required": False,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.88,
        latency_ms=120,
        failure_reason=None,
    )

    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    assert response.json()["status"] == "confirmed"
    signal = response.json()["decomposition"]["claims"][0]["entities"][0]["signals"][0]
    assert signal["active"] is True
    assert signal["user_confirmed"] is True
    assert signal["signal_config_json"]["direction"] == "supports"
    assert signal["signal_config_json"]["watch_for"] == "Blackwell deployment"

    thesis_response = await client.get(f"/api/theses/{thesis_id}", headers=auth_headers)
    interpretation = thesis_response.json()["interpretation"]
    assert interpretation is not None
    assert interpretation["watch_hints"][0]["kind"] == "news_watch"
    assert interpretation["watch_hints"][0]["watch_for"] == "Blackwell deployment"
    assert interpretation["watch_hints"][0]["direction"] == "supports"


async def test_decompose_auto_activates_held_company_news_topic_without_entity_ticker(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "Demand commentary should keep validating the case.",
            "what_would_change_my_mind": "Demand weakens materially.",
            "confidence": "high",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "business_performance",
            "monitorability": "high",
            "decomposition_confidence": 0.88,
            "claims": [
                {
                    "claim_text": "Demand commentary keeps validating the case.",
                    "claim_type": "growth",
                    "confidence": 0.9,
                    "entities": [
                        {
                            "entity_name": holding["name"],
                            "entity_type": "held_company",
                            "relation_type": "validated_by",
                            "rationale": "Direct company commentary matters.",
                            "confidence": 0.95,
                            "confirmation_required": False,
                            "signals": [
                                {
                                    "signal_type": "news_topic",
                                    "signal_label": "Apple services demand news",
                                    "signal_config_json": {"topic": "services demand"},
                                    "rationale": "News should confirm demand stays healthy.",
                                    "confidence": 0.86,
                                    "confirmation_required": False,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.88,
        latency_ms=120,
        failure_reason=None,
    )

    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    signal = response.json()["decomposition"]["claims"][0]["entities"][0]["signals"][0]
    assert signal["active"] is True
    assert signal["user_confirmed"] is True
    assert signal["signal_config_json"]["watch_for"] == "services demand"


async def test_decompose_auto_activates_high_confidence_held_company_support_news_topic(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "The company should stay in the center of a favorable theme.",
            "what_would_change_my_mind": "It falls out of the conversation.",
            "confidence": "high",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="openai",
        model="gpt-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "business_performance",
            "monitorability": "high",
            "decomposition_confidence": 0.85,
            "claims": [
                {
                    "claim_text": "The company should remain a visible beneficiary of the theme.",
                    "claim_type": "growth",
                    "confidence": 0.86,
                    "entities": [
                        {
                            "entity_name": holding["name"],
                            "entity_ticker": holding["ticker"],
                            "entity_type": "held_company",
                            "relation_type": "validated_by",
                            "rationale": "The market should keep discussing the company as a beneficiary.",
                            "confidence": 0.92,
                            "confirmation_required": False,
                            "signals": [
                                {
                                    "signal_type": "news_topic",
                                    "signal_label": f'{holding["ticker"]} beneficiary mentions',
                                    "signal_config_json": {
                                        "topic": f'{holding["ticker"]} beneficiary mentions',
                                        "watch_for": f'{holding["ticker"]} beneficiary mentions',
                                        "direction": "supports",
                                    },
                                    "rationale": "The company should keep appearing as a clear beneficiary in news coverage.",
                                    "confidence": 0.82,
                                    "confirmation_required": True,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "openai"},
        confidence=0.85,
        latency_ms=100,
        failure_reason=None,
    )

    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    signal = response.json()["decomposition"]["claims"][0]["entities"][0]["signals"][0]
    assert signal["active"] is True
    assert signal["user_confirmed"] is True


async def test_decompose_auto_activates_explicit_high_confidence_threat_watch(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "Regulatory access must stay open.",
            "what_would_change_my_mind": "A direct restriction would break the case.",
            "confidence": "high",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "regulatory",
            "monitorability": "high",
            "decomposition_confidence": 0.87,
            "claims": [
                {
                    "claim_text": "The FDA does not restrict access.",
                    "claim_type": "risk",
                    "confidence": 0.9,
                    "entities": [
                        {
                            "entity_name": "FDA",
                            "entity_type": "other",
                            "relation_type": "threatened_by",
                            "rationale": "Regulatory restriction would directly break the case.",
                            "confidence": 0.9,
                            "confirmation_required": True,
                            "signals": [
                                {
                                    "signal_type": "news_topic",
                                    "signal_label": "FDA restriction news",
                                    "signal_config_json": {"topic": "FDA restriction"},
                                    "rationale": "Restriction news would threaten the case.",
                                    "confidence": 0.86,
                                    "confirmation_required": True,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.87,
        latency_ms=120,
        failure_reason=None,
    )

    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    signal = response.json()["decomposition"]["claims"][0]["entities"][0]["signals"][0]
    assert signal["active"] is True
    assert signal["user_confirmed"] is True
    assert signal["signal_config_json"]["direction"] == "threatens"


async def test_decompose_auto_activates_explicit_high_confidence_transcript_watch(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "Management needs a credible replacement plan.",
            "what_would_change_my_mind": "No credible replacement plan emerges.",
            "confidence": "high",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "business_performance",
            "monitorability": "high",
            "decomposition_confidence": 0.86,
            "claims": [
                {
                    "claim_text": "Management presents a credible replacement path.",
                    "claim_type": "growth",
                    "confidence": 0.88,
                    "entities": [
                        {
                            "entity_name": holding["name"],
                            "entity_ticker": holding["ticker"],
                            "entity_type": "held_company",
                            "relation_type": "validated_by",
                            "rationale": "Management commentary should confirm contingency planning.",
                            "confidence": 0.9,
                            "confirmation_required": True,
                            "signals": [
                                {
                                    "signal_type": "transcript_topic",
                                    "signal_label": "Management replacement path discussion",
                                    "signal_config_json": {"topic": "replacement path discussion"},
                                    "rationale": "Transcript discussion should confirm a credible replacement path.",
                                    "confidence": 0.82,
                                    "confirmation_required": True,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.86,
        latency_ms=120,
        failure_reason=None,
    )

    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    signal = response.json()["decomposition"]["claims"][0]["entities"][0]["signals"][0]
    assert signal["active"] is True
    assert signal["user_confirmed"] is True
    assert signal["signal_config_json"]["watch_for"] == "replacement path discussion"


async def test_decompose_adds_active_integration_companion_watches(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "The acquisition should add new revenue without becoming overhead drag.",
            "what_would_change_my_mind": "The deal adds cost without clear new revenue traction.",
            "confidence": "high",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "business_performance",
            "monitorability": "high",
            "decomposition_confidence": 0.84,
            "claims": [
                {
                    "claim_text": "The acquisition adds a clear new revenue line without overhead drag.",
                    "claim_type": "growth",
                    "confidence": 0.86,
                    "entities": [
                        {
                            "entity_name": "TargetCo",
                            "entity_ticker": "TGCO",
                            "entity_type": "held_company",
                            "relation_type": "validated_by",
                            "rationale": "The deal must add revenue rather than just overhead.",
                            "confidence": 0.84,
                            "confirmation_required": False,
                            "signals": [
                                {
                                    "signal_type": "revenue_growth",
                                    "signal_label": "TargetCo revenue contribution",
                                    "signal_config_json": {"operator": ">=", "threshold_pct": 0.0},
                                    "rationale": "Sales should grow.",
                                    "confidence": 0.84,
                                    "confirmation_required": False,
                                },
                                {
                                    "signal_type": "earnings_growth",
                                    "signal_label": "TargetCo acquisition cost impact",
                                    "signal_config_json": {"operator": ">=", "threshold_pct": 0.0},
                                    "rationale": "Cost impact should not turn into overhead drag.",
                                    "confidence": 0.84,
                                    "confirmation_required": False,
                                },
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.84,
        latency_ms=120,
        failure_reason=None,
    )

    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    signals = response.json()["decomposition"]["claims"][0]["entities"][0]["signals"]
    active_news_topics = [s for s in signals if s["signal_type"] == "news_topic" and s["active"]]
    assert {s["signal_label"] for s in active_news_topics} == {
        "TGCO TargetCo integration revenue traction",
        "TGCO TargetCo integration overhead drag",
    }


async def test_decompose_auto_activates_explicit_integration_topic_on_non_primary_entity(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "The acquisition should deepen monetization without integration drag.",
            "what_would_change_my_mind": "The acquisition fails to deepen monetization or turns into overhead drag.",
            "confidence": "high",
            "review_cadence_days": 21,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "business_performance",
            "monitorability": "high",
            "decomposition_confidence": 0.84,
            "claims": [
                {
                    "claim_text": "The acquisition deepens monetization without becoming overhead drag.",
                    "claim_type": "growth",
                    "confidence": 0.86,
                    "entities": [
                        {
                            "entity_name": "TargetCo",
                            "entity_ticker": "TGCO",
                            "entity_type": "held_company",
                            "relation_type": "validated_by",
                            "rationale": "Integration should deepen subscription monetization.",
                            "confidence": 0.84,
                            "confirmation_required": False,
                            "signals": [
                                {
                                    "signal_type": "news_topic",
                                    "signal_label": "TargetCo integration monetization progress",
                                    "signal_config_json": {
                                        "topic": "TargetCo integration monetization progress",
                                        "watch_for": "TargetCo integration monetization progress",
                                        "direction": "supports",
                                    },
                                    "rationale": "Integration progress should show up as clearer monetization traction.",
                                    "confidence": 0.82,
                                    "confirmation_required": True,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.84,
        latency_ms=120,
        failure_reason=None,
    )

    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    signal = response.json()["decomposition"]["claims"][0]["entities"][0]["signals"][0]
    assert signal["active"] is True
    assert signal["user_confirmed"] is True


async def test_decompose_adds_fallback_regulatory_watch_when_model_misses_it(client, auth_headers, holding):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "Services should keep compounding and the installed base should stay sticky.",
            "must_remain_true": "Services revenue keeps growing double digits.",
            "what_would_change_my_mind": "Regulatory pressure forces meaningful changes to App Store economics without a replacement monetization path.",
            "confidence": "high",
            "review_cadence_days": 21,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "business_performance",
            "monitorability": "high",
            "decomposition_confidence": 0.9,
            "claims": [
                {
                    "claim_text": "Services revenue keeps compounding.",
                    "claim_type": "growth",
                    "confidence": 0.9,
                    "entities": [
                        {
                            "entity_name": holding["name"],
                            "entity_ticker": holding["ticker"],
                            "entity_type": "held_company",
                            "relation_type": "validated_by",
                            "rationale": "Services growth matters most.",
                            "confidence": 0.95,
                            "confirmation_required": False,
                            "signals": [
                                {
                                    "signal_type": "revenue_growth",
                                    "signal_label": "AAPL Services revenue growth",
                                    "signal_config_json": {"operator": ">=", "threshold_pct": 10.0},
                                    "rationale": "Double-digit services growth is required.",
                                    "confidence": 0.95,
                                    "confirmation_required": False,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.9,
        latency_ms=120,
        failure_reason=None,
    )

    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    signals = response.json()["decomposition"]["claims"][0]["entities"][0]["signals"]
    fallback_watch = next(s for s in signals if s["signal_type"] == "news_watch")
    assert fallback_watch["active"] is True
    assert fallback_watch["user_confirmed"] is True
    assert fallback_watch["signal_config_json"]["quality"]["status"] == "ready"
    assert "App Store economics" in fallback_watch["signal_config_json"]["watch_for"]


@pytest.mark.parametrize("multiple_claims", [False, True])
async def test_decompose_adds_fallback_credit_and_usage_watches_when_model_misses_them(client, auth_headers, holding, multiple_claims):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "Merchant adoption and repeat user growth should keep driving gross merchandise volume while the funding model stays available.",
            "must_remain_true": "Funding capacity remains available without ugly credit deterioration.",
            "what_would_change_my_mind": "Funding costs spike and management cannot offset them, delinquencies rise enough to show underwriting is breaking, or merchant growth stalls and repeat usage weakens.",
            "confidence": "high",
            "review_cadence_days": 21,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "business_performance",
            "monitorability": "high",
            "decomposition_confidence": 0.9,
            "claims": [
                {
                    "claim_text": "Gross merchandise volume keeps compounding.",
                    "claim_type": "growth",
                    "confidence": 0.9,
                    "entities": [
                        {
                            "entity_name": holding["name"],
                            "entity_ticker": holding["ticker"],
                            "entity_type": "held_company",
                            "relation_type": "validated_by",
                            "rationale": "Volume growth matters most.",
                            "confidence": 0.95,
                            "confirmation_required": False,
                            "signals": [
                                {
                                    "signal_type": "revenue_growth",
                                    "signal_label": "Gross merchandise volume growth",
                                    "signal_config_json": {"operator": ">=", "threshold_pct": 0.0},
                                    "rationale": "Volume growth validates demand.",
                                    "confidence": 0.95,
                                    "confirmation_required": False,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.9,
        latency_ms=120,
        failure_reason=None,
    )

    if multiple_claims:
        claims = gateway_result.normalized_output["claims"]
        claims[0]["confidence"] = 0.6
        claims.append(dict(claim_text="Funding capacity stays available and credit quality holds.",
                           claim_type="risk", confidence=0.9,
                           entities=[dict(claims[0]["entities"][0], signals=[])]))
    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    assert response.status_code == 201
    saved = response.json()["decomposition"]["claims"]
    signals = saved[-1]["entities"][0]["signals"]
    if multiple_claims:
        assert not any(s["signal_type"] == "news_watch" for s in saved[0]["entities"][0]["signals"])
    fallback_watches = [s for s in signals if s["signal_type"] == "news_watch" and s["active"]]
    watch_fors = {s["signal_config_json"]["watch_for"] for s in fallback_watches}
    assert "funding costs spike or funding capacity tightens and management cannot offset it" in watch_fors
    assert "delinquencies rise enough to show underwriting is breaking" in watch_fors
    assert ("merchant growth stalls and repeat usage weakens materially" in watch_fors) == (not multiple_claims)


async def test_confirm_decomposition_can_reject_active_signal_and_clear_interpretation(
    client, auth_headers, holding, audit,
):
    create = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "Revenue should keep growing.",
            "what_would_change_my_mind": "Material deterioration in fundamentals.",
            "confidence": "high",
            "review_cadence_days": 7,
            "source": "user",
        },
        headers=auth_headers,
    )
    thesis_id = create.json()["id"]
    gateway_result = ReasoningResult(
        success=True,
        status="success",
        provider="anthropic",
        model="claude-test",
        prompt_version="v1",
        normalized_output={
            "reason_type": "business_performance",
            "monitorability": "high",
            "decomposition_confidence": 0.89,
            "claims": [
                {
                    "claim_text": "Revenue should keep growing.",
                    "claim_type": "growth",
                    "confidence": 0.9,
                    "entities": [
                        {
                            "entity_name": "Apple Inc",
                            "entity_ticker": "AAPL",
                            "entity_type": "held_company",
                            "relation_type": "validated_by",
                            "rationale": "Direct company execution matters.",
                            "confidence": 0.96,
                            "confirmation_required": False,
                            "signals": [
                                {
                                    "signal_type": "revenue_growth",
                                    "signal_label": "Apple revenue growth",
                                    "signal_config_json": {"operator": ">=", "threshold": 0.0},
                                    "rationale": "Revenue growth should stay positive.",
                                    "confidence": 0.91,
                                    "confirmation_required": False,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
        raw_output={"provider": "anthropic"},
        confidence=0.89,
        latency_ms=120,
        failure_reason=None,
    )
    with patch("app.services.decomposition.get_reasoning_gateway", return_value=MockGateway(gateway_result)):
        decompose_response = await client.post(f"/api/theses/{thesis_id}/decompose", headers=auth_headers)

    decomposition = decompose_response.json()["decomposition"]
    entity = decomposition["claims"][0]["entities"][0]
    signal = entity["signals"][0]

    response = await client.post(
        f"/api/theses/{thesis_id}/decomposition/confirm",
        json={
            "decomposition_id": decomposition["id"],
            "entities": [{"id": entity["id"], "user_confirmed": False}],
            "signals": [{"id": signal["id"], "user_confirmed": False, "active": False}],
        },
        headers=auth_headers,
    )

    assert response.status_code == 200
    envelope = response.json()
    assert envelope["status"] == "rejected"
    rejected_signal = envelope["decomposition"]["claims"][0]["entities"][0]["signals"][0]
    assert rejected_signal["user_confirmed"] is False
    assert rejected_signal["active"] is False

    thesis_response = await client.get(f"/api/theses/{thesis_id}", headers=auth_headers)
    assert thesis_response.json()["interpretation"] is None


async def test_thesis_routes_require_auth(client, holding):
    response = await client.get(f"/api/theses/holding/{holding['id']}")
    assert response.status_code == 403
