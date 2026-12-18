from copy import deepcopy
from unittest.mock import AsyncMock, patch

from app.services.ai_thesis import SynthesisOutput
from tests.test_quarterly_research import payload


async def test_research_survives_first_check_and_later_notes(client, auth_headers):
    holding = await client.post("/api/portfolio/holdings", headers=auth_headers, json={
        "ticker": "TEST", "name": "Test", "quantity": 1, "average_cost_basis": 10,
    })
    holding_id = holding.json()["id"]
    log = f"/api/portfolio/holdings/{holding_id}/conviction-log"
    facts = ("1", payload())
    with patch("app.routes.research.get_company_facts", AsyncMock(return_value=facts)):
        report = (await client.get("/api/research/companies/TEST?period=quarterly&as_of=2024-11-02")).json()
    metric = next(m for m in report["metrics"] if m["key"] == "operating_cash_flow")
    question = {
        **metric, "question": "Can operations keep generating cash?",
        "period": report["period"], "as_of": report["as_of"], "period_end": report["period_end"],
    }
    research = {"ticker": "TEST", "questions": [question]}
    body = {
        "holding_id": holding_id, "question1": "Why?", "answer1": "Cash flow is growing.",
        "question2": "What would change your mind?", "answer2": "Two quarters of negative cash flow.",
        "research": research, "complete_wizard": True,
    }
    synthesis = SynthesisOutput(
        why_own_it="Rewritten", must_remain_true="Cash flow stays positive.",
        what_would_change_my_mind="Rewritten", ai_summary="Summary", interpretation={},
    )
    with (
        patch("app.services.case_research.get_company_facts", AsyncMock(return_value=facts)) as load,
        patch("app.routes.onboarding.synthesize_thesis_from_qa", AsyncMock(return_value=synthesis)) as synth,
        patch("app.services.check_now.run_first_pulse", AsyncMock()) as check,
        patch("app.jobs.digest_builder.build_first_digest_for_user", AsyncMock()),
    ):
        async def save(data):
            return await client.post("/api/onboarding/synthesize", headers=auth_headers, json=data)

        for change in [
            {"ticker": "OTHER"}, {"questions": []}, {"questions": [question] * 4},
            {"questions": [{**question, "as_of": "2999-01-01"}]},
            {"questions": [{**question, "question": "   "}]},
        ]:
            assert (await save({**body, "research": {**research, **change}})).status_code == 422
        load.assert_not_awaited()
        altered = deepcopy(body)
        altered["research"]["questions"][0]["sources"][0]["url"] = "https://example.org"
        assert (await save(altered)).status_code == 409
        assert (await save({**body, "research": {**research, "questions": [{**question, "value": 0}]}})).status_code == 409
        load.side_effect = TimeoutError()
        assert (await save(body)).status_code == 503
        load.side_effect = None
        synth.assert_not_awaited()
        check.assert_not_awaited()
        result = await save(body)
        assert result.status_code == 201, result.text
        assert result.json()["why_own_it"] == body["answer1"]
        assert result.json()["what_would_change_my_mind"] == body["answer2"]
        assert (await save(body)).status_code == 409
        note = await client.post(log, headers=auth_headers, json={
            "content": "Next quarter", "research": {**research, "questions": [{**question, "question": "What changed?"}]},
        })
        assert note.status_code == 201, note.text
        check.assert_awaited_once()
        synth.assert_awaited_once()

    entries = (await client.get(log, headers=auth_headers)).json()["entries"]
    assert {e["thesis_id"] for e in entries} == {result.json()["thesis_id"]}
    questions = {e["entry_type"]: e["metadata_json"]["research_questions"][0] for e in entries}
    assert questions["manual_note"]["question"] == "What changed?"
    original = questions["reason_created"]
    assert original["question"] == question["question"]
    assert original["value"] == 40
    assert original["as_of"] == "2024-11-02"
    assert len(original["sources"]) == 2
    assert original["sources"] == metric["sources"]
