import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.limiter import limiter
from app.main import app
from app.services import edgar, idea_research


_URL = "/api/research/ideas/explore"
_QUESTION = "How do streaming services make money?"
_CARDS = "Who earns money when I pay by card?"
_ISSUERS = {
    "CEG": "1868275", "ETN": "1551182", "VRT": "1674101",
    "PYPL": "1633917", "V": "1403161", "JPM": "19617",
    "COST": "909832", "AMZN": "1018724",
}


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(settings, "openai_api_key", "")
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    monkeypatch.setattr(edgar, "_ticker_cik_cache", None)
    monkeypatch.setattr(edgar, "_ticker_names", {})
    directory = AsyncMock(return_value={
        "0": {"ticker": "NFLX", "cik_str": 1, "title": "NETFLIX INC"},
        "1": {"ticker": "DIS", "cik_str": 2, "title": "Walt Disney Co"},
        "2": {"ticker": "ALT", "cik_str": 2, "title": "Walt Disney Co"},
        "3": {"ticker": "AAPL", "cik_str": 3, "title": "Apple Inc."},
    })
    monkeypatch.setattr(edgar, "_request_json", directory)
    return directory


@pytest.fixture
def draft():
    return {
        "title": "Who pays for streaming?",
        "explanation": "Viewers pay subscriptions and advertisers pay to reach viewers.",
        "counterpoint": "The cost of new shows can eat up those fees.",
        "companies": [
            {"ticker": "NFLX", "name": "Netflix, Inc.", "role": "Streaming subscriptions",
             "connection": "Subscribers pay Netflix for shows.", "check": "How much cash goes to content?"},
            {"ticker": "DIS", "name": "The Walt Disney Company", "role": "Studios and streaming",
             "connection": "Disney distributes its own films.", "check": "Is streaming profitable on its own?"},
        ],
    }


@pytest.fixture
def model(monkeypatch, draft):
    monkeypatch.setattr(settings, "openai_api_key", "test-key")
    sdk = MagicMock()
    monkeypatch.setattr("openai.AsyncOpenAI", sdk)
    create = sdk.return_value.__aenter__.return_value.chat.completions.create
    message = SimpleNamespace(content=json.dumps({"idea": draft}))
    create.return_value = SimpleNamespace(choices=[SimpleNamespace(message=message)])
    return sdk, create, message


@pytest.mark.parametrize(("question", "symbols"), [
    ("Who supplies the electricity and equipment AI data centres need?", ["CEG", "ETN", "VRT"]),
    ("Who supplies the electricity and equipment AI data centers need?", ["CEG", "ETN", "VRT"]),
    ("I think the world will need significantly more electricity because of AI. How could I invest in that idea?",
     ["CEG", "ETN", "VRT"]),
    (_CARDS, ["PYPL", "V", "JPM"]),
    ("  Who MAKES money when I pay by card?  ", ["PYPL", "V", "JPM"]),
    ("Why do some companies charge a membership fee?", ["COST", "AMZN"]),
])
async def test_guides_work_without_an_account_provider_or_sec(client, isolated, question, symbols):
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 200
    idea = response.json()
    assert idea["mode"] == "guide" and idea["question"] == question.strip()
    assert [row["ticker"] for row in idea["companies"]] == symbols
    assert all(row["check"].endswith("?") for row in idea["companies"])
    for row in idea["companies"]:
        assert row["filing_url"].startswith(f"https://www.sec.gov/Archives/edgar/data/{_ISSUERS[row['ticker']]}/")
    isolated.assert_not_awaited()


async def test_guide_sources_round_trip_and_reject_untrusted_snapshot_links(client, auth_headers):
    idea = (await client.post(_URL, json={"question": _CARDS})).json()
    url = idea["companies"][0]["filing_url"]
    for invalid in (
        url.replace("https:", "http:"), url.replace("www.sec.gov", "www.sec.gov.example.com"),
        url.replace("/1633917/", "/bad/"), url.replace("/000163391726000024/", "/../"),
        url + "?redirect=elsewhere", url + "#fragment", "javascript:alert(1)",
    ):
        idea["companies"][0]["filing_url"] = invalid
        result = await client.post("/api/research/ideas", headers=auth_headers, json={"idea": idea})
        assert result.status_code == 422
    idea["companies"][0]["filing_url"] = url
    saved = (await client.post("/api/research/ideas", headers=auth_headers, json={"idea": idea})).json()
    result = await client.get(f"/api/research/ideas/{saved['id']}", headers=auth_headers)
    assert result.json()["idea"] == saved["idea"] == idea


@pytest.mark.parametrize("body", [
    {"question": "   abcd "}, {"question": " " * 6}, {"question": "x" * 501},
    {"question": _CARDS, "mode": "guide"}, {"question": "Should I buy Visa?"},
])
async def test_bad_input_and_stock_picks_do_not_invoke_a_provider(client, model, body):
    assert (await client.post(_URL, json=body)).status_code == 422
    model[0].assert_not_called()


async def test_different_topic_is_not_forced_into_a_guide_without_keys(client):
    response = await client.post(_URL, json={"question": "Who makes the chips inside a payment card?"})
    assert response.status_code == 503
    assert "example" in response.json()["detail"]


async def test_rate_limit_stops_work_before_a_paid_call(model, monkeypatch):
    monkeypatch.setattr(limiter, "enabled", True)
    # Keep this bucket separate from other tests using the default loopback client.
    transport = ASGITransport(app=app, client=("192.0.2.17", 1234))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        for _ in range(6):
            assert (await client.post(_URL, json={"question": _CARDS})).status_code == 200
        assert (await client.post(_URL, json={"question": _QUESTION})).status_code == 429
    model[0].assert_not_called()


async def test_custom_question_uses_fast_structured_output_and_one_sec_directory(client, model, isolated):
    sdk, create, _ = model
    response = await client.post(_URL, json={"question": f"  {_QUESTION} "})
    assert response.status_code == 200
    idea = response.json()
    assert idea["mode"] == "generated" and idea["question"] == _QUESTION
    assert [row["name"] for row in idea["companies"]] == ["NETFLIX INC", "Walt Disney Co"]
    assert all("filing_url" not in row for row in idea["companies"])
    isolated.assert_awaited_once_with(edgar.TICKERS_URL)
    create.assert_awaited_once()
    args = create.await_args.kwargs
    assert args["model"] == settings.openai_fast_model
    assert args["response_format"]["json_schema"]["strict"]
    assert "filing_url" not in json.dumps(args["response_format"])
    assert args["max_completion_tokens"] <= 2000
    assert json.loads(args["messages"][1]["content"]) == {"question": _QUESTION}
    assert sdk.call_args.kwargs["max_retries"] == 0


async def test_single_company_answer_can_be_saved_and_reopened(client, model, isolated, auth_headers):
    question = "How does Apple make money from its services?"
    answer = {
        "title": "How Apple earns service fees",
        "explanation": "Customers pay Apple for storage and subscriptions.",
        "counterpoint": "Developers may distribute apps directly.",
        "companies": [{"ticker": "AAPL", "name": "Apple", "role": "App distribution",
                       "connection": "Apple earns commissions.", "check": "How much revenue comes from services?"}],
    }
    model[2].content = json.dumps({"idea": answer})
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 200, response.text
    idea = response.json()
    assert idea["question"] == question
    assert [c["name"] for c in idea["companies"]] == ["Apple Inc."]
    isolated.assert_awaited_once()
    schema = model[1].await_args.kwargs["response_format"]["json_schema"]["schema"]
    assert schema["$defs"]["_Draft"]["properties"]["companies"]["minItems"] == 1
    saved = await client.post("/api/research/ideas", headers=auth_headers, json={"idea": idea})
    assert saved.status_code == 200
    reopened = await client.get(f"/api/research/ideas/{saved.json()['id']}", headers=auth_headers)
    assert reopened.json()["idea"] == idea
    model[1].assert_awaited_once()


@pytest.mark.parametrize("text", [
    "Advertisers buy space during shows.",
    "Developers sell apps through the store.",
    "Studios hold licences for a short period.",
    "You can buy apps through the store.",
    "Short videos attract advertisers.",
])
async def test_commercial_language_does_not_require_another_model_call(client, model, draft, text):
    draft["companies"][0]["connection"] = text
    model[2].content = json.dumps({"idea": draft})
    response = await client.post(_URL, json={"question": _QUESTION})
    assert response.status_code == 200, response.text
    assert response.json()["companies"][0]["connection"] == text
    model[1].assert_awaited_once()


@pytest.mark.parametrize("text", [
    "Buy NFLX now.", "Investors should sell Netflix.", "Hold your shares.",
    "Short Disney.", "Netflix is a strong buy.", "You could buy the stock on dips.",
    "Viewers buy subscriptions. Sell AAPL.", "Customers buy shares in Netflix.",
    "You might buy NFLX.", "I'd buy Netflix.", "I would sell Disney.",
])
async def test_trading_instructions_stay_blocked(client, model, draft, text):
    draft["explanation"] = text
    model[2].content = json.dumps({"idea": draft})
    response = await client.post(_URL, json={"question": _QUESTION})
    assert response.status_code == 422
    assert text not in response.text
    assert model[1].await_count <= 2


@pytest.mark.parametrize("problem", ["unverified", "unsafe", "malformed"])
async def test_invalid_answer_gets_one_bounded_retry(client, model, draft, problem):
    _, create, message = model
    valid = create.return_value
    draft["companies"][0]["name"] = "Unrelated Co" if problem == "unverified" else "Netflix"
    if problem == "unsafe":
        draft["explanation"] = "Revenue grew 15%."
    invalid = "{}" if problem == "malformed" else json.dumps({"idea": draft})
    create.side_effect = [SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=invalid))]), valid]
    response = await client.post(_URL, json={"question": _QUESTION})
    assert response.status_code == 200
    assert response.json()["explanation"] == json.loads(message.content)["idea"]["explanation"]
    assert create.await_count == 2
    first, second = (call.kwargs["messages"] for call in create.await_args_list)
    assert first[1] == second[1] and first[0] != second[0]


async def test_refusal_and_advice_are_not_retried(client, model, monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "fallback-key")
    fallback = AsyncMock()
    monkeypatch.setattr(idea_research, "_anthropic", fallback)
    advice = await client.post(_URL, json={"question": "Should I buy Apple?"})
    assert advice.status_code == 422 and "buy" in advice.json()["detail"]
    model[1].assert_not_awaited()
    model[2].refusal = "declined"
    assert (await client.post(_URL, json={"question": _QUESTION})).status_code == 422
    model[1].assert_awaited_once()
    fallback.assert_not_awaited()


async def test_unverified_issuer_does_not_blame_the_question(client, model, draft):
    draft["companies"][0]["ticker"] = "UNKNOWN"
    model[2].content = json.dumps({"idea": draft})
    response = await client.post(_URL, json={"question": _QUESTION})
    assert response.status_code == 422
    assert "verify" in response.json()["detail"]
    assert model[1].await_count == 2


async def test_even_valid_sec_links_cannot_be_invented_by_the_model(client, model, draft, isolated):
    draft["companies"][0]["filing_url"] = "https://www.sec.gov/Archives/edgar/data/1/000000000000000001/doc.htm"
    model[2].content = json.dumps({"idea": draft})
    assert (await client.post(_URL, json={"question": _QUESTION})).status_code == 503
    isolated.assert_not_awaited()


async def test_fallback_is_bounded_and_provider_errors_do_not_expose_input(client, model, draft, caplog, monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "fallback-key")
    fallback = MagicMock()
    monkeypatch.setattr("anthropic.AsyncAnthropic", fallback)
    create = fallback.return_value.__aenter__.return_value.messages.create
    block = SimpleNamespace(type="tool_use", name="research_idea", input={"idea": draft})
    create.return_value = SimpleNamespace(stop_reason="tool_use", content=[block])
    model[1].side_effect = RuntimeError(_QUESTION)
    result = await client.post(_URL, json={"question": _QUESTION})
    assert result.status_code == 200 and result.json()["mode"] == "generated"
    create.assert_awaited_once()
    assert fallback.call_args.kwargs["max_retries"] == 0
    assert create.await_args.kwargs["max_tokens"] <= 2000
    assert _QUESTION not in caplog.text


async def test_invalid_fallback_does_not_trigger_a_third_call(client, model, monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "fallback-key")
    model[1].side_effect = RuntimeError("provider unavailable")
    fallback = AsyncMock(side_effect=lambda *_: idea_research._Reply.model_validate({}))
    monkeypatch.setattr(idea_research, "_anthropic", fallback)
    response = await client.post(_URL, json={"question": _QUESTION})
    assert response.status_code == 503
    model[1].assert_awaited_once()
    fallback.assert_awaited_once()


async def test_out_of_scope_response_is_not_retried_or_matched_to_a_guide(client, model, isolated, monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "fallback-key")
    fallback = AsyncMock()
    monkeypatch.setattr(idea_research, "_anthropic", fallback)
    model[2].content = '{"idea":null}'
    response = await client.post(_URL, json={"question": "Can you write a poem about credit cards?"})
    assert response.status_code == 422
    isolated.assert_not_awaited()
    fallback.assert_not_awaited()


@pytest.mark.parametrize("change", [
    {"ticker": "UNKNOWN"}, {"name": "Another company"},
    {"role": "Buy this stock now"}, {"check": "Sales will double."}, {"connection": "Revenue grew 15%."},
])
async def test_unverified_or_unsafe_companies_never_reach_the_public_view(client, model, draft, change):
    draft["companies"][0].update(change)
    model[2].content = json.dumps({"idea": draft})
    assert (await client.post(_URL, json={"question": _QUESTION})).status_code == 422


async def test_two_share_classes_do_not_count_as_two_companies(client, model, draft):
    draft["companies"][0].update(ticker="ALT", name="Walt Disney Co")
    model[2].content = json.dumps({"idea": draft})
    assert (await client.post(_URL, json={"question": _QUESTION})).status_code == 422


@pytest.mark.parametrize("failure", ["provider", "timeout", "schema", "sec"])
async def test_unavailable_data_is_reported_without_logging_raw_questions(
    client, isolated, model, monkeypatch, caplog, failure,
):
    if failure == "sec":
        isolated.side_effect = RuntimeError(_QUESTION)
    elif failure == "schema":
        model[2].content = json.dumps({"bad_output": _QUESTION})
    elif failure == "timeout":
        monkeypatch.setattr(idea_research, "_TOTAL_TIMEOUT", 0.01)

        async def hanging_request(**kwargs):
            await asyncio.Event().wait()

        model[1].side_effect = hanging_request
    else:
        model[1].side_effect = RuntimeError(_QUESTION)
    response = await client.post(_URL, json={"question": _QUESTION})
    assert response.status_code == 503
    assert _QUESTION not in response.text and _QUESTION not in caplog.text
