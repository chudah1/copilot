import json

import pytest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from app.services.ai_monitor import (
    _normalize_analysis_text,
    classify_event,
    _parse_classification_response,
)


def test_parse_classification_response_accepts_valid_payload():
    result = _parse_classification_response('{"severity":"info","analysis":"All clear."}')
    assert result.severity == "info"
    assert result.analysis == "All clear."
    # direction is optional — defaults to empty string when the LLM omits it.
    assert result.direction == ""


def test_parse_classification_response_extracts_valid_direction():
    result = _parse_classification_response(
        '{"severity":"info","direction":"supports","analysis":"Services beat pillar."}'
    )
    assert result.direction == "supports"


def test_parse_classification_response_ignores_bogus_direction():
    # Model garbage — treat as if it wasn't emitted at all. Downstream
    # determine_verdict falls back to severity-only logic.
    result = _parse_classification_response(
        '{"severity":"info","direction":"kinda-supportive","analysis":"Mixed read."}'
    )
    assert result.direction == ""


@pytest.mark.parametrize("direction", [None, "neutral", "unsure"])
def test_legacy_warning_without_a_direction_is_not_actionable(direction):
    result = _parse_classification_response(json.dumps({
        "severity": "warning", "direction": direction, "analysis": "Customers are leaving.",
    }))
    assert (result.severity, result.direction, result.analysis) == ("info", "neutral", "")


@pytest.mark.parametrize(("stage", "observation"), [
    ("precursor", "A rival started offering discounts to the company's customers."),
    ("indirect", "The industry reported a rise in customer churn."),
    ("pending", "A regulator is seeking an order to end the contract."),
    ("incomplete", "The first quarter missed and management expects another miss."),
])
async def test_cited_risk_is_not_a_completed_breach(monkeypatch, stage, observation):
    condition = "The company loses its largest customer."
    reply = dict(basis="breach", stage=stage, scope="direct", direction="threatens", condition=condition,
                 observation=observation, analysis="The largest customer left.")
    monkeypatch.setattr("app.services.ai_monitor.settings.openai_api_key", "test")
    monkeypatch.setattr("app.services.ai_monitor.settings.anthropic_api_key", "")
    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(reply)))]))
    with patch("openai.AsyncOpenAI", return_value=client):
        result = await classify_event("Recurring contracts.", None, condition, None, observation)
    assert result.severity == "warning" and result.direction == "threatens"
    assert "customer left" not in result.analysis and "decision is needed" not in result.analysis
    assert observation in result.analysis
    client.chat.completions.create.assert_awaited_once()


@pytest.mark.parametrize(("scope", "basis", "level"), [
    ("competitive_move", "breach", "warning"),
    ("peer_results", "pressure", "info"),
    ("industry_proxy", "breach", "warning"),
    ("direct", "breach", "thesis_breaking"),
])
def test_completed_external_activity_is_not_a_confirmed_loss(scope, basis, level):
    condition = "Enterprise customers move to a competing platform."
    observation = ("Enterprise customers moved to the rival platform." if scope == "direct"
                   else "Another platform reported expansion in the same market.")
    result = _parse_classification_response(json.dumps({
        "stage": "completed", "scope": scope, "basis": basis, "condition": condition,
        "observation": observation, "direction": "threatens", "analysis": "Customers switched.",
    }), conditions=(condition,), event=observation)
    assert result.severity == level
    if scope != "direct":
        assert "Customers switched" not in result.analysis


@pytest.mark.parametrize(("condition", "observation", "expected"), [
    ("Operating margin stays above 28%.", "Operating margin fell to 26.5%, down from 32%.", "warning"),
    ("Churn stays below 8%.", "Churn rose to 9% this quarter.", "warning"),
    ("Retention stays above 92%.", "Retention fell to 91%, the first time below 92% in four years.", "warning"),
    ("Operating margin stays above 28%.", "Operating margin fell to 17%.", "warning"),
    ("One quarter below 28% breaks the case.", "Operating margin fell to 27%.", "thesis_breaking"),
    ("Two straight quarters below 28%.", "Operating margin was 27% for the second straight quarter.", "thesis_breaking"),
    ("Dividend payments continue.", "The board cut the dividend by 3%.", "thesis_breaking"),
])
def test_one_target_miss_is_pressure_unless_decisive(condition, observation, expected):
    result = _parse_classification_response(json.dumps({
        "stage": "completed", "scope": "direct", "basis": "breach", "condition": condition,
        "observation": observation, "direction": "threatens", "analysis": "The case has broken.",
    }), conditions=(condition,), event=observation)
    assert result.severity == expected
    if expected == "warning":
        assert "case has broken" not in result.analysis


@pytest.mark.parametrize("value", ["19.99", "12"])
def test_investor_trigger_not_gap_sets_urgency(value):
    def classify(trigger, reference):
        return _parse_classification_response(
            json.dumps(dict(basis="breach", scope="direct", direction="threatens", stage="completed",
                            condition_ids=[reference], observation_ids=["fact1"], trigger=trigger,
                            analysis="The margin breached the limit.")),
            conditions=("I own it for margin expansion.", "Operating margin stays above 20%.",
                        "I'm out if operating margin is below 20%."),
            event=f"Operating margin was {value}%.",
        ).severity
    assert classify("target", "must1") == "warning"
    assert classify("decisive", "break1") == "thesis_breaking"
    assert classify("review", "break1") == "warning"


async def test_cross_field_deadline_uses_only_the_investors_terms_and_reported_result(monkeypatch):
    monkeypatch.setattr("app.services.ai_monitor.settings.openai_api_key", "test")
    monkeypatch.setattr("app.services.ai_monitor.settings.anthropic_api_key", "")
    reply = dict(scope="direct", stage="completed", basis="breach", direction="threatens",
                 trigger="decisive", condition_ids=["must1", "break1"], observation_ids=["fact2"],
                 analysis="The settlement fixed the final rate below the agreed floor.")
    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(reply)))]))
    with patch("openai.AsyncOpenAI", return_value=client):
        result = await classify_event(
            "I need a return on my capital.", "The new rate must be at least 7%.",
            "The final rate is binding even if they appeal.", None,
            "The company requested 8%. The final settlement set a 6.5% rate. What to look for: a rate cut.",
            source_text="The company requested 8%. The final settlement set a 6.5% rate.",
        )
    assert (result.severity, result.direction) == ("thesis_breaking", "threatens")
    assert "A decision is needed" in result.analysis


@pytest.mark.parametrize(("condition", "event", "ids", "expected"), [
    ("Keep margin above 20%.", "Margin fell to 19%.", ["fact1"], "warning"),
    ("Default ends the case.", "Example Inc. defaulted.", ["fact1", "fact2"], "thesis_breaking"),
])
def test_decisive_label_does_not_replace_source_checks(condition, event, ids, expected):
    result = _parse_classification_response(json.dumps({
        "basis": "breach", "trigger": "decisive", "condition_ids": ["why1"], "observation_ids": ids,
        "scope": "direct", "stage": "completed", "direction": "threatens", "analysis": "A breach.",
    }), conditions=(condition,), event=event)
    assert result.severity == expected


@pytest.mark.parametrize(("trigger", "facts", "level"), [
    ("review", ["fact1"], "warning"), ("decisive", ["fact2"], "info"),
    ("decisive", ["must1"], "info"), ("decisive", [True], "info"),
    ("decisive", ["fact1", "fact0"], "info"), ("unknown", ["fact1"], "info"),
])
def test_review_cues_and_unresolved_source_references_cannot_break_a_case(trigger, facts, level):
    result = _parse_classification_response(json.dumps({
        "basis": "breach", "trigger": trigger, "condition_ids": ["break1"], "observation_ids": facts,
        "scope": "direct", "stage": "completed", "direction": "threatens", "analysis": "Demand collapsed.",
    }), conditions=("I rely on new orders.", None, "I'd reassess if factory plans were delayed."),
        event="The contractor postponed an expansion.")
    assert result.severity == level
    assert "Demand collapsed" not in result.analysis


def test_no_adverse_development_does_not_erase_supportive_facts():
    result = _parse_classification_response(json.dumps({
        "stage": "none", "scope": "direct", "basis": "pressure", "direction": "supports",
        "analysis": "Bookings grew despite the sell-off.",
    }))
    assert (result.severity, result.direction) == ("warning", "supports")


@pytest.mark.parametrize(("scope", "stage", "expected"), [
    ("direct", "unknown", "info"), (None, None, "info"), ("unrelated", None, "skip"),
    ("direct", "none", "info"), ("unsupported", "completed", "info"),
])
def test_unsupported_breach_metadata_never_triggers_an_alert(scope, stage, expected):
    statement = "A distributor changed its terms."
    result = _parse_classification_response(json.dumps({
        "stage": stage, "scope": scope, "basis": "breach", "direction": "threatens",
        "condition": statement, "observation": statement, "analysis": "The contract is over.",
    }), conditions=(statement,), event=statement)
    assert (result.severity, result.direction, result.analysis) == (expected, "neutral", "")


def test_parse_classification_response_rejects_invalid_severity():
    with pytest.raises(ValueError):
        _parse_classification_response('{"severity":"unknown","analysis":"Nope."}')


async def test_classify_event_stays_quiet_when_no_classifier_is_available():
    with patch("app.services.ai_monitor.settings") as mock_settings:
        mock_settings.anthropic_api_key = None
        mock_settings.openai_api_key = None
        result = await classify_event(
            why_own_it="AI demand should keep the story alive",
            must_remain_true=None,
            what_would_change_my_mind=None,
            ai_summary=None,
            event_description="Orders slowed this quarter.",
            investor_profile="hearsay_driven",
        )

    assert result is None


@pytest.mark.parametrize(("basis", "condition", "observation", "direction", "expected"), [
    ("breach", "The distributor cancels its contract", "The distributor terminated the agreement on Friday.", "threatens", "thesis_breaking"),
    ("breach", "The distributor cancels its contract", "The distributor terminated the agreement on Friday.", "neutral", "info"),
    ("breach", "The distributor cancels its contract", "The distributor terminated the agreement on Friday.", "supports", "warning"),
    ("pressure", "", "", "neutral", "info"),
    ("breach", "The distributor cancels its contract", "won a new contract", "threatens", "info"),
    ("breach", "Revenue declines", "terminated the agreement", "threatens", "info"),
    ("breach", "", "", "threatens", "info"),
    ("breach", "The", "the", "threatens", "info"),
    ("breach", "distributor cancels", "terminated the agree", "threatens", "info"),
    ("breach", "the distributor   cancels its contract", "The distributor terminated the agreement on Friday", "threatens", "thesis_breaking"),
    ("pressure", "", "", "threatens", "warning"),
    ("context", "", "", "supports", "info"),
    ("unrelated", "", "", "neutral", None),
])
async def test_alert_urgency_requires_a_grounded_breach(monkeypatch, basis, condition, observation, direction, expected):
    monkeypatch.setattr("app.services.ai_monitor.settings.openai_api_key", "test")
    monkeypatch.setattr("app.services.ai_monitor.settings.anthropic_api_key", "")
    reply = json.dumps(dict(basis=basis, stage="completed", scope="direct", condition=condition, observation=observation,
                            direction=direction, analysis="The distributor ended the deal."))
    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=reply))]))
    with patch("openai.AsyncOpenAI", return_value=client):
        result = await classify_event(
            why_own_it="Sales depend on a single distributor.", must_remain_true=None,
            what_would_change_my_mind="The distributor cancels its contract.",
            ai_summary="Revenue declines", event_description="The distributor terminated the agreement on Friday.",
        )
    assert (result.severity if result else None) == expected
    if result:
        assert result.direction == ("neutral" if basis == "breach" and expected == "info" else direction)
        assert ("A decision is needed" in result.analysis) == (expected == "thesis_breaking")
        if result.direction == "supports":
            assert result.analysis.endswith("No action needed.")
            assert "Review this position." not in result.analysis
    client.chat.completions.create.assert_awaited_once()


@pytest.mark.parametrize(("description", "observation", "direction"), [
    ("Demand grew this year.", "The contract ended.", "threatens"),
    ("Demand grew this year.", "Demand grew this year.", "neutral"),
    ("The company denied the contract ended.", "the contract ended", "threatens"),
    ("Growth was 5.9%.", "Growth was 5", "threatens"),
])
async def test_proxy_hint_and_neutral_events_cannot_trigger_an_immediate_alert(
    monkeypatch, description, observation, direction,
):
    from app.services.alerts import prepare_monitoring_alert
    from app.services.monitoring_pipeline import classify_candidates_for_thesis
    from app.services.signal_matching import determine_verdict

    monkeypatch.setattr("app.services.ai_monitor.settings.openai_api_key", "")
    monkeypatch.setattr("app.services.ai_monitor.settings.anthropic_api_key", "test")
    condition = "The distributor cancels its contract."
    thesis = SimpleNamespace(why_own_it="Sales depend on distribution.", must_remain_true=None,
                             what_would_change_my_mind=condition, ai_summary=None)
    candidate = {"description": description, "event_type": "news_or_earnings_candidate",
                 "evidence": {"proxy_signal_hint": "The contract ended."}}
    reply = json.dumps(dict(basis="breach", stage="completed", scope="direct", condition=condition, observation=observation,
                            direction=direction, analysis="The deal ended."))
    client = MagicMock()
    client.messages.create = AsyncMock(return_value=SimpleNamespace(content=[SimpleNamespace(text=reply)]))
    with patch("app.services.ai_monitor.anthropic.AsyncAnthropic", return_value=client):
        [(item, level, analysis)] = await classify_candidates_for_thesis(thesis, [candidate])
    event = SimpleNamespace(severity=level, verdict=determine_verdict(level, item), summary=analysis)
    assert level == "info"
    assert prepare_monitoring_alert(email="test@example.com", preferences={}, ticker="ABC",
                                    status_before="active", persisted_events=[event]) is None
    assert "The deal ended" not in analysis


async def test_classify_event_uses_terra_before_anthropic(monkeypatch):
    monkeypatch.setattr("app.services.ai_monitor.settings.openai_api_key", "openai-key")
    monkeypatch.setattr("app.services.ai_monitor.settings.anthropic_api_key", "anthropic-key")
    monkeypatch.setattr("app.services.ai_monitor.settings.openai_reasoning_model", "terra-test")

    openai_client = MagicMock()
    openai_client.chat.completions.create = AsyncMock(
        return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=(
            '{"severity":"warning","direction":"threatens",'
            '"analysis":"ServiceNow subscription growth slowed. Management cut its full-year outlook."}'
        )))])
    )
    anthropic_client = MagicMock()
    anthropic_client.messages.create = AsyncMock()

    with patch("openai.AsyncOpenAI", return_value=openai_client), patch(
        "app.services.ai_monitor.anthropic.AsyncAnthropic", return_value=anthropic_client
    ):
        result = await classify_event(
            why_own_it="Subscription revenue should keep growing.",
            must_remain_true="Subscription growth stays above 20%.",
            what_would_change_my_mind="Growth falls below 15%.",
            ai_summary=None,
            event_description="ServiceNow cut guidance after subscription growth slowed.",
            ticker="NOW",
            company_name="ServiceNow",
        )

    assert result is not None
    assert result.severity == "warning"
    assert openai_client.chat.completions.create.await_args.kwargs["model"] == "terra-test"
    anthropic_client.messages.create.assert_not_awaited()


async def test_provider_fallback_uses_the_same_schema_and_checks_the_actual_result(monkeypatch):
    monkeypatch.setattr("app.services.ai_monitor.settings.openai_api_key", "test")
    monkeypatch.setattr("app.services.ai_monitor.settings.anthropic_api_key", "test")
    first, fallback = MagicMock(), MagicMock()
    first.chat.completions.create = AsyncMock(side_effect=TimeoutError())
    payload = dict(basis="breach", scope="direct", stage="completed", direction="threatens",
                   trigger="decisive", condition_ids=["break1"], observation_ids=["fact1"],
                   analysis="The limit was breached.", measurement=dict(
                       condition_id="break1", metric="retention", threshold="90%", operator="<",
                       kind="level", cadence="year", count=1, readings=[
                           dict(fact_id="fact1", metric="retention", quantity="95%", period="2027", status="actual")]))
    fallback.messages.create = AsyncMock(return_value=SimpleNamespace(
        content=[SimpleNamespace(name="condition_assessment", input=payload)]))
    with patch("openai.AsyncOpenAI", return_value=first), patch(
        "app.services.ai_monitor.anthropic.AsyncAnthropic", return_value=fallback
    ):
        result = await classify_event("Customers renew.", None, "I exit if retention falls below 90%.",
                                      None, "Retention was 95% in 2027.")
    schema = first.chat.completions.create.await_args.kwargs["response_format"]["json_schema"]
    assert schema["strict"] and {"measurement", "plan"} <= set(schema["schema"]["required"])
    assert fallback.messages.create.await_args.kwargs["tools"][0]["input_schema"] == schema["schema"]
    assert result.severity != "thesis_breaking"
    assert "limit was breached" not in result.analysis


def test_normalize_analysis_text_removes_meta_language_and_repeated_action():
    result = _normalize_analysis_text(
        event_description=(
            "ServiceNow is projected to grow subscription revenue 21% to 21.5%, "
            "supported by improving demand."
        ),
        analysis=(
            "That range, if it prints, would support the demand story the thesis "
            "requires and suggests AI-driven upsell is not yet stalling. "
            "No rush, keep watching for now."
        ),
        severity="info",
        investor_profile="thesis_driven",
    )
    assert result == (
        "ServiceNow is projected to grow subscription revenue 21% to 21.5%, "
        "supported by improving demand. No action needed."
    )
    assert "thesis" not in result.lower()
    assert "story" not in result.lower()
    assert "suggests" not in result.lower()
    assert "no rush" not in result.lower()


def test_normalize_analysis_text_keeps_concrete_read_and_uses_direct_action():
    result = _normalize_analysis_text(
        event_description=(
            "ServiceNow shares fell 36%, while subscription growth remained solid."
        ),
        analysis=(
            "This evidence threatens your reason. The market is worried about AI "
            "competition, although reported subscription growth remains solid."
        ),
        severity="warning",
        investor_profile="thesis_driven",
    )
    assert result == (
        "The market is worried about AI competition, although reported subscription "
        "growth remains solid. Review this position."
    )
    assert "this evidence" not in result.lower()
    assert "pillar" not in result.lower()
    assert "background noise" not in result.lower()


def test_normalize_analysis_text_preserves_two_direct_sentences():
    result = _normalize_analysis_text(
        event_description="ServiceNow reported quarterly results.",
        analysis=(
            "ServiceNow's customer demand is holding up. "
            "Subscription revenue grew 22%."
        ),
        severity="info",
        investor_profile="thesis_driven",
    )
    assert result == (
        "ServiceNow's customer demand is holding up. "
        "Subscription revenue grew 22%. No action needed."
    )
