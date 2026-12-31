import pytest

from app.services.reasoning.gateway import ThesisReasoningGateway, _CHEAP_PROVIDERS, _EXPENSIVE_PROVIDERS
from app.services.reasoning.types import ReasoningRequest, ReasoningResult, ReasoningTaskType
from app.services.reasoning.validators import output_needs_escalation


class StubProvider:
    def __init__(self, name: str, result: ReasoningResult):
        self.name = name
        self._result = result

    async def run(self, request: ReasoningRequest) -> ReasoningResult:
        return self._result


def _request(why_own_it: str = "Revenue should keep growing.") -> ReasoningRequest:
    return ReasoningRequest(
        task_type=ReasoningTaskType.DECOMPOSE_THESIS,
        payload={
            "ticker": "AAPL",
            "name": "Apple Inc",
            "why_own_it": why_own_it,
            "must_remain_true": None,
            "what_would_change_my_mind": None,
        },
    )


def test_default_provider_order_keeps_openai_primary():
    assert [provider.name for provider in _CHEAP_PROVIDERS] == ["openai_luna", "openai", "anthropic"]
    assert [provider.name for provider in _EXPENSIVE_PROVIDERS] == ["openai", "anthropic"]


@pytest.mark.parametrize(("rating", "observable", "confirmation", "expected"), [
    ("high", False, False, "low"),
    ("high", None, False, "medium"),
    ("high", True, True, "medium"),
    ("high", True, False, "high"),
    ("low", True, False, "low"),
])
async def test_monitorability_respects_usable_signals_without_rewriting_provider_output(
    rating, observable, confirmation, expected,
):
    raw = {
        "reason_type": "business_performance", "monitorability": rating, "decomposition_confidence": 0.9,
        "claims": [{
            "claim_text": "Service revenue grows above 10%.", "source_field": "why_own_it", "claim_type": "growth",
            "entities": [{
                "entity_name": "Apple Inc", "entity_type": "held_company", "confirmation_required": False,
                "signals": [{
                    "signal_type": "revenue_growth", "signal_label": "Apple service revenue growth",
                    "observable": observable, "confirmation_required": confirmation, "materiality": "high",
                }],
            }],
        }],
    }
    provider = StubProvider("test", ReasoningResult(
        True, "success", "test", "model", "test", None, raw, None, 1, None,
    ))
    gateway = ThesisReasoningGateway(providers=[provider])
    result = await gateway.run(_request("Service revenue must stay above 10% growth."))
    assert result.success
    assert result.normalized_output["monitorability"] == expected
    assert result.raw_output["monitorability"] == rating


def _assessed_output():
    return {
        "reason_type": "business_performance", "monitorability": "medium", "decomposition_confidence": 0.9,
        "assessment": {"kind": "direct", "source_field": "must_remain_true",
                       "quote": "Service revenue growth stays above 12%.",
                       "signal_label": "Example service revenue growth"},
        "claims": [{
            "claim_text": "Service revenue growth stays above 12%.",
            "source_field": "must_remain_true", "claim_type": "growth", "confidence": 0.9,
            "entities": [{
                "entity_name": "Example", "entity_ticker": "EX", "entity_type": "held_company",
                "confirmation_required": False, "signals": [{
                    "signal_type": "transcript_topic", "signal_label": "Example service revenue growth",
                    "signal_config_json": {"topic": "Example service revenue growth"},
                    "observable": True, "confirmation_required": False, "materiality": "high", "confidence": 0.9,
                    "evidence_scope": "company",
                }],
            }],
        }],
    }


async def _assess(raw, must="Service revenue growth stays above 12%."):
    request = _request("I expect repeat sales from the service business.")
    request.payload.update(ticker="EX", name="Example", must_remain_true=must)
    provider = StubProvider("test", ReasoningResult(
        True, "success", "test", "model", "v11", None, raw, None, 1, None,
    ))
    result = await ThesisReasoningGateway(providers=[provider]).run(request)
    assert result.success
    return result


@pytest.mark.parametrize("review", [
    "verified", "unverified", "unavailable", "wrong_company", "already_active", "speculative",
    "price_only", "still_pending", "unrelated_field", "different_check", "malformed", "proxy",
])
async def test_only_use_a_second_read_if_it_recovers_a_concrete_watch(review):
    from copy import deepcopy
    from unittest.mock import AsyncMock

    from tests.eval.outcomes import saved_rating

    request = _request("Existing customers stay with the service because switching is costly.")
    request.payload.update(ticker="EX", name="Example", must_remain_true="Repeat service bookings are my best clue.")
    raw = _assessed_output()
    raw["assessment"].update(kind="indirect", quote=request.payload["must_remain_true"],
                             signal_label="Repeat service bookings")
    claim = raw["claims"][0]
    claim.update(claim_text="Repeat service bookings stay steady.", claim_type="demand")
    entity = claim["entities"][0]
    entity.update(relation_type="validated_by", confirmation_required=True)
    signal = entity["signals"][0]
    signal.update(confidence=0.76, confirmation_required=True, signal_label="Repeat service bookings",
                  signal_config_json={"topic": "Example repeat service bookings"})
    second = deepcopy(raw)
    checked = second["claims"][0]["entities"][0]
    checked.update(confirmation_required=False, entity_ticker="OTHER" if review == "wrong_company" else "EX")
    checked["signals"][0].update(confidence=0.91 if review != "unverified" else 0.65, confirmation_required=False)
    if review == "price_only":
        checked["signals"][0].update(signal_type="price_move", signal_config_json={"threshold_pct": 5})
    if review == "still_pending":
        checked["signals"][0]["confirmation_required"] = True
    if review == "unrelated_field":
        second["claims"][0]["source_field"] = "why_own_it"
    if review == "different_check":
        request.payload["must_remain_true"] += " Service costs must stay flat."
        second["assessment"].update(quote="Service costs must stay flat.", signal_label="Service costs")
        checked["signals"][0].update(signal_label="Service costs", signal_config_json={"topic": "Example service costs"})
    if review == "malformed":
        second["claims"][0]["claim_text"] = ["invalid"]
    if review == "proxy":
        entity["signals"].append(dict(signal, signal_label="Example operating margin",
            signal_type="earnings_growth", confidence=0.92, confirmation_required=False,
            signal_config_json={"metric": "operating_margin"}))
    if review == "already_active":
        signal.update(confidence=0.9, confirmation_required=False)
    if review == "speculative":
        raw["assessment"]["kind"] = "speculative"
        raw["monitorability"] = "low"

    def provider(name, output):
        return StubProvider(name, ReasoningResult(True, "success", name, name, "test", None, output, None, 1, None))

    first, fallback = provider("openai_luna", raw), provider("openai", second)
    fallback.run = AsyncMock(wraps=fallback.run, side_effect=TimeoutError if review == "unavailable" else None)
    unused = provider("third", second)
    unused.run = AsyncMock()
    result = await ThesisReasoningGateway([first, fallback, unused]).run(request)
    assert fallback.run.await_count == (0 if review in {"already_active", "speculative"} else 1)
    unused.run.assert_not_awaited()
    recovered = review in {"verified", "proxy"}
    assert result.success and result.provider == ("openai" if recovered else "openai_luna")
    rating = await saved_rating(request.payload, result)
    assert rating["watch_review"] == (
        "recovered" if recovered else "retained_draft" if fallback.run.await_count else None
    )
    assert rating["active_signals"] == int(recovered or review == "already_active")
    assert rating["actual_monitorability"] == raw["monitorability"]
    assert rating["central_signals"] == []
    assert len(rating["live_watches"]) == rating["active_signals"]
    if review == "verified":
        assert rating["live_watches"][0]["label"] == "EX Repeat service bookings"


async def test_direct_test_requires_both_material_coverage_and_a_high_assessment():
    raw = _assessed_output()
    result = await _assess(raw)
    assert result.normalized_output["monitorability"] == "medium"
    raw["monitorability"] = "high"
    result = await _assess(raw)
    assert result.normalized_output["monitorability"] == "high"
    assert "central_test" not in str(result.raw_output)
    raw["reason_type"] = "macro_theme"
    assert (await _assess(raw)).normalized_output["monitorability"] == "medium"


@pytest.mark.parametrize("claim_type", ["income", "valuation"])
async def test_reported_ratio_can_be_monitored_from_earnings_calls(claim_type):
    raw = _assessed_output()
    raw["monitorability"] = "high"
    claim = raw["claims"][0]
    claim["claim_type"] = claim_type
    claim["claim_text"] = raw["assessment"]["quote"] = "Dividend payout stays below 60%."
    signal = claim["entities"][0]["signals"][0]
    signal["signal_label"] = raw["assessment"]["signal_label"] = "Example dividend payout ratio"
    signal["signal_config_json"]["topic"] = signal["signal_label"]
    assert (await _assess(raw, claim["claim_text"])).normalized_output["monitorability"] == "high"


async def test_company_wide_numeric_check_is_not_segment_coverage():
    raw = _assessed_output()
    raw["monitorability"] = "high"
    signal = raw["claims"][0]["entities"][0]["signals"][0]
    signal.update(signal_type="revenue_growth", signal_config_json={"metric": "revenue_growth_yoy"})
    assert (await _assess(raw)).normalized_output["monitorability"] == "medium"


@pytest.mark.parametrize("kind, expected", [("speculative", "low"), ("indirect", "medium")])
async def test_secondary_filing_metric_does_not_upgrade_a_narrative(kind, expected):
    raw = _assessed_output()
    raw["assessment"]["kind"] = kind
    raw["monitorability"] = "high"
    assert (await _assess(raw)).normalized_output["monitorability"] == expected


async def test_direct_test_needs_the_original_criterion_and_its_own_signal():
    raw = _assessed_output()
    raw["monitorability"] = "high"
    for must in ("Service revenue growth stays above 12% for two years.", "The company used to grow 12%.",
                 "Service revenue growth stays above 12%; for two full years."):
        assert (await _assess(raw, must)).normalized_output["monitorability"] == "medium"
    raw["claims"][0]["source_field"] = "why_own_it"
    assert (await _assess(raw)).normalized_output["monitorability"] == "medium"
    raw["claims"][0]["source_field"] = "must_remain_true"
    raw["assessment"]["signal_label"] = "Example free cash flow"
    assert (await _assess(raw)).normalized_output["monitorability"] == "medium"


@pytest.mark.parametrize("bad", [None, "direct", {}, {"kind": "direct", "source_field": []}])
async def test_malformed_assessment_cannot_back_a_high_rating(bad):
    raw = _assessed_output()
    raw.update(assessment=bad, monitorability="high")
    assert (await _assess(raw)).normalized_output["monitorability"] == "medium"


async def test_reference_survives_display_label_and_order_but_not_ambiguity():
    from copy import deepcopy

    raw = _assessed_output()
    raw["monitorability"] = "high"
    claim = raw["claims"][0]
    signal = claim["entities"][0]["signals"][0]
    raw["assessment"]["signal_label"] = signal["signal_label"] = "Service revenue growth"
    other = deepcopy(claim)
    other.update(source_field="why_own_it", claim_text="I expect repeat sales.")
    raw["claims"].insert(0, other)
    result = await _assess(raw)
    selected = result.normalized_output["claims"][1]["entities"][0]["signals"][0]
    assert selected["signal_label"] == "EX Service revenue growth"
    assert selected["central_test"] is True
    assert result.normalized_output["monitorability"] == "high"
    raw["assessment"]["signal_label"] = "EX  service REVENUE growth"
    assert (await _assess(raw)).normalized_output["monitorability"] == "high"
    other["source_field"] = "must_remain_true"
    assert (await _assess(raw)).normalized_output["monitorability"] == "medium"


async def test_speculative_explanation_can_have_a_verifiable_partial_test():
    raw = _assessed_output()
    raw["assessment"]["kind"] = "speculative"
    assert (await _assess(raw)).normalized_output["monitorability"] == "medium"
    assert (await _assess(raw, must="")).normalized_output["monitorability"] == "low"
    raw["claims"][0]["entities"][0]["signals"][0]["confirmation_required"] = True
    assert (await _assess(raw)).normalized_output["monitorability"] == "low"


async def test_unverified_signal_cannot_sustain_a_high_rating():
    raw = _assessed_output()
    raw["monitorability"] = "high"
    raw["claims"][0]["entities"][0]["signals"][0]["confirmation_required"] = True
    assert (await _assess(raw)).normalized_output["monitorability"] == "medium"


def test_assessment_precedes_rating_in_structured_model_output():
    from app.services.reasoning.providers.openai_provider import OpenAIReasoningProvider

    schema = OpenAIReasoningProvider()._response_schema()
    fields = list(schema["properties"])
    assert "assessment" in schema["required"]
    assert fields.index("assessment") < fields.index("monitorability")
    assessment = schema["properties"]["assessment"]
    assert set(assessment["required"]) == set(_assessed_output()["assessment"])
    assert assessment["additionalProperties"] is False


async def test_gateway_stops_on_first_successful_provider():
    gateway = ThesisReasoningGateway(
        providers=[
            StubProvider(
                "openai",
                ReasoningResult(
                    success=True,
                    status="success",
                    provider="openai",
                    model="test-model",
                    prompt_version="v1",
                    normalized_output=None,
                    raw_output={
                        "reason_type": "business_performance",
                        "monitorability": "medium",
                        "decomposition_confidence": 0.8,
                        "claims": [{
                            "claim_text": "Revenue remains healthy.",
                            "source_field": "must_remain_true",
                            "claim_type": "growth",
                            "confidence": 0.8,
                            "entities": [],
                        }],
                    },
                    confidence=None,
                    latency_ms=50,
                    failure_reason=None,
                ),
            )
        ]
    )

    result = await gateway.run(_request())
    assert result.success is True
    assert result.provider == "openai"
    assert result.normalized_output is not None
    assert result.normalized_output["claims"][0]["source_field"] == "must_remain_true"


async def test_gateway_escalates_when_first_provider_returns_weak_output():
    gateway = ThesisReasoningGateway(
        providers=[
            StubProvider(
                "openai",
                ReasoningResult(
                    success=True,
                    status="success",
                    provider="openai",
                    model="test-model",
                    prompt_version="v1",
                    normalized_output=None,
                    raw_output={
                        "reason_type": "business_performance",
                        "monitorability": "medium",
                        "decomposition_confidence": 0.2,
                        "claims": [],
                    },
                    confidence=None,
                    latency_ms=50,
                    failure_reason=None,
                ),
            ),
            StubProvider(
                "anthropic",
                ReasoningResult(
                    success=True,
                    status="success",
                    provider="anthropic",
                    model="test-model",
                    prompt_version="v1",
                    normalized_output=None,
                    raw_output={
                        "reason_type": "business_performance",
                        "monitorability": "medium",
                        "decomposition_confidence": 0.8,
                        "claims": [{"claim_text": "Revenue remains healthy.", "claim_type": "growth", "confidence": 0.8, "entities": []}],
                    },
                    confidence=None,
                    latency_ms=50,
                    failure_reason=None,
                ),
            ),
        ]
    )

    result = await gateway.run(_request())
    assert result.success is True
    assert result.provider == "anthropic"


async def test_gateway_returns_pending_when_all_providers_fail():
    gateway = ThesisReasoningGateway(
        providers=[
            StubProvider(
                "openai",
                ReasoningResult(False, "failed", "openai", "m1", "v1", None, None, None, 10, "timeout", True),
            ),
            StubProvider(
                "anthropic",
                ReasoningResult(False, "failed", "anthropic", "m2", "v1", None, None, None, 20, "rate limit", True),
            ),
        ]
    )

    result = await gateway.run(_request())
    assert result.success is False
    assert result.status == "pending"


async def test_gateway_escalates_when_first_provider_returns_odd_signal_mapping():
    gateway = ThesisReasoningGateway(
        providers=[
            StubProvider(
                "openai",
                ReasoningResult(
                    success=True,
                    status="success",
                    provider="openai",
                    model="test-model",
                    prompt_version="v1",
                    normalized_output=None,
                    raw_output={
                        "reason_type": "business_performance",
                        "monitorability": "medium",
                        "decomposition_confidence": 0.9,
                        "claims": [
                            {
                                "claim_text": "Margins should expand.",
                                "claim_type": "margins",
                                "confidence": 0.9,
                                "entities": [
                                    {
                                        "entity_name": "Apple Inc",
                                        "entity_ticker": "AAPL",
                                        "entity_type": "held_company",
                                        "signals": [
                                            {
                                                "signal_type": "macro_series_change",
                                                "signal_label": "Macro series",
                                                "confidence": 0.9,
                                                "confirmation_required": False,
                                            }
                                        ],
                                    }
                                ],
                            }
                        ],
                    },
                    confidence=None,
                    latency_ms=50,
                    failure_reason=None,
                ),
            ),
            StubProvider(
                "anthropic",
                ReasoningResult(
                    success=True,
                    status="success",
                    provider="anthropic",
                    model="test-model",
                    prompt_version="v1",
                    normalized_output=None,
                    raw_output={
                        "reason_type": "business_performance",
                        "monitorability": "medium",
                        "decomposition_confidence": 0.8,
                        "claims": [
                            {
                                "claim_text": "Margins should expand.",
                                "claim_type": "margins",
                                "confidence": 0.8,
                                "entities": [
                                    {
                                        "entity_name": "Apple Inc",
                                        "entity_ticker": "AAPL",
                                        "entity_type": "held_company",
                                        "signals": [
                                            {
                                                "signal_type": "guidance_change",
                                                "signal_label": "Guidance commentary",
                                                "confidence": 0.8,
                                                "confirmation_required": False,
                                            }
                                        ],
                                    }
                                ],
                            }
                        ],
                    },
                    confidence=None,
                    latency_ms=50,
                    failure_reason=None,
                ),
            ),
        ]
    )

    result = await gateway.run(_request("Margins should expand as the product mix improves."))
    assert result.success is True
    assert result.provider == "anthropic"


async def test_gateway_salvages_valid_signals_when_one_mapping_is_invalid():
    gateway = ThesisReasoningGateway(
        providers=[
            StubProvider(
                "openai",
                ReasoningResult(
                    success=True,
                    status="success",
                    provider="openai",
                    model="test-model",
                    prompt_version="v1",
                    normalized_output=None,
                    raw_output={
                        "reason_type": "business_performance",
                        "monitorability": "high",
                        "decomposition_confidence": 0.9,
                        "claims": [
                            {
                                "claim_text": "Data center demand remains strong.",
                                "claim_type": "growth",
                                "confidence": 0.9,
                                "entities": [
                                    {
                                        "entity_name": "NVIDIA",
                                        "entity_ticker": "NVDA",
                                        "entity_type": "held_company",
                                        "signals": [
                                            {
                                                "signal_type": "revenue_growth",
                                                "signal_label": "Data center revenue growth",
                                                "confidence": 0.9,
                                                "confirmation_required": False,
                                            }
                                        ],
                                    }
                                ],
                            },
                            {
                                "claim_text": "Hyperscaler capex remains strong.",
                                "claim_type": "demand",
                                "confidence": 0.85,
                                "entities": [
                                    {
                                        "entity_name": "Hyperscalers",
                                        "entity_ticker": None,
                                        "entity_type": "customer",
                                        "signals": [
                                            {
                                                "signal_type": "macro_series_change",
                                                "signal_label": "Hyperscaler capex",
                                                "confidence": 0.85,
                                                "confirmation_required": False,
                                            }
                                        ],
                                    }
                                ],
                            },
                        ],
                    },
                    confidence=None,
                    latency_ms=50,
                    failure_reason=None,
                ),
            )
        ]
    )

    result = await gateway.run(_request("AI demand and capex should keep driving NVDA data center growth."))
    assert result.success is True
    assert result.provider == "openai"
    assert result.normalized_output is not None
    assert len(result.normalized_output["claims"]) == 1
    assert result.normalized_output["claims"][0]["entities"][0]["signals"][0]["signal_type"] == "revenue_growth"


async def test_gateway_allows_earnings_growth_for_demand_claims():
    gateway = ThesisReasoningGateway(
        providers=[
            StubProvider(
                "openai",
                ReasoningResult(
                    success=True,
                    status="success",
                    provider="openai",
                    model="test-model",
                    prompt_version="v1",
                    normalized_output=None,
                    raw_output={
                        "reason_type": "business_performance",
                        "monitorability": "high",
                        "decomposition_confidence": 0.9,
                        "claims": [
                            {
                                "claim_text": "AI demand should keep driving datacenter growth.",
                                "claim_type": "demand",
                                "confidence": 0.9,
                                "entities": [
                                    {
                                        "entity_name": "NVIDIA",
                                        "entity_ticker": "NVDA",
                                        "entity_type": "held_company",
                                        "signals": [
                                            {
                                                "signal_type": "earnings_growth",
                                                "signal_label": "Earnings growth",
                                                "confidence": 0.9,
                                                "confirmation_required": False,
                                            }
                                        ],
                                    }
                                ],
                            }
                        ],
                    },
                    confidence=None,
                    latency_ms=50,
                    failure_reason=None,
                ),
            )
        ]
    )

    result = await gateway.run(_request("AI demand continues to drive strong datacenter GPU sales growth."))
    assert result.success is True
    assert result.provider == "openai"


def _proxy_heavy_output(confidence: float, *, all_signals_require_confirmation: bool, include_unflagged_signal: bool = False) -> dict:
    signal = {
        "signal_type": "news_topic",
        "signal_label": "competitor product launch",
        "confirmation_required": all_signals_require_confirmation,
    }
    extra_signals = []
    if include_unflagged_signal:
        extra_signals.append({
            "signal_type": "news_topic",
            "signal_label": "second signal without flag",
        })
    return {
        "reason_type": "mixed",
        "monitorability": "low",
        "decomposition_confidence": confidence,
        "claims": [
            {
                "claim_text": "Competitor erodes market share.",
                "claim_type": "growth",
                "entities": [
                    {
                        "entity_type": "competitor",
                        "signals": [signal] + extra_signals,
                    }
                ],
            }
        ],
    }


def test_proxy_gate_skipped_when_every_signal_self_flagged_for_confirmation():
    """Proxy-heavy output with confidence below 0.65 normally escalates, but if
    the LLM has already marked every signal `confirmation_required: true` the
    gate is double-counting humility — surface the claims for user confirmation
    instead of dropping them to baseline floor."""
    output = _proxy_heavy_output(0.6, all_signals_require_confirmation=True)
    escalate, reason = output_needs_escalation(output, original_text="some messy diary thesis")
    assert escalate is False, f"Should not escalate when self-flagged; reason={reason}"


@pytest.mark.parametrize("mixed", [False, True], ids=["explicit-false", "missing-flag-in-mix"])
def test_proxy_gate_requires_every_signal_to_request_confirmation(mixed):
    output = _proxy_heavy_output(0.6, all_signals_require_confirmation=mixed, include_unflagged_signal=mixed)
    escalate, reason = output_needs_escalation(output, original_text="some messy diary thesis")
    assert escalate is True
    assert reason == "Proxy-heavy decomposition requires higher confidence"


def test_low_confidence_in_soft_band_passes_when_every_signal_self_flagged():
    """Qualitative-only inputs produce honest low-confidence output (e.g. 0.5).
    The confidence-too-low gate used to discard those to the baseline floor;
    self-flagged signals absorb the residual uncertainty via UI confirmation,
    so the soft band (0.4 - 0.55) is now passable."""
    output = _proxy_heavy_output(0.5, all_signals_require_confirmation=True)
    escalate, reason = output_needs_escalation(output, original_text="qualitative thesis text")
    assert escalate is False, f"Soft-band confidence with self-flagged signals should pass; reason={reason}"


def test_low_confidence_in_soft_band_fails_when_not_self_flagged():
    """Without self-flagged signals there's no UI confirmation backstop, so
    the soft band still escalates."""
    output = _proxy_heavy_output(0.5, all_signals_require_confirmation=False)
    escalate, reason = output_needs_escalation(output, original_text="qualitative thesis text")
    assert escalate is True
    assert reason == "Decomposition confidence too low"


def test_low_confidence_below_hard_floor_always_escalates():
    """Confidence below the hard 0.4 floor escalates even when self-flagged —
    UI confirmation can't compensate for output that unreliable."""
    output = _proxy_heavy_output(0.35, all_signals_require_confirmation=True)
    escalate, reason = output_needs_escalation(output, original_text="qualitative thesis text")
    assert escalate is True
    assert reason == "Decomposition confidence too low"
