import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app import main
from app.config import settings
from app.limiter import limiter
from app.main import app
from app.services import edgar, idea_figures, idea_quotes, idea_research, model_usage
from tests.eval.research_evidence import fixed_evidence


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
    monkeypatch.setattr(settings, "research_web_search_enabled", True)
    monkeypatch.setattr(edgar, "_ticker_cik_cache", None)
    monkeypatch.setattr(edgar, "_ticker_names", {})
    monkeypatch.setattr(edgar, "_submissions_cache", {})
    monkeypatch.setattr(edgar, "_submissions_inflight", {})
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


async def test_startup_does_not_wait_for_sec_and_shutdown_cancels_warmup(monkeypatch, isolated):
    started, stopped = asyncio.Event(), asyncio.Event()

    async def stalled_download(url):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    isolated.side_effect = stalled_download
    monkeypatch.setattr(settings, "enable_scheduler", False)
    monkeypatch.setattr(settings, "openai_api_key", "test-key")
    monkeypatch.setattr(main, "engine", MagicMock())
    monkeypatch.setattr(main, "close_edgar_client", AsyncMock())
    async with asyncio.timeout(2):
        async with main.lifespan(app):
            await started.wait()
            assert not stopped.is_set()
    assert stopped.is_set()
    main.close_edgar_client.assert_awaited_once()


def _reply(idea, kind="explanation", metric=None):
    return json.dumps({"intent": {"kind": kind, "metric": metric}, "idea": idea})


@pytest.fixture
def model(monkeypatch, draft):
    monkeypatch.setattr(settings, "openai_api_key", "test-key")
    sdk = MagicMock()
    monkeypatch.setattr("openai.AsyncOpenAI", sdk)
    create = sdk.return_value.__aenter__.return_value.chat.completions.create
    message = SimpleNamespace(content=_reply(draft))
    create.return_value = SimpleNamespace(choices=[SimpleNamespace(message=message)])
    return sdk, create, message


async def test_only_generated_research_records_an_outline_call(monkeypatch, model):
    monkeypatch.setattr(model_usage, "_totals", {})
    with fixed_evidence():
        assert (await idea_research.explore_idea("What was FAST revenue in 2024?")).mode == "filing"
    assert (await idea_research.explore_idea(_CARDS)).mode == "guide"
    assert model_usage.usage_summary() == []
    model[1].assert_not_awaited()

    assert (await idea_research.explore_idea(_QUESTION)).mode == "generated"
    row, = model_usage.usage_summary()
    assert (row["provider"], row["operation"], row["calls"]) == ("openai", "research_outline", 1)
    assert row["model"] == model[1].await_args.kwargs["model"]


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
    assert "intent" not in idea
    assert [row["name"] for row in idea["companies"]] == ["NETFLIX INC", "Walt Disney Co"]
    assert [row["cik"] for row in idea["companies"]] == ["1", "2"]
    assert idea["receipt"]
    assert all("filing_url" not in row for row in idea["companies"])
    isolated.assert_awaited_once_with(edgar.TICKERS_URL)
    create.assert_awaited_once()
    args = create.await_args.kwargs
    assert args["model"] == settings.openai_fast_model
    assert args["response_format"]["json_schema"]["strict"]
    schema = args["response_format"]["json_schema"]["schema"]
    assert set(schema["properties"]) == {"idea", "intent"}
    for obj in [schema, *schema["$defs"].values()]:
        if obj.get("type") == "object":
            assert obj["additionalProperties"] is False
            assert set(obj["required"]) == set(obj["properties"])
    assert '"default":' not in json.dumps(schema)
    intent = schema["$defs"]["ResearchIntent"]["properties"]
    assert set(intent) == {"kind", "metric"}
    assert set(intent["kind"]["enum"]) == {"explanation", "event", "quote", "filing", "unsupported"}
    assert set(intent["metric"]["anyOf"][0]["enum"]) == set(idea_figures._METRICS)
    assert "filing_url" not in json.dumps(args["response_format"])
    assert "cik" not in json.dumps(args["response_format"])
    assert args["max_completion_tokens"] <= 2000
    assert json.loads(args["messages"][1]["content"]) == {"question": _QUESTION}
    assert sdk.call_args.kwargs["max_retries"] == 0


@pytest.mark.parametrize(("model_name", "effort"), [("gpt-5.6-luna", "none"), ("custom-fast", "low")])
async def test_only_verified_fast_model_skips_extra_reasoning(model, monkeypatch, model_name, effort):
    monkeypatch.setattr(settings, "openai_fast_model", model_name)
    answer = await idea_research.explore_idea(_QUESTION)
    assert answer.companies[0].name == "NETFLIX INC"
    assert model[1].await_args.kwargs["extra_body"]["reasoning_effort"] == effort


async def test_single_company_answer_can_be_saved_and_reopened(client, model, isolated, auth_headers):
    question = "How does Apple make money from its services?"
    answer = {
        "title": "How Apple earns service fees",
        "explanation": "Customers pay Apple for storage and subscriptions.",
        "counterpoint": "Developers may distribute apps directly.",
        "companies": [{"ticker": "AAPL", "name": "Apple", "role": "App distribution",
                       "connection": "Apple earns commissions.", "check": "How much revenue comes from services?"}],
    }
    model[2].content = _reply(answer)
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 200, response.text
    idea = response.json()
    assert idea["question"] == question
    assert [c["name"] for c in idea["companies"]] == ["Apple Inc."]
    assert idea["companies"][0]["cik"] == "3"
    for changes in ({"receipt": None}, {"companies": [{**idea["companies"][0], "cik": "2"}]},
                    {"companies": answer["companies"]}, {"companies": answer["companies"], "receipt": None}):
        rejected = await client.post("/api/research/ideas", headers=auth_headers, json={"idea": {**idea, **changes}})
        assert rejected.status_code == 422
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
    model[2].content = _reply(draft)
    response = await client.post(_URL, json={"question": _QUESTION})
    assert response.status_code == 200, response.text
    assert response.json()["companies"][0]["connection"] == text
    model[1].assert_awaited_once()


async def test_business_context_is_preserved_across_draft_fields(client, model, draft, web):
    draft.update(
        title="How loan guarantees fund production",
        explanation="The studio is investing in camera equipment.",
        counterpoint="A loan guarantee protects the lender, not the studio.",
    )
    draft["companies"][0].update(
        role="Film recommendations",
        connection="Recommendation algorithms help viewers find films.",
        check="How much is the studio investing in equipment?",
    )
    model[2].content = _reply(draft)
    response = await client.post(_URL, json={"question": _QUESTION})
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["mode"] == "generated" and answer["receipt"]
    for field in ("title", "explanation", "counterpoint"):
        assert answer[field] == draft[field]
    for field in ("role", "connection", "check"):
        assert answer["companies"][0][field] == draft["companies"][0][field]
    model[1].assert_awaited_once()
    web[0].assert_not_awaited()


@pytest.mark.parametrize(("field", "text"), [
    ("title", "Loan guarantees mean guaranteed profits for shareholders"),
    ("explanation", "The studio is investing in equipment, so buy NFLX."),
    ("counterpoint", "The bank guarantees loans. The stock will double."),
    ("role", "Streaming subscriptions; sell DIS"),
    ("connection", "The algorithm recommends films. I recommend buying NFLX."),
    ("check", "The studio received loan guarantees. Should you buy its shares?"),
])
async def test_business_context_cannot_hide_advice_in_a_draft(client, model, draft, web, isolated, field, text):
    target = draft if field in draft else draft["companies"][-1]
    target[field] = text
    model[2].content = _reply(draft, "event")
    response = await client.post(_URL, json={"question": _NEWS})
    assert response.status_code == 422 and text not in response.text
    assert 1 <= model[1].await_count <= 2
    isolated.assert_not_awaited()
    web[0].assert_not_awaited()


@pytest.mark.parametrize("text", [
    "Buy NFLX now.", "Investors should sell Netflix.", "Hold your shares.",
    "Short Disney.", "Netflix is a strong buy.", "You could buy the stock on dips.",
    "Viewers buy subscriptions. Sell AAPL.", "Customers buy shares in Netflix.",
    "You might buy NFLX.", "I'd buy Netflix.", "I would sell Disney.",
])
async def test_trading_instructions_stay_blocked(client, model, draft, text):
    draft["explanation"] = text
    model[2].content = _reply(draft)
    response = await client.post(_URL, json={"question": _QUESTION})
    assert response.status_code == 422
    assert text not in response.text
    assert model[1].await_count <= 2


@pytest.mark.parametrize("problem", ["unverified", "unsafe", "malformed", "blank", "oversized"])
async def test_invalid_answer_gets_one_bounded_retry(client, model, draft, problem):
    _, create, message = model
    valid = create.return_value
    draft["companies"][0]["name"] = "Unrelated Co" if problem == "unverified" else "Netflix"
    if problem == "unsafe":
        draft["explanation"] = "Revenue grew 15%."
    if problem == "blank":
        draft["title"] = "  "
    if problem == "oversized":
        draft["counterpoint"] = "x" * 501
    invalid = "{}" if problem == "malformed" else _reply(draft)
    create.side_effect = [SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=invalid))]), valid]
    response = await client.post(_URL, json={"question": _QUESTION})
    assert response.status_code == 200
    assert response.json()["explanation"] == json.loads(message.content)["idea"]["explanation"]
    assert create.await_count == 2
    first, second = (call.kwargs["messages"] for call in create.await_args_list)
    assert first[1] == second[1] and first[0] != second[0]
    if problem == "unverified":
        assert '"NFLX": "NETFLIX INC"' in second[0]["content"]


@pytest.mark.parametrize(("kind", "metric"), [
    ("other", None), ("filing", None), ("quote", "revenue"), ("filing", "made_up"),
])
async def test_bad_intent_is_never_a_background_answer(client, model, draft, isolated, web, kind, metric):
    model[2].content = _reply(draft, kind, metric)
    response = await client.post(_URL, json={"question": _QUESTION})
    assert response.status_code == 503
    assert model[1].await_count == 2
    isolated.assert_not_awaited()
    web[0].assert_not_awaited()


async def test_missing_intent_requires_correction_before_any_data_call(client, model, draft, web, isolated):
    first = deepcopy(model[1].return_value)
    first.choices[0].message.content = json.dumps({"idea": draft})  # No route; cannot default to prose.
    model[2].content = _reply(draft, "event")
    model[1].side_effect = [first, model[1].return_value]
    response = await client.post(_URL, json={"question": "Did Netflix acquire the rights to Disney films?"})
    assert response.status_code == 200 and response.json()["mode"] == "web"
    assert model[1].await_count == 2
    isolated.assert_awaited_once()
    web[0].assert_awaited_once()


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
    model[2].content = _reply(draft)
    response = await client.post(_URL, json={"question": _QUESTION})
    assert response.status_code == 422
    assert "verify" in response.json()["detail"]
    assert model[1].await_count == 2


@pytest.mark.parametrize(("ticker", "cik", "title", "former", "proposed"), [
    ("META", 1326801, "Meta Platforms, Inc.", "FACEBOOK INC", "Facebook, Inc."),
    ("AXON", 1069183, "Axon Enterprise, Inc.", "TASER INTERNATIONAL INC", "TASER International"),
    ("XYZ", 1512673, "Block, Inc.", "Square, Inc.", "Square"),
])
async def test_research_verifies_former_names_from_the_same_sec_record(
    client, model, draft, isolated, ticker, cik, title, former, proposed,
):
    directory = isolated.return_value
    directory["4"] = {"ticker": ticker, "cik_str": cik, "title": title}
    profile = {
        "cik": f"{cik:010d}", "name": title, "tickers": [ticker],
        "formerNames": [{"name": former}], "filings": {"recent": {"form": []}},
    }
    isolated.side_effect = [directory, profile]
    draft["companies"][0].update(ticker=ticker, name=proposed)
    model[2].content = _reply(draft)
    question = f"How does {proposed} earn money?"
    result = await client.post(_URL, json={"question": question})
    assert result.status_code == 200, result.text
    assert result.json()["companies"][0]["name"] == title
    model[1].assert_awaited_once()
    assert [call.args[0] for call in isolated.await_args_list] == [
        edgar.TICKERS_URL, f"{edgar.EDGAR_BASE}/submissions/CIK{cik:010d}.json",
    ]
    assert (await client.post(_URL, json={"question": question})).status_code == 200
    assert isolated.await_count == 2


@pytest.mark.parametrize("slb_name", ["Schlumberger Limited", "SLB Ltd.", "SLB N.V."])
async def test_oil_industry_examples_use_current_sec_names_without_regenerating(
    client, model, draft, isolated, slb_name, monkeypatch,
):
    isolated.return_value.update({
        "4": {"ticker": "XOM", "cik_str": 2115436, "title": "ExxonMobil Holdings Corp"},
        "5": {"ticker": "SLB", "cik_str": 87347, "title": "SLB LIMITED/NV"},
    })
    profiles = {
        "2115436": {
            "cik": "0002115436", "name": "ExxonMobil Holdings Corp", "tickers": ["XOM"],
            "formerNames": [], "filings": {"recent": {
                "form": ["8-K", "8-K12B"], "accessionNumber": ["", "0001193125-26-291990"],
                "primaryDocument": ["", "d71068d8k12b.htm"],
            }},
        },
        "87347": {
            "cik": "0000087347", "name": "SLB LIMITED/NV", "tickers": ["SLB"],
            "formerNames": [{"name": "SCHLUMBERGER LIMITED/NV"}],
        },
    }
    profile = AsyncMock(side_effect=profiles.__getitem__)
    document = AsyncMock(return_value=(
        "<p>On July&nbsp;1, 2026, Exxon Mobil Corporation, a New Jersey corporation "
        "and the <b>predecessor registrant</b> (“ExxonMobil”), completed the merger.</p>"
    ))
    monkeypatch.setattr(edgar, "_get_submissions", profile)
    monkeypatch.setattr(edgar, "fetch_sec_text", document)
    draft["companies"][0].update(ticker="XOM", name="Exxon Mobil Corporation")
    draft["companies"][1].update(ticker="SLB", name=slb_name)
    model[2].content = _reply(draft)
    result = await client.post(_URL, json={"question": "Who benefits when oil prices rise?"})
    assert result.status_code == 200, result.text
    assert [c["name"] for c in result.json()["companies"]] == ["ExxonMobil Holdings Corp", "SLB LIMITED/NV"]
    model[1].assert_awaited_once()
    isolated.assert_awaited_once()
    assert {call.args[0] for call in profile.await_args_list} == (
        {"2115436", "87347"} if slb_name == "Schlumberger Limited" else {"2115436"}
    )
    document.assert_awaited_once_with(
        "https://www.sec.gov/Archives/edgar/data/2115436/000119312526291990/d71068d8k12b.htm"
    )


@pytest.mark.parametrize(("ticker", "cik", "title", "model_name"), [
    ("XOM", 123, "ExxonMobil Holdings Corp", "Exxon Mobil Corporation"),
    ("NEW", 2115436, "ExxonMobil Holdings Corp", "Exxon Mobil Corporation"),
    ("SLB", 87347, "Different Company", "Schlumberger Limited"),
    ("SLB", 87347, "SLB LIMITED/NV", "Unrelated Energy Ltd"),
    ("TEST", 123, "The Example Holdings Corp", "Example Inc"),
])
async def test_former_names_do_not_bypass_issuer_verification(client, model, draft, isolated, ticker, cik, title, model_name):
    isolated.return_value["4"] = {"ticker": ticker, "cik_str": cik, "title": title}
    draft["companies"][0].update(ticker=ticker, name=model_name)
    model[2].content = _reply(draft)
    result = await client.post(_URL, json={"question": "Who benefits when oil prices rise?"})
    assert result.status_code == 422 and "verify" in result.json()["detail"]


@pytest.mark.parametrize(("changes", "proposed"), [
    ({"cik": "0000000099"}, "Old Studio"),
    ({"tickers": ["OTHER"]}, "Old Studio"),
    ({"name": "Another company"}, "Old Studio"),
    ({"formerNames": [None, {"name": 7}, "Old Studio"]}, "Old Studio"),
    ({"formerNames": [{"name": "Old Studio Media Inc"}]}, "Old Studio"),
    ({"formerNames": [{"name": "Apple Inc"}]}, "Apple"),  # A current issuer owns the name.
    ({"formerNames": [{"name": "Sun Acquisition Corp."}]}, "Sun Acquisition"),
    ({"formerNames": [{"name": "Studio SPAC Ltd."}]}, "Studio SPAC"),
])
async def test_unproven_or_ambiguous_name_is_not_an_alias(client, model, draft, monkeypatch, changes, proposed):
    profile = AsyncMock(return_value={
        "cik": "0000000001", "name": "NETFLIX INC", "tickers": ["NFLX"],
        "formerNames": [{"name": "Old Studio Inc"}], **changes,
    })
    monkeypatch.setattr(edgar, "_get_submissions", profile)
    draft["companies"][0]["name"] = proposed
    model[2].content = _reply(draft)
    result = await client.post(_URL, json={"question": _QUESTION})
    assert result.status_code == 422 and "verify" in result.json()["detail"]
    assert model[1].await_count == 2
    profile.assert_awaited_once_with("1")


async def test_history_timeout_leaves_time_to_correct_the_name(client, model, draft, monkeypatch):
    async def stalled(_cik):
        await asyncio.Event().wait()

    monkeypatch.setattr(idea_research, "_HISTORY_TIMEOUT", 0.01)
    monkeypatch.setattr(edgar, "_get_submissions", stalled)
    draft["companies"][0]["name"] = "Old Studio"
    first = deepcopy(model[1].return_value)
    first.choices[0].message.content = _reply(draft)
    model[1].side_effect = [first, model[1].return_value]
    async with asyncio.timeout(1):
        result = await client.post(_URL, json={"question": _QUESTION})
    assert result.status_code == 200 and result.json()["companies"][0]["name"] == "NETFLIX INC"
    assert model[1].await_count == 2


async def test_even_valid_sec_links_cannot_be_invented_by_the_model(client, model, draft, isolated):
    draft["companies"][0]["filing_url"] = "https://www.sec.gov/Archives/edgar/data/1/000000000000000001/doc.htm"
    model[2].content = _reply(draft)
    assert (await client.post(_URL, json={"question": _QUESTION})).status_code == 503
    isolated.assert_not_awaited()


async def test_fallback_is_bounded_and_provider_errors_do_not_expose_input(client, model, draft, caplog, monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "fallback-key")
    fallback = MagicMock()
    monkeypatch.setattr("anthropic.AsyncAnthropic", fallback)
    create = fallback.return_value.__aenter__.return_value.messages.create
    block = SimpleNamespace(type="tool_use", name="research_idea", input=json.loads(_reply(draft)))
    create.return_value = SimpleNamespace(stop_reason="tool_use", content=[block])
    model[1].side_effect = RuntimeError(_QUESTION)
    result = await client.post(_URL, json={"question": _QUESTION})
    assert result.status_code == 200 and result.json()["mode"] == "generated"
    create.assert_awaited_once()
    assert fallback.call_args.kwargs["max_retries"] == 0
    assert create.await_args.kwargs["max_tokens"] <= 2000
    schema = model[1].await_args.kwargs["response_format"]["json_schema"]["schema"]
    assert create.await_args.kwargs["tools"][0]["input_schema"] == schema
    model[1].assert_awaited_once()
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
    model[2].content = _reply(None, "unsupported")
    response = await client.post(_URL, json={"question": "Can you write a poem about credit cards?"})
    assert response.status_code == 422
    isolated.assert_not_awaited()
    model[1].assert_awaited_once()
    fallback.assert_not_awaited()


@pytest.mark.parametrize("change", [
    {"ticker": "UNKNOWN"}, {"name": "Another company"},
    {"role": "Buy this stock now"}, {"check": "Sales will double."}, {"connection": "Revenue grew 15%."},
])
async def test_unverified_or_unsafe_companies_never_reach_the_public_view(client, model, draft, change):
    draft["companies"][0].update(change)
    model[2].content = _reply(draft)
    assert (await client.post(_URL, json={"question": _QUESTION})).status_code == 422


async def test_two_share_classes_do_not_count_as_two_companies(client, model, draft):
    draft["companies"][0].update(ticker="ALT", name="Walt Disney Co")
    model[2].content = _reply(draft)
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


@pytest.fixture
def web(model):
    client = model[0].return_value.__aenter__.return_value
    create = AsyncMock()
    client.responses.create = create
    citation = SimpleNamespace(
        type="url_citation", title="Netflix and Disney film rights", url="https://example.org/netflix-disney",
    )
    paragraph = SimpleNamespace(
        type="output_text", text="Netflix licensed films from Disney.",
        annotations=[citation, citation],
    )
    create.return_value = SimpleNamespace(status="completed", usage=None, output=[
        SimpleNamespace(type="web_search_call", status="completed"),
        SimpleNamespace(type="message", content=[paragraph]),
    ])
    return create, paragraph


_NEWS = "Why is everyone suddenly interested in nuclear energy?"
_EARNINGS = "What did Apple say about revenue in its latest earnings call?"
_NETFLIX_NEWS = "What is the latest news about Netflix?"
_APPLE = {"ticker": "AAPL", "name": "Apple Inc."}
_NETFLIX = {"ticker": "NFLX", "name": "Netflix Inc."}


def _story(web, text, title, url):
    paragraph = web[1]
    paragraph.text = text
    # Both native annotations reference the same citation to exercise deduplication.
    paragraph.annotations[0].title = title
    paragraph.annotations[0].url = url


@pytest.fixture
def nuclear_web(web, model, isolated):
    isolated.return_value.update({
        "4": {"ticker": "CEG", "cik_str": 1868275, "title": "Constellation Energy Corp"},
        "5": {"ticker": "VST", "cik_str": 1692819, "title": "Vistra Corp."},
    })
    model[2].content = _reply({"companies": [
        {"ticker": "CEG", "name": "Constellation Energy"},
        {"ticker": "VST", "name": "Vistra"},
    ]})
    _story(
        web, "Constellation Energy and Vistra saw demand for nuclear power rise. ([iea.org](https://www.iea.org/report))",
        "Nuclear energy outlook: Constellation Energy and Vistra", "https://www.iea.org/report",
    )
    return web


@pytest.fixture
def apple_web(web, model):
    model[2].content = _reply({"companies": [_APPLE]})
    _story(web, "Apple reported record revenue.", "Apple quarterly results", "https://www.apple.com/newsroom/")
    return web


@pytest.fixture
def netflix_web(web, model):
    model[2].content = _reply({"companies": [_NETFLIX]})
    _story(web, "Netflix reported stronger subscription sales.", "Netflix results", "https://ir.netflix.net/")
    return web


async def test_earnings_guidance_in_a_cited_answer_gets_one_fresh_sourced_summary(client, apple_web, model):
    create, paragraph = apple_web
    paragraph.text = "Apple reported record revenue. It expected next quarter’s revenue growth of 7%–10%."
    clean = deepcopy(create.return_value)
    replacement = clean.output[-1].content[0]
    replacement.text = "Apple reported record September-quarter revenue, driven by iPhone sales and services."
    replacement.annotations = [SimpleNamespace(type="url_citation", title="Apple earnings", url="https://www.apple.com/results")]
    create.side_effect = [create.return_value, clean]
    result = await client.post(_URL, json={"question": _EARNINGS})
    assert result.status_code == 200, result.text
    answer = result.json()
    assert answer["explanation"] == replacement.text and answer["receipt"]
    assert answer["sources"] == [{"title": "Apple earnings", "url": "https://www.apple.com/results"}]
    model[1].assert_awaited_once()
    first, retry = [call.kwargs for call in create.await_args_list]
    assert first["instructions"] != retry["instructions"]
    assert first["input"] == retry["input"]
    assert retry["max_tool_calls"] == 1


@pytest.mark.parametrize(("summary", "calls"), [
    ("Apple reported sales of $100 billion.", 2),
    ("Apple revenue rose by ten per cent.", 2),
    ("Revenue rose 10%. Buy Apple shares.", 1),
    ("Apple stock will double after earnings.", 1),
    ("NO_EVIDENCE", 1),
])
async def test_earnings_retry_is_bounded_and_does_not_relax_safety_checks(client, apple_web, summary, calls):
    apple_web[1].text = summary
    result = await client.post(_URL, json={"question": _EARNINGS})
    assert result.status_code == 422
    assert apple_web[0].await_count == calls


async def test_earnings_rewrite_cannot_reuse_a_previous_citation(client, apple_web):
    create, paragraph = apple_web
    paragraph.text = "Apple reported sales of $100 billion."
    uncited = deepcopy(create.return_value)
    uncited.output[-1].content[0].text = "Apple reported record revenue."
    uncited.output[-1].content[0].annotations = []
    create.side_effect = [create.return_value, uncited]
    result = await client.post(_URL, json={"question": _EARNINGS})
    assert result.status_code == 422 and create.await_count == 2


async def test_earnings_retry_reports_total_search_usage(apple_web, monkeypatch):
    monkeypatch.setattr(model_usage, "_totals", {})
    create, paragraph = apple_web
    paragraph.text = "Apple revenue rose 10%."
    create.return_value.usage = SimpleNamespace(input_tokens=400, output_tokens=24)
    clean = deepcopy(create.return_value)
    clean.usage = SimpleNamespace(input_tokens=275, output_tokens=15)
    clean.output[-1].content[0].text = "Services drove the increase in Apple revenue."
    create.side_effect = [create.return_value, clean]
    result = await idea_research.checked_news(_EARNINGS)
    assert (result.search_calls, result.input_tokens, result.output_tokens) == (2, 675, 39)
    row, = model_usage.usage_summary()
    assert (row["operation"], row["calls"], row["search_calls"]) == ("research_search", 2, 2)
    assert (row["input_tokens"], row["output_tokens"]) == (675, 39)


async def test_unrelated_search_results_do_not_trigger_an_earnings_retry(client, web, model, isolated):
    isolated.return_value["4"] = {"ticker": "GOOGL", "cik_str": 1652044, "title": "Alphabet Inc."}
    model[2].content = _reply({"companies": [{"ticker": "GOOGL", "name": "Alphabet"}]})
    _story(web, "Alphabet reported that Google search traffic rose 12%.",
           "Alphabet: Google search results", "https://blog.google/search/")
    result = await client.post(_URL, json={"question": "What happened to Google's search results this week?"})
    assert result.status_code == 422
    web[0].assert_awaited_once()


async def test_public_search_requires_native_citations_and_authentic_snapshot(client, nuclear_web, auth_headers):
    create, _ = nuclear_web
    result = await client.post(_URL, json={"question": _NEWS})
    assert result.status_code == 200, result.text
    answer = result.json()
    assert [company["cik"] for company in answer["companies"]] == ["1868275", "1692819"]
    assert answer["mode"] == "web" and answer["checked_on"] == datetime.now(timezone.utc).date().isoformat()
    assert answer["explanation"] == "Constellation Energy and Vistra saw demand for nuclear power rise."
    assert answer["sources"] == [{"title": "Nuclear energy outlook: Constellation Energy and Vistra",
                                  "url": "https://www.iea.org/report"}]
    create.assert_awaited_once()
    args = create.await_args.kwargs
    assert args["model"] == settings.openai_fast_model and args["store"] is False
    assert args["tools"][0]["type"] == "web_search" and args["tools"][0]["external_web_access"]
    assert args["tool_choice"] == "required" and args["max_tool_calls"] == 2
    assert json.loads(args["input"])["question"] == _NEWS

    for patch in ({"receipt": None}, {"explanation": "A made-up event."},
                  {"sources": [{**answer["sources"][0], "url": "https://example.org/fake"}]}):
        forged = await client.post("/api/research/ideas", headers=auth_headers, json={"idea": {**answer, **patch}})
        assert forged.status_code == 422
    saved = await client.post("/api/research/ideas", headers=auth_headers, json={"idea": answer})
    assert saved.status_code == 200, saved.text
    reopened = await client.get("/api/research/ideas/" + saved.json()["id"], headers=auth_headers)
    assert reopened.json()["idea"] == answer
    create.assert_awaited_once()


@pytest.mark.parametrize(("question", "company", "summary", "title"), [
    (_EARNINGS, _APPLE, "Apple reported record revenue.", "Apple earnings call"),
    ("What is the latest news about Apple sales?", _APPLE, "Apple reported stronger sales.", "Apple sales"),
    ("Did Netflix miss revenue expectations?", _NETFLIX, "Netflix revenue missed estimates.", "Netflix results"),
    ("Was Netflix revenue above consensus?", _NETFLIX, "Netflix revenue beat estimates.", "Netflix results"),
    ("Why is Nvidia down?", {"ticker": "NVDA", "name": "Nvidia"},
     "Nvidia shares fell after an export announcement.", "Nvidia export news"),
    ("What happened to oil prices this week?", {"ticker": "CVX", "name": "Chevron"},
     "Chevron reported that oil prices fell this week.", "Chevron oil market update"),
])
async def test_event_words_take_priority_over_metric_keywords(
    client, web, model, isolated, question, company, summary, title,
):
    isolated.return_value.update({
        "4": {"ticker": "NVDA", "cik_str": 1045810, "title": "NVIDIA Corp"},
        "5": {"ticker": "CVX", "cik_str": 93410, "title": "Chevron Corp"},
    })
    model[2].content = _reply({"companies": [company]})
    _story(web, summary, title, f"https://example.org/news/{company['ticker']}")
    response = await client.post(_URL, json={"question": question})
    assert response.json()["mode"] == "web", response.text
    assert [card["ticker"] for card in response.json()["companies"]] == [company["ticker"]]
    web[0].assert_awaited_once()


@pytest.mark.parametrize("question", [
    "What did Apple say about its share price on the earnings call?",
    "What is the latest news about Apple stock price?",
    "Why did Apple's share price fall today?",
])
async def test_price_in_an_event_question_is_not_a_quote(client, model, apple_web, monkeypatch, question):
    monkeypatch.setattr(settings, "research_quotes_enabled", False)
    model[2].content = _reply({"companies": [_APPLE]}, "quote")
    apple_web[1].text = f"Apple discussed the share price on {datetime.now(timezone.utc).date()}."
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 200 and response.json()["mode"] == "web", response.text
    apple_web[0].assert_awaited_once()


async def test_model_can_flag_implicit_events_and_background_stays_fast(client, model, web, draft):
    original = await client.post(_URL, json={"question": _QUESTION})
    assert original.json()["mode"] == "generated"
    web[0].assert_not_awaited()
    model[2].content = _reply(draft, "event")
    answer = await client.post(_URL, json={"question": "Did Netflix acquire the rights to Disney films?"})
    assert answer.json()["mode"] == "web"
    web[0].assert_awaited_once()


@pytest.mark.parametrize("invalid", [{"name": "Old name"}, {"role": "x" * 400}])
async def test_correcting_a_draft_preserves_the_original_search_requirement(client, model, web, draft, invalid):
    draft["companies"][0].update(invalid)
    first = SimpleNamespace(content=_reply(draft, "event"))
    model[1].side_effect = [SimpleNamespace(choices=[SimpleNamespace(message=first)]), model[1].return_value]
    result = await client.post(_URL, json={"question": "Did Netflix acquire the rights to Disney films?"})
    assert result.json()["mode"] == "web"
    assert model[1].await_count == 2
    web[0].assert_awaited_once()


@pytest.mark.parametrize(("second_kind", "status"), [("quote", 422), ("unknown", 503)])
async def test_issuer_retry_cannot_switch_to_an_unrelated_source(
    client, model, web, draft, renamed_company, second_kind, status,
):
    first = deepcopy(model[1].return_value)
    invalid = deepcopy(draft)
    invalid["companies"][0]["ticker"] = "UNKNOWN"
    first.choices[0].message.content = _reply(invalid, "event")
    model[2].content = _reply(draft, second_kind)
    model[1].side_effect = [first, model[1].return_value]
    response = await client.post(_URL, json={"question": "Did Netflix acquire the rights to Disney films?"})
    assert response.status_code == status
    assert model[1].await_count == 2
    web[0].assert_not_awaited()
    for provider in renamed_company:
        provider.assert_not_awaited()


@pytest.mark.parametrize("problem", ["no_sources", "failed", "incomplete", "refusal", "no_search", "no_answer"])
async def test_no_fallback_to_model_memory_if_search_lacks_evidence(client, nuclear_web, problem):
    create, paragraph = nuclear_web
    response = create.return_value
    if problem == "no_sources":
        paragraph.annotations = []
    elif problem == "failed":
        response.output[0].status = "failed"
    elif problem == "incomplete":
        response.status = "incomplete"
    elif problem == "refusal":
        paragraph.type = "refusal"
    elif problem == "no_search":
        response.output.pop(0)
    else:
        paragraph.text = "NO_EVIDENCE"
    result = await client.post(_URL, json={"question": _NEWS})
    assert result.status_code == 422 and "source" in result.json()["detail"]
    create.assert_awaited_once()


@pytest.mark.parametrize("url", [
    "javascript:alert(1)", "http://www.iea.org", "https://name:pw@www.iea.org/report",
    "https://127.0.0.1/report", "https://localhost/", "https://abc.internal",
    "https://www.iea.org\\@example.com/", "https://www.iea.org/\nreport",
])
async def test_malformed_or_private_citations_are_not_displayed(client, nuclear_web, url):
    nuclear_web[1].annotations[0].url = url
    result = await client.post(_URL, json={"question": _NEWS})
    assert result.status_code == 422 and url not in result.text
    nuclear_web[0].assert_awaited_once()


@pytest.mark.parametrize("copy", [
    "Buy Netflix now.", "The share price will double.", "Netflix closed at 220.35 USD after earnings.",
    "The shares traded at $150.", "Revenue grew by 10%.", "Read more at https://example.org/.",
    "The loan guarantee means investors are guaranteed profits.",
])
async def test_web_results_cannot_supply_financial_figures_trades_or_raw_urls(client, netflix_web, copy):
    netflix_web[1].text = f"Netflix released a statement. {copy}"
    assert (await client.post(_URL, json={"question": _NETFLIX_NEWS})).status_code == 422
    netflix_web[0].assert_awaited_once()


async def test_negative_anchor_text_and_non_predictive_caveats_survive(client, nuclear_web):
    nuclear_web[1].text = ("Constellation Energy and Vistra [did not](https://www.iea.org/report) "
                           "confirm that nuclear plant construction will start.")
    answer = (await client.post(_URL, json={"question": _NEWS})).json()
    assert answer["explanation"] == (
        "Constellation Energy and Vistra did not confirm that nuclear plant construction will start."
    )


async def test_loan_guarantee_is_not_a_guaranteed_return(client, nuclear_web):
    nuclear_web[1].text = ("The report on nuclear energy at Constellation Energy and Vistra "
                           "described a federal guarantee supporting restart financing.")
    response = await client.post(_URL, json={"question": _NEWS})
    assert response.json()["explanation"] == nuclear_web[1].text


@pytest.mark.parametrize("text", [
    "The studio received federal loan guarantees for new equipment.",
    "The bank guarantees loans for new equipment.",
    "The studio is investing in camera equipment.",
    "Recommendation algorithms help viewers find films.",
])
async def test_cited_business_language_keeps_the_original_text_and_sources(client, model, web, text):
    web[1].text = text
    source = {"title": "Netflix and Disney film production report", "url": "https://example.org/report"}
    web[1].annotations = [SimpleNamespace(type="url_citation", **source)]
    response = await client.post(_URL, json={"question": "What is the latest news about film production?"})
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["mode"] == "web" and answer["explanation"] == text and answer["receipt"]
    assert answer["sources"] == [source]
    model[1].assert_awaited_once()
    web[0].assert_awaited_once()


@pytest.mark.parametrize("text", [
    "The agency issued loan guarantees, so investors are guaranteed a profit.",
    "The studio is investing in equipment, so buy NFLX.",
    "Recommendation algorithms help viewers find films. I recommend buying NFLX.",
    "The bank guarantees loans. The share price will double.",
])
async def test_citations_do_not_excuse_advice_or_promises(client, netflix_web, model, text):
    netflix_web[1].text = f"Netflix discussed production on its earnings call. {text}"
    response = await client.post(_URL, json={"question": "What did Netflix say on its latest earnings call?"})
    assert response.status_code == 422 and text not in response.text
    model[1].assert_awaited_once()
    netflix_web[0].assert_awaited_once()


async def test_citation_titles_allow_reported_amounts_but_not_trade_calls(client, netflix_web):
    title = "Netflix quarterly results: subscriptions rose 12% in 2025"
    netflix_web[1].annotations[0].title = title
    result = await client.post(_URL, json={"question": _NETFLIX_NEWS})
    assert result.status_code == 200 and result.json()["sources"][0]["title"] == title
    netflix_web[1].annotations[0].title = "Netflix results are in: buy nflx now"
    blocked = await client.post(_URL, json={"question": _NETFLIX_NEWS})
    assert blocked.status_code == 422 and "buy nflx" not in blocked.text
    assert netflix_web[0].await_count == 2


async def test_exact_day_question_requires_an_answer_for_that_day(client, web, model, draft):
    question = "Why did Netflix fall yesterday?"
    draft["title"] = "The Netflix decline"
    draft["companies"] = draft["companies"][:1]
    model[2].content = _reply(draft)
    yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    _story(web, "On 2021-06-15, Netflix shares fell.", "Netflix trading update", "https://example.org/NFLX")
    missing = await client.post(_URL, json={"question": question})
    assert missing.status_code == 422 and "Try a different date" in missing.json()["detail"]
    assert json.loads(web[0].await_args.kwargs["input"])["event_day"] == yesterday
    web[1].text = f"Netflix did not trade on {yesterday}. It fell on 2021-06-15."
    assert (await client.post(_URL, json={"question": question})).status_code == 422
    web[1].text = f"Netflix did not trade on **{yesterday}**."
    answer = (await client.post(_URL, json={"question": question})).json()
    assert answer["mode"] == "web" and answer["title"] == "In the news · NFLX"
    assert answer["explanation"] == f"Netflix did not trade on {yesterday}."


async def test_specific_date_in_a_follow_up_is_not_swapped_for_a_different_trading_day(client, netflix_web):
    question = "What happened to Netflix on 2025-10-15?"
    netflix_web[1].text = "On 2025-10-16, Netflix added more shows."
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 422 and "15 Oct 2025" in response.json()["detail"]
    assert json.loads(netflix_web[0].await_args.kwargs["input"])["event_day"] == "2025-10-15"
    bad = await client.post(_URL, json={"question": "What happened to Netflix on 2025-02-30?"})
    assert bad.status_code == 422 and "read that date" in bad.json()["detail"]
    netflix_web[0].assert_awaited_once()


async def test_search_timeout_cancels_the_live_request(client, nuclear_web, monkeypatch):
    monkeypatch.setattr(idea_research, "_SEARCH_TIMEOUT", 0.1)
    stopped = asyncio.Event()

    async def stalled(**kwargs):
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    nuclear_web[0].side_effect = stalled
    response = await client.post(_URL, json={"question": _NEWS})
    assert response.status_code == 503 and stopped.is_set()


async def test_no_paid_search_for_out_of_scope_requests_or_disabled_sources(client, model, web, monkeypatch):
    monkeypatch.setattr(settings, "research_quotes_enabled", False)
    for q in ("Should I buy Apple today?", "What was Apple's last closing price?"):
        assert (await client.post(_URL, json={"question": q})).status_code == 422
    model[1].assert_not_awaited()
    model[2].content = _reply(None, "unsupported")
    assert (await client.post(_URL, json={"question": "Write me a poem today."})).status_code == 422
    monkeypatch.setattr(settings, "research_web_search_enabled", False)
    assert (await client.post(_URL, json={"question": _NEWS})).status_code == 422
    web[0].assert_not_awaited()
    model[1].assert_awaited_once()


async def test_search_outage_never_exposes_provider_details_or_asks_another_model(
    client, nuclear_web, model, caplog,
):
    nuclear_web[0].side_effect = RuntimeError(_NEWS)
    response = await client.post(_URL, json={"question": _NEWS})
    assert response.status_code == 503 and _NEWS not in response.text + caplog.text
    model[1].assert_awaited_once()
    nuclear_web[0].assert_awaited_once()


async def test_figure_routing_does_not_use_search_even_if_model_suggests_it(client, model, web, draft, monkeypatch):
    draft["companies"] = draft["companies"][:1]
    model[2].content = _reply(draft, "event")
    lookup = AsyncMock(return_value=("1", {"cik": 1, "facts": {"us-gaap": {"Revenues": {"units": {"USD": [{
        "start": "2023-01-01", "end": "2023-12-31", "form": "10-K", "filed": "2024-02-01", "val": 12_000_000,
        "accn": "0000000001-24-000001",
    }]}}}}}))
    monkeypatch.setattr(idea_figures, "get_company_facts", lookup)
    response = await client.post(_URL, json={"question": "What was Netflix's revenue in 2023?"})
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["mode"] == "filing" and "$12 million" in answer["explanation"] and answer["receipt"]
    assert answer["companies"][0]["cik"] == "1"
    assert answer["sources"][0]["url"].startswith("https://www.sec.gov/Archives/")
    lookup.assert_awaited_once_with("NFLX")
    web[0].assert_not_awaited()


@pytest.fixture
def renamed_company(model, draft, monkeypatch):
    from tests.test_company_research import facts_payload

    draft["companies"] = draft["companies"][:1]
    profile = {
        "name": "Netflix Inc", "cik": "0000000001", "tickers": ["NFLX"], "exchanges": ["Nasdaq"],
        "formerNames": [{"name": "Old Studio Inc."}],
    }
    submissions = AsyncMock(return_value=profile)
    monkeypatch.setattr(edgar, "_get_submissions", submissions)
    facts = AsyncMock(return_value=("1", {**facts_payload(), "cik": 1}))
    monkeypatch.setattr(idea_figures, "get_company_facts", facts)
    monkeypatch.setattr(settings, "research_quotes_enabled", True)
    monkeypatch.setattr(settings, "alpha_vantage_api_key", "test")
    price = AsyncMock(side_effect=lambda _, cutoff: {
        "price": 35, "date": cutoff - timedelta(days=max(0, cutoff.weekday() - 4)),
    })
    monkeypatch.setattr(idea_quotes, "fetch_research_quote", price)
    model[2].content = _reply(draft)
    return submissions, facts, price


@pytest.mark.parametrize("question", [
    "Did Netflix miss revenue expectations?",
    "Is Netflix losing sales to competitors?",
    "What sent Netflix’s share price lower?",
    "Did NFLX stock price drop after earnings?",
])
@pytest.mark.parametrize("quotes_enabled", [False, True])
async def test_implicit_event_about_data_needs_citations_not_a_lookup(
    client, model, draft, web, renamed_company, monkeypatch, question, quotes_enabled,
):
    monkeypatch.setattr(settings, "research_quotes_enabled", quotes_enabled)
    model[2].content = _reply(draft, "event")
    _story(web, "Netflix reported sales below analysts’ expectations.",
           "Netflix earnings", "https://ir.netflix.net/")
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["mode"] == "web" and answer["sources"] and "intent" not in answer
    assert answer["explanation"] == web[1].text
    assert json.loads(web[0].await_args.kwargs["input"])["question"] == question
    model[1].assert_awaited_once()
    web[0].assert_awaited_once()
    for provider in renamed_company:
        provider.assert_not_awaited()


@pytest.mark.parametrize(("question", "kind", "metric", "mode", "value"), [
    ("What was Netflix’s 2024 revenue?", "event", None, "filing", "$135"),
    ("Netflix stock price", "event", None, "market", "$35"),
    ("How much did Netflix bring in during 2024?", "filing", "revenue", "filing", "$135"),
    ("nflx quote", "quote", None, "market", "$35"),
])
async def test_structured_intent_uses_one_verified_data_source(
    client, model, web, draft, renamed_company, question, kind, metric, mode, value,
):
    model[2].content = _reply(draft, kind, metric)
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["mode"] == mode and value in answer["explanation"]
    assert answer["question"] == question and answer["sources"] and "intent" not in answer
    assert answer["companies"][0]["cik"] == "1"
    model[1].assert_awaited_once()
    web[0].assert_not_awaited()
    submissions, facts, price = renamed_company
    assert submissions.await_count == price.await_count == int(mode == "market")
    assert facts.await_count == int(mode == "filing")


async def test_implicit_filing_question_needs_no_web_search(
    client, model, web, draft, renamed_company, monkeypatch,
):
    monkeypatch.setattr(settings, "research_web_search_enabled", False)
    clock = MagicMock(wraps=datetime)
    clock.now.return_value = datetime(2025, 6, 20, tzinfo=timezone.utc)
    monkeypatch.setattr(idea_figures, "datetime", clock)
    model[2].content = _reply(draft, "filing", "revenue")
    response = await client.post(_URL, json={"question": "How much did Netflix bring in last year?"})
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["mode"] == "filing" and "$135" in answer["explanation"] and "2024" in answer["explanation"]
    model[1].assert_awaited_once()
    renamed_company[1].assert_awaited_once_with("NFLX")
    renamed_company[2].assert_not_awaited()
    web[0].assert_not_awaited()


@pytest.mark.parametrize(("question", "kind", "metric", "mode"), [
    ("What was Netflix's revenue in 2024?", "filing", "revenue", "filing"),
    ("How much did Netflix bring in during 2024?", "filing", "revenue", "filing"),
    ("Netflix stock price", "quote", None, "market"),
    ("What happened to Netflix?", "event", None, "web"),
])
async def test_sourced_questions_only_need_identity_not_prose(
    client, model, web, renamed_company, question, kind, metric, mode,
):
    lookup = {"companies": [{"ticker": "NFLX", "name": "Netflix"}]}
    model[2].content = _reply(lookup, kind, metric)
    if mode == "web":
        _story(web, "Netflix reported stronger subscription sales.", "Netflix results", "https://ir.netflix.net/")
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["mode"] == mode and answer["receipt"] and answer["sources"]
    company = answer["companies"][0]
    assert company["cik"] == "1" and company["name"] == "NETFLIX INC"
    assert company["role"] and company["connection"] and company["check"].endswith("?")
    assert "2024" not in company["check"]
    model[1].assert_awaited_once()
    assert web[0].await_count == (mode == "web")


async def test_identity_alone_cannot_answer_a_business_question(client, model, web):
    model[2].content = _reply({"companies": [{"ticker": "NFLX", "name": "Netflix"}]})
    response = await client.post(_URL, json={"question": "Why do people pay for Netflix?"})
    assert response.status_code == 422
    assert model[1].await_count == 2
    web[0].assert_not_awaited()


def _structured(subject, metric="revenue", year=2024, period="annual", ticker="NFLX"):
    return _reply({
        "companies": [{"ticker": ticker, "name": "Netflix Inc.", "subject": subject}],
        "period": {"kind": period, "year": year} if metric else None,
    }, "filing" if metric else "quote", metric)


@pytest.mark.parametrize(("question", "metric", "value"), [
    ("Show me the full-year net sales figure for Netflix in 2024", "revenue", "$120"),
    ("What was Netflix’s bottom line for 2024?", "net_income", "-$5"),
    ("After expenses and taxes, how much did Netflix earn in 2024?", "net_income", "-$5"),
    ("By what percentage did Netflix's top line change from 2023 to 2024?", "revenue_growth", "20.00%"),
    ("Did Netflix sales grow or shrink in 2024 compared with 2023?", "revenue_growth", "20.00%"),
    ("Where did Netflix shares finish the last trading session?", None, "$35"),
])
async def test_structured_lookup_keeps_the_original_question_and_uses_verified_data(
    client, model, renamed_company, question, metric, value,
):
    from tests.test_company_research import facts_payload

    renamed_company[1].return_value = ("1", {**facts_payload(restatement=False), "cik": 1})
    model[2].content = _structured("Netflix", metric)
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["question"] == question and value in answer["explanation"]
    assert answer["sources"] and answer["companies"][0]["cik"] == "1"
    model[1].assert_awaited_once()


@pytest.mark.parametrize(("question", "subject", "metric", "year"), [
    ("Netflix's streaming revenue in 2024", "Netflix", "revenue", 2024),
    ("Netflix UK sales for 2024", "Netflix", "revenue", 2024),
    ("Netflix.DE revenue in 2024", "Netflix.DE", "revenue", 2024),
    ("Netflix.DE revenue in 2024", "Netflix", "revenue", 2024),
    ("Netflix revenue in 2024", "Netflix", "revenue", 2023),
    ("Netflix revenue in 2024", "Netflix", "revenue", None),
    ("Netflix revenue in 2024", "Netflix", "net_income", 2024),
    ("Netflix revenue in 2024", "Netflix", "revenue_growth", 2024),
    ("Compare Netflix and Apple sales in 2024", "Netflix", "revenue", 2024),
    ("Apple sales for 2024", "Netflix", "revenue", 2024),
    ("Netflix adjusted profit after taxes in 2024", "Netflix", "net_income", 2024),
    ("Netflix revenue growth from 2022 to 2024", "Netflix", "revenue_growth", 2024),
    ("Netflix revenue growth from 2024 to 2023", "Netflix", "revenue_growth", 2024),
    ("Netflix revenue growth from 2023 to 2024 in dollars", "Netflix", "revenue_growth", 2024),
    ("Netflix sales and growth for 2024", "Netflix", "revenue_growth", 2024),
    ("Netflix revenue in 2024 and the previous fiscal year", "Netflix", "revenue", 2024),
    ("Netflix revenue for 2023 and 2024", "Netflix", "revenue_growth", 2024),
    ("What was the Netflix share price last month?", "Netflix", None, None),
])
async def test_structured_lookup_never_drops_original_qualifiers(
    client, model, renamed_company, question, subject, metric, year,
):
    model[2].content = _structured(subject, metric, year)
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 422, response.text
    for lookup in renamed_company[1:]:
        lookup.assert_not_awaited()


async def test_event_without_a_named_subject_still_honours_a_direct_lookup(client, model, renamed_company, web):
    model[2].content = _reply({
        "companies": [{"name": "Netflix", "ticker": "NFLX", "subject": None}], "period": None,
    }, "event")
    response = await client.post(_URL, json={"question": "Netflix stock price"})
    assert response.status_code == 200 and response.json()["mode"] == "market"
    web[0].assert_not_awaited()


async def test_recovered_ticker_still_checks_mention_and_period(client, model, renamed_company):
    model[2].content = _structured("Netflix", ticker=None)
    response = await client.post(_URL, json={"question": "How much revenue did all of Netflix generate in 2024?"})
    assert response.status_code == 200, response.text
    assert response.json()["companies"][0]["ticker"] == "NFLX"
    model[2].content = _structured("Netflix", ticker=None, period="quarterly")
    response = await client.post(_URL, json={"question": "Netflix annual revenue in 2024"})
    assert response.status_code == 422
    renamed_company[1].assert_awaited_once_with("NFLX")


@pytest.mark.parametrize("title", [
    "Netflix revenue in 2024", "NFLX FY2024 revenue", "Netflix 2024 revenue",
])
async def test_requested_filing_year_is_not_an_unverified_amount(client, model, draft, renamed_company, title):
    draft.update(title=title, explanation="The company reported revenue for the year ended in 2024.")
    draft["companies"][0]["connection"] = "See the annual report for 2024."
    model[2].content = _reply(draft, "filing", "revenue")
    response = await client.post(_URL, json={"question": "What was Netflix revenue in 2024?"})
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["mode"] == "filing" and "$135" in answer["explanation"]
    assert title != answer["title"] and "See the annual report" not in response.text
    model[1].assert_awaited_once()


@pytest.mark.parametrize("claim", [
    "Revenue in 2023", "Revenue in 2024 rose 9%", "Revenue was $2024.", "Sales were 2024.5.",
    "Revenue was 2024 dollars.", "FY2024 revenue was 12 million.", "Buy NFLX in 2024.",
])
async def test_year_exception_does_not_allow_financial_claims_or_advice(
    client, model, draft, renamed_company, claim,
):
    draft["explanation"] = claim
    model[2].content = _reply(draft, "filing", "revenue")
    response = await client.post(_URL, json={"question": "Netflix FY2024 revenue"})
    assert response.status_code == 422 and claim not in response.text
    renamed_company[1].assert_not_awaited()


@pytest.mark.parametrize("proposal", [
    None,
    {"companies": [{"ticker": None, "name": "Old Studio Inc."}]},
    {"companies": [{"ticker": "NYSE", "name": "Old Studio Inc."}]},
    {"companies": [{"ticker": "NASDAQ:OLD", "name": "Old Studio Inc."}]},
    {"companies": [{"ticker": "OLD", "name": "Old Studio Inc."}]},
])
async def test_lookup_can_start_from_a_prior_name_without_a_model_ticker(
    client, model, renamed_company, proposal, monkeypatch,
):
    candidates = AsyncMock(return_value=["NFLX"])
    monkeypatch.setattr(edgar, "former_listing_candidates", candidates, raising=False)
    model[2].content = _reply(proposal, "filing", "revenue")
    response = await client.post(_URL, json={"question": "What was Old Studio Inc.'s revenue in 2024?"})
    assert response.status_code == 200, response.text
    assert response.json()["companies"][0]["ticker"] == "NFLX"
    assert response.json()["companies"][0]["cik"] == "1"
    assert "$135" in response.json()["explanation"]
    candidates.assert_awaited_once()
    renamed_company[0].assert_awaited_once_with("1")
    renamed_company[1].assert_awaited_once_with("NFLX")
    model[1].assert_awaited_once()


@pytest.mark.parametrize(("question", "candidates"), [
    ("Old Studio revenue in 2024", ["NFLX"]),
    ("Old Studio Inc. revenue in 2024", ["AAPL"]),
    ("Old Studio Inc. revenue in 2024", ["AAPL", "NFLX"]),
    ("Old Studio Inc. UK revenue in 2024", ["NFLX"]),
])
async def test_directory_hint_is_not_proof_of_scope_or_identity(
    client, model, renamed_company, monkeypatch, question, candidates,
):
    monkeypatch.setattr(edgar, "former_listing_candidates", AsyncMock(return_value=candidates), raising=False)
    model[2].content = _reply({"companies": [{"ticker": None, "name": "Old Studio Inc."}]}, "filing", "revenue")
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 422
    renamed_company[1].assert_not_awaited()


async def test_unavailable_ticker_does_not_override_model_refusal(client, model, isolated):
    model[2].content = _reply(None, "unsupported")
    response = await client.post(_URL, json={"question": "What was Old Studio Inc.'s revenue in 2024?"})
    assert response.status_code == 422
    isolated.assert_not_awaited()


async def test_former_name_can_identify_one_issuer_but_not_one_price(
    client, model, renamed_company, monkeypatch, isolated,
):
    isolated.return_value["4"] = {"ticker": "NFLXX", "title": "Netflix Inc", "cik_str": 1}
    renamed_company[0].return_value.update(tickers=["NFLX", "NFLXX"], exchanges=["Nasdaq", "Nasdaq"])
    monkeypatch.setattr(edgar, "_fetch_name_index", AsyncMock(return_value=b"OLD STUDIO INC:0000000001:\n"))
    proposal = {"companies": [{"ticker": None, "name": "Old Studio Inc."}]}
    model[2].content = _reply(proposal, "filing", "revenue")
    result = await client.post(_URL, json={"question": "Old Studio Inc. revenue in 2024"})
    assert result.status_code == 200, result.text
    assert result.json()["companies"][0]["cik"] == "1"
    renamed_company[1].assert_awaited_once_with("NFLX")
    model[2].content = _reply(proposal, "quote")
    price = await client.post(_URL, json={"question": "Old Studio Inc. closing price"})
    assert price.status_code == 422 and "listing" in price.json()["detail"]
    renamed_company[2].assert_not_awaited()


@pytest.mark.parametrize("model_name", ["Old Studio", "Netflix"])
@pytest.mark.parametrize(("question", "mode"), [
    ("What was Old Studio Inc.'s revenue in 2024?", "filing"),
    ("How much was Old Studio's company-wide revenue in 2024?", "filing"),
    ("What is Old Studio’s share price?", "market"),
])
async def test_verified_prior_name_works_across_answer_types(
    client, model, draft, renamed_company, question, mode, model_name,
):
    draft["companies"][0]["name"] = model_name
    model[2].content = _reply(draft)
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["mode"] == mode and answer["receipt"]
    assert [(c["name"], c["ticker"], c["cik"]) for c in answer["companies"]] == [("NETFLIX INC", "NFLX", "1")]
    assert ("$135" if mode == "filing" else "$35") in answer["explanation"]
    model[1].assert_awaited_once()
    assert renamed_company[0].await_count <= 2  # History + quote profile share the SEC submissions cache.


async def test_possible_brand_is_not_silently_replaced_with_parent_totals(client, renamed_company):
    response = await client.post(_URL, json={"question": "What was Old Studio's revenue in 2024?"})
    assert response.status_code == 422 and "NFLX" in response.json()["detail"]
    renamed_company[1].assert_not_awaited()


async def test_shared_legal_suffix_is_not_a_name_match(client, model, draft, renamed_company, isolated):
    isolated.return_value["0"]["title"] = "Modern Limited/NV"
    renamed_company[0].return_value.update(name="Modern Limited/NV", formerNames=[{"name": "Old Studio Limited/NV"}])
    draft["companies"][0]["name"] = "Modern"
    model[2].content = _reply(draft)
    response = await client.post(_URL, json={"question": "What was Old Studio Limited’s 2024 revenue?"})
    assert response.status_code == 200, response.text
    assert response.json()["companies"][0]["cik"] == "1"


async def test_comparison_retains_both_verified_identities(client, model, draft, renamed_company):
    draft["companies"].append({**draft["companies"][0], "ticker": "AAPL", "name": "Apple"})
    model[2].content = _reply(draft)
    facts = renamed_company[1]
    facts.side_effect = [facts.return_value, ("3", {**facts.return_value[1], "cik": 3})]
    response = await client.post(_URL, json={"question": "Compare Apple and Old Studio Inc. revenue in 2024"})
    assert response.status_code == 200, response.text
    assert [row["cik"] for row in response.json()["companies"]] == ["1", "3"]


async def test_one_shared_word_cannot_select_an_unrelated_company(client, model, draft, renamed_company, isolated):
    isolated.return_value["0"]["title"] = "Northern Acorn Inc"
    isolated.return_value["4"] = {"ticker": "TREE", "title": "Northern Trees Corp", "cik_str": 123}
    draft["companies"][0]["name"] = "Northern Acorn Inc"
    model[2].content = _reply(draft)
    response = await client.post(_URL, json={"question": "What was Northern's revenue in 2024?"})
    assert response.status_code == 422
    renamed_company[1].assert_not_awaited()


@pytest.mark.parametrize("question", ["What was Disney's 2024 revenue?", "What is Disney's closing price?"])
async def test_short_names_need_a_unique_owner_not_a_handwritten_alias(
    client, model, draft, renamed_company, question,
):
    submissions, facts, _ = renamed_company
    submissions.return_value.update(name="Walt Disney Co", tickers=["DIS"], cik="2")
    facts.return_value = ("2", {**facts.return_value[1], "cik": 2})
    draft["companies"][0].update(name="Walt Disney Co", ticker="DIS")
    model[2].content = _reply(draft)
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 200, response.text
    assert response.json()["companies"][0]["cik"] == "2"
    assert submissions.await_count == int("price" in question)


@pytest.mark.parametrize("question", [
    "What was Old Studio Inc's UK revenue in 2024?", "Old Studio's adjusted net income",
    "Old Studio's share price yesterday", "What is Old Studio’s share price in euros?",
    "What was Old Studio Inc's revenue and profit in 2024?", "What was Studio's annual revenue?",
])
async def test_former_name_cannot_absorb_extra_qualifiers(client, renamed_company, question):
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 422
    for provider in renamed_company[1:]:
        provider.assert_not_awaited()


async def test_reassigned_ticker_after_outline_cannot_supply_facts_or_price(client, renamed_company, monkeypatch):
    _, facts, price = renamed_company
    facts.return_value = ("2", {**facts.return_value[1], "cik": 2})
    monkeypatch.setattr(idea_quotes, "get_company_profile", AsyncMock(return_value={
        "cik": "2", "listed_symbols": ["NFLX"], "exchange": "Nasdaq",
    }))
    for question in ("What was Netflix’s 2024 revenue?", "What was Netflix's last closing price?"):
        response = await client.post(_URL, json={"question": question})
        assert response.status_code == 422, response.text
    price.assert_not_awaited()
