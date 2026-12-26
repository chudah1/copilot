import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models.conviction_log_entry import ConvictionLogEntry
from app.models.holding import Holding
from app.models.onboarding_state import OnboardingState
from app.models.thesis import Thesis
from app.services.ai_thesis import SynthesisOutput


@pytest.fixture
async def holding(db, test_user):
    holding = Holding(user_id=test_user.id, ticker="TEST", name="Test", quantity=1, average_cost_basis=10)
    db.add(holding)
    await db.commit()
    return holding


@pytest.mark.parametrize(("new_user", "complete_wizard"), [(False, True), (True, True), (False, False)])
async def test_two_tabs_can_only_save_one_written_case(
    client, db, auth_headers, test_user, holding, new_user, complete_wizard,
):
    if not new_user:
        db.add(OnboardingState(user_id=test_user.id))
        await db.commit()
    barrier = asyncio.Barrier(2)

    async def synthesize(**kwargs):
        # Both requests have passed preflight before either can write.
        await asyncio.wait_for(barrier.wait(), timeout=3)
        return SynthesisOutput(
            why_own_it=kwargs["answer1"], must_remain_true="Demand holds.",
            what_would_change_my_mind=kwargs["answer2"], ai_summary="Growth.", interpretation={},
        )

    async def save(reason, choice):
        return await client.post("/api/onboarding/synthesize", headers=auth_headers, json={
            "holding_id": str(holding.id), "question1": "Why?", "answer1": reason,
            "question2": "When?", "answer2": "Sales shrink.", "complete_wizard": complete_wizard,
            "profile_choice": choice,
        })

    choices = {"Sales grow.": "thesis_driven", "Costs fall.": "hearsay_driven"} if new_user else {
        "Sales grow.": None, "Costs fall.": None,
    }
    with (
        patch("app.routes.onboarding.synthesize_thesis_from_qa", side_effect=synthesize),
        patch("app.services.check_now.run_first_pulse", AsyncMock()) as check,
        patch("app.jobs.digest_builder.build_first_digest_for_user", AsyncMock()) as digest,
    ):
        responses = await asyncio.gather(*(save(*args) for args in choices.items()))

    assert sorted(r.status_code for r in responses) == [201, 409]
    winner = next(r.json() for r in responses if r.status_code == 201)
    thesis = (await db.scalars(select(Thesis).where(Thesis.holding_id == holding.id))).one()
    assert str(thesis.id) == winner["thesis_id"]
    entry = (await db.scalars(select(ConvictionLogEntry).where(ConvictionLogEntry.holding_id == holding.id))).one()
    assert entry.thesis_id == thesis.id
    state = (await db.scalars(select(OnboardingState).where(OnboardingState.user_id == test_user.id))).one()
    assert state.reasons_written_count == 1
    assert state.investor_profile == choices[thesis.why_own_it]
    check.assert_awaited_once_with(test_user.id, holding.id)
    if complete_wizard:
        digest.assert_awaited_once_with(test_user.id)
    else:
        digest.assert_not_awaited()


@pytest.mark.parametrize(("change", "expected"), [("delete", 404), ("reticker", 409)])
async def test_cannot_save_against_a_changed_holding(client, db, auth_headers, holding, change, expected):
    async def synthesize(**kwargs):
        # Another session changes this holding while the model is running.
        if change == "delete":
            await db.delete(holding)
        else:
            holding.ticker = "OTHER"
        await db.commit()
        return SynthesisOutput(
            why_own_it="Sales grow.", must_remain_true="Demand holds.",
            what_would_change_my_mind="Sales shrink.", ai_summary="Growth.", interpretation={},
        )

    with (
        patch("app.routes.onboarding.synthesize_thesis_from_qa", side_effect=synthesize),
        patch("app.services.check_now.run_first_pulse", AsyncMock()) as check,
        patch("app.jobs.digest_builder.build_first_digest_for_user", AsyncMock()) as digest,
    ):
        response = await client.post("/api/onboarding/synthesize", headers=auth_headers, json={
            "holding_id": str(holding.id), "question1": "Why?", "answer1": "Sales grow.",
            "question2": "When?", "answer2": "Sales shrink.", "complete_wizard": True,
        })
    assert response.status_code == expected
    assert await db.scalar(select(Thesis.id)) is None
    assert await db.scalar(select(OnboardingState.id)) is None
    check.assert_not_awaited()
    digest.assert_not_awaited()


async def test_two_direct_saves_use_the_same_creation_lock(client, db, auth_headers, holding):
    async def save(reason):
        return await client.post("/api/theses", headers=auth_headers, json={
            "holding_id": str(holding.id), "why_own_it": reason,
            "what_would_change_my_mind": "Demand falls.", "status": "active",
        })

    with patch("app.services.check_now.run_first_pulse", AsyncMock()) as check:
        responses = await asyncio.gather(save("Sales grow."), save("Costs fall."))
    assert sorted(r.status_code for r in responses) == [201, 409]
    assert (await db.scalars(select(Thesis.id))).one() is not None
    check.assert_awaited_once()
