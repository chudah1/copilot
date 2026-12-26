"""Activation counts committed product actions, not clicks or repeated saves."""
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.config import settings
from app.limiter import limiter
from app.models.activation import Activation
from app.models.holding import Holding
from app.models.onboarding_draft import OnboardingDraft
from app.models.thesis import Thesis
from app.services.ai_thesis import SynthesisOutput
from tests.test_quarterly_research import payload


@pytest.fixture(autouse=True)
def enable_metrics(monkeypatch):
    monkeypatch.setattr(settings, "metrics_token", "test-only")
    monkeypatch.setattr(settings, "enable_public_registration", True)
    monkeypatch.setattr(limiter, "enabled", False)


@pytest.fixture
async def holding(db, test_user, monkeypatch):
    monkeypatch.setattr("app.services.check_now.run_first_pulse", AsyncMock())
    row = Holding(user_id=test_user.id, ticker="TEST", name="Test", quantity=1, average_cost_basis=10)
    db.add(row)
    await db.commit()
    return row


def visitor_header(visitor):
    return {"X-Penkeep-Visitor": str(visitor)}


async def test_registration_not_login_or_duplicate(client, db):
    new, returning = uuid4(), uuid4()
    body = {"email": "fresh@example.com", "password": "test-only-123"}
    assert (await client.post("/api/auth/register", headers=visitor_header(new), json=body)).status_code == 201
    entry = await db.get(Activation, new)
    assert entry.visited_at and entry.signed_up_at
    headers = visitor_header(returning)
    assert (await client.post("/api/auth/register", headers=headers, json=body)).status_code == 409
    assert (await client.post("/api/auth/login", headers=headers, json=body)).status_code == 200
    assert await db.get(Activation, returning) is None


async def test_google_only_counts_new_identities(client, db, monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", "test-only")
    new, returning = uuid4(), uuid4()
    claims = {"sub": "test-id", "email": "fresh@example.com", "email_verified": True}
    with patch("app.routes.auth.verify_oauth2_token", return_value=claims):
        for visitor in (new, returning):
            claims["nonce"] = (await client.post("/api/auth/google/challenge")).json()["nonce"]
            result = await client.post("/api/auth/google", headers=visitor_header(visitor), json={"credential": "fake"})
            assert result.status_code == 200
    assert (await db.get(Activation, new)).signed_up_at
    assert await db.get(Activation, returning) is None


async def test_follow_only_records_a_new_subscription(client, db, auth_headers):
    new, repeat = uuid4(), uuid4()
    with patch("app.services.research_follows.get_company_facts", AsyncMock(return_value=("1", payload()))):
        for visitor in (new, repeat):
            result = await client.post("/api/research/following", json={"ticker": "TEST"},
                                       headers=auth_headers | visitor_header(visitor))
            assert result.status_code == 200
    entry = await db.get(Activation, new)
    assert entry.followed_at and entry.returned_after_follow is False
    assert await db.get(Activation, repeat) is None


@pytest.mark.parametrize(("header", "reason"), [
    ({}, "Sales grow."), (visitor_header("not-a-uuid"), "Sales grow."), (visitor_header(uuid4()), "  "),
])
async def test_untracked_saves_still_succeed(client, db, auth_headers, holding, header, reason):
    result = await client.post("/api/theses", headers=auth_headers | header, json={
        "holding_id": str(holding.id), "status": "active", "why_own_it": reason,
        "what_would_change_my_mind": "Sales shrink.",
    })
    assert result.status_code == 201
    assert await db.scalar(select(Activation.visitor_id)) is None


@pytest.mark.parametrize("status", ["draft", "active"])
async def test_first_active_reason_not_draft_or_edit(client, db, auth_headers, holding, status):
    new, edit = uuid4(), uuid4()
    headers = auth_headers | visitor_header(new)
    result = await client.post("/api/theses", headers=headers, json={
        "holding_id": str(holding.id), "status": status, "why_own_it": "Sales grow.",
        "what_would_change_my_mind": "Sales shrink.",
    })
    assert result.status_code == 201
    url = "/api/theses/" + result.json()["id"]
    if status == "draft":
        assert await db.get(Activation, new) is None
        assert (await client.put(url, json={"status": "active"}, headers=headers)).status_code == 200
    assert (await db.get(Activation, new)).reason_saved_at
    result = await client.put(url, headers=auth_headers | visitor_header(edit),
                              json={"status": "active", "why_own_it": "Sales keep growing."})
    assert result.status_code == 200
    assert await db.get(Activation, edit) is None


async def test_wizard_reason(client, db, auth_headers, holding):
    visitor = uuid4()
    output = SynthesisOutput(why_own_it="Sales grow.", must_remain_true="Demand holds.",
                             what_would_change_my_mind="Sales shrink.", ai_summary="Growth.", interpretation={})
    with patch("app.routes.onboarding.synthesize_thesis_from_qa", return_value=output):
        result = await client.post("/api/onboarding/synthesize", headers=auth_headers | visitor_header(visitor), json={
            "holding_id": str(holding.id), "question1": "Why?", "answer1": output.why_own_it,
            "question2": "When?", "answer2": output.what_would_change_my_mind,
        })
    assert result.status_code == 201
    assert (await db.get(Activation, visitor)).reason_saved_at


@pytest.mark.parametrize("choice", [None, "hearsay_driven", "thesis_driven"])
async def test_only_an_explicit_wizard_choice_sets_a_profile(client, db, auth_headers, holding, choice):
    visitor = uuid4()
    headers = auth_headers | visitor_header(visitor) | {"X-Penkeep-Usage": "decisions-v2"}
    output = SynthesisOutput(why_own_it="Sales grow.", must_remain_true="Demand holds.",
                             what_would_change_my_mind="Sales shrink.", ai_summary="Growth.", interpretation={})
    body = {
        "holding_id": str(holding.id), "question1": "Why?", "answer1": output.why_own_it,
        "question2": "When?", "answer2": output.what_would_change_my_mind, "complete_wizard": True,
        "investor_profile": "thesis_driven", "profile_choice": choice,
    }
    with patch("app.routes.onboarding.synthesize_thesis_from_qa", return_value=output) as create, \
            patch("app.jobs.digest_builder.build_first_digest_for_user", AsyncMock()):
        saved = await client.post("/api/onboarding/synthesize", headers=headers, json=body)
        assert saved.status_code == 201
        retry = await client.post("/api/onboarding/synthesize", headers=headers, json=body)
        assert retry.status_code == 409
        create.assert_awaited_once()
    assert (await db.get(Activation, visitor)).profile == choice
    assert (await client.get("/api/onboarding/state", headers=auth_headers)).json()["investor_profile"] == choice


@pytest.mark.parametrize("action", ["keep", "dismiss"])
async def test_only_kept_drafts_count(client, db, auth_headers, holding, action):
    visitor = uuid4()
    thesis = Thesis(user_id=holding.user_id, holding_id=holding.id, status="draft", why_own_it="Sales grow.")
    db.add(thesis)
    await db.flush()
    draft = OnboardingDraft(user_id=holding.user_id, holding_id=holding.id, thesis_id=thesis.id, status="ready")
    db.add(draft)
    await db.commit()
    result = await client.post(f"/api/onboarding/drafts/{draft.id}/review", json={"action": action},
                               headers=auth_headers | visitor_header(visitor))
    assert result.status_code == 204
    entry = await db.get(Activation, visitor)
    if action == "keep":
        assert entry.reason_saved_at
    else:
        assert entry is None
