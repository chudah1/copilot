import re
from typing import Any

from app.services.monitoring import company_metric_matches_signal_scope
from app.services.signal_quality import auto_activatable, cap_claim_signals, filter_signal_payloads


VALID_REASON_TYPES = {
    "business_performance",
    "valuation",
    "macro_theme",
    "income",
    "portfolio_role",
    "behavioral",
    "social_proof",
    "constraint_based",
    "mixed",
    "unclear",
}
VALID_MONITORABILITY = {"high", "medium", "low"}
VALID_CLAIM_TYPES = {
    "growth",
    "margins",
    "demand",
    "valuation",
    "cash_flow",
    "income",
    "macro_tailwind",
    "portfolio_fit",
    "other",
}
VALID_ENTITY_TYPES = {
    "held_company",
    "supplier",
    "customer",
    "competitor",
    "benchmark",
    "macro_series",
    "commodity",
    "sector_proxy",
    "other",
}
VALID_RELATION_TYPES = {
    "depends_on",
    "validated_by",
    "threatened_by",
    "compared_against",
}
VALID_SIGNAL_TYPES = {
    "price_move",
    "revenue_growth",
    "earnings_growth",
    "guidance_change",
    "earnings_surprise",
    "transcript_topic",
    "news_topic",
    "insider_transaction",
    "dividend_change",
    "macro_series_change",
}
VALID_CLAIM_SOURCE_FIELDS = {
    "why_own_it",
    "must_remain_true",
    "what_would_change_my_mind",
}
VAGUE_PATTERNS = (
    r"\bfriend recommended\b",
    r"\brecommended it\b",
    r"\btip from\b",
    r"\beveryone was talking about it\b",
    r"\bnot sure\b",
    r"\bjust because\b",
    r"\bi like the stock\b",
)
DESCRIPTIVE_PATTERNS = (
    r"^\s*they make\b",
    r"^\s*it('?s| is) a\b",
    r"^\s*this company\b",
    r"^\s*they are\b",
)


def normalized_text(value: str | None) -> str:
    return (value or "").strip()


def to_float(value: Any) -> float | None:
    if value in (None, "", "null"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def is_vague_thesis(text: str) -> bool:
    lowered = text.lower()
    return any(re.search(pattern, lowered) for pattern in VAGUE_PATTERNS) or len(text.split()) < 5


def is_descriptive_only(text: str) -> bool:
    lowered = text.lower()
    return any(re.search(pattern, lowered) for pattern in DESCRIPTIVE_PATTERNS)


def _grounded_test(assessment: dict, payload: dict) -> bool:
    field = assessment.get("source_field")
    quote = assessment.get("quote")
    if not isinstance(field, str) or field not in VALID_CLAIM_SOURCE_FIELDS or not isinstance(quote, str):
        return False
    excerpt = " ".join(quote.casefold().split()).rstrip(".!?")
    original = " ".join((payload.get(field) or "").casefold().split())
    return len(excerpt.split()) >= 2 and re.search(
        rf"(?:^|(?<=[.!?]) ){re.escape(excerpt)}(?:[.!?](?= |$)|$)", original,
    ) is not None


def _direct_metric_supported(signal: dict, payload: dict) -> bool:
    if signal["signal_type"] not in {"revenue_growth", "earnings_growth"}:
        return True
    config = signal["signal_config_json"]
    metric = signal["signal_type"] + "_yoy"
    return (
        config.get("metric") == metric and not config.get("segment")
        and company_metric_matches_signal_scope(
            metric, signal["signal_label"], ticker=payload["ticker"], company_name=payload.get("name") or "",
        )
    )


def _label_key(label: object, ticker: str) -> str:
    if not isinstance(label, str):
        return ""
    return " ".join(label.casefold().split()).removeprefix(ticker.casefold() + " ")


def partial_watch_key(
    output: dict, payload: dict, raw: dict, *, verify: bool = False,
) -> tuple[str, str] | None:
    """Only retry an unambiguous, investor-named check with no usable watch."""
    assessment = raw.get("assessment")
    ticker = (payload.get("ticker") or "").strip().upper()
    if (not ticker or output["monitorability"] != "medium" or not isinstance(assessment, dict)
            or assessment.get("kind") != "indirect" or not _grounded_test(assessment, payload)):
        return None
    label = _label_key(assessment.get("signal_label"), ticker)
    if len(label.split()) < 2:
        return None
    phrase = re.compile(rf"(?<!\w){re.escape(label)}(?!\w)")
    match = None
    for claim in output["claims"]:
        field = claim["source_field"]
        for entity in claim["entities"]:
            held = entity["entity_type"] == "held_company" and entity["entity_ticker"] == ticker
            for signal in entity["signals"]:
                config = signal["signal_config_json"]
                active = auto_activatable(entity, signal, config, held_company_match=held)
                if active and not verify and _direct_metric_supported(signal, payload):
                    return None
                if (not held or field not in {"must_remain_true", "what_would_change_my_mind"}
                        or _label_key(signal["signal_label"], ticker) != label
                        or not phrase.search(" ".join((payload.get(field) or "").casefold().split()))
                        or signal["signal_type"] not in {"news_topic", "transcript_topic"}
                        or signal["evidence_scope"] != "company" or not signal["quality"]["material"]
                        or signal["quality"]["status"] != "ready" or not config.get("topic")
                        or signal["raw_extraction_json"].get("observable") is not True
                        or any(config.get(k) for k in ("proxy_for", "proxy_source_metric", "proxy_review_required"))):
                    continue
                if verify and (
                    not active or entity["confirmation_required"] or signal["confirmation_required"]
                    or assessment.get("source_field") != field
                    or not phrase.search(" ".join(assessment["quote"].casefold().split()))
                ):
                    continue
                if match is not None:
                    return None
                match = field, label
    return match


def calibrated_monitorability(output: dict[str, Any], *, payload: dict, raw_output: dict) -> str:
    """Require the investor's own central test, not a watch on a side issue."""
    proposed = output["monitorability"]
    assessment = raw_output.get("assessment")
    if not isinstance(assessment, dict):
        assessment = {}
    speculative = assessment.get("kind") == "speculative"
    if proposed == "low" or (speculative and proposed != "medium"):
        return "low"
    # A company's own result alone cannot establish a macro trend, a
    # portfolio role or trust in a person. Don't overrule a partial rating.
    direct = (
        proposed == "high" and assessment.get("kind") == "direct"
        and output["reason_type"] in {"business_performance", "income", "valuation", "mixed"}
        and _grounded_test(assessment, payload)
    )
    ticker = (payload.get("ticker") or "").strip().upper()
    label = _label_key(assessment.get("signal_label"), ticker)
    partial_test = speculative and assessment.get("source_field") in (
        "must_remain_true", "what_would_change_my_mind",
    ) and _grounded_test(assessment, payload)
    matches = []
    usable = False
    for claim in output["claims"]:
        for entity in claim["entities"]:
            for signal in entity["signals"]:
                if not signal["observable"] or signal["quality"]["status"] != "ready":
                    continue
                usable = True
                raw = signal["raw_extraction_json"]
                if (raw.get("observable") is True and raw.get("materiality") in {"medium", "high"}
                        and not signal["confirmation_required"]
                        and not entity["confirmation_required"]):
                    if "assessment" not in raw_output:  # Legacy providers may only be downgraded.
                        return proposed
                    # Display labels may gain a ticker. Bind to the original label on
                    # a surviving signal, never to an index the model has to predict.
                    if ((direct or partial_test) and ticker and label
                            and claim["source_field"] == assessment.get("source_field")
                            and _label_key(raw.get("signal_label"), ticker) == label
                            and signal["evidence_scope"] == "company"
                            and not signal["signal_config_json"].get("proxy_review_required")
                            and entity["entity_type"] == "held_company"
                            and entity["entity_ticker"] == ticker
                            and _direct_metric_supported(signal, payload)):
                        matches.append(signal)
    if speculative:
        return "medium" if len(matches) == 1 else "low"
    if len(matches) == 1:
        matches[0]["central_test"] = True
        return "high"
    return "medium" if usable else "low"


def normalize_decomposition_output(raw_output: dict[str, Any]) -> dict[str, Any]:
    reason_type = str(raw_output.get("reason_type", "")).strip()
    if reason_type not in VALID_REASON_TYPES:
        reason_type = "unclear"

    monitorability = str(raw_output.get("monitorability", "")).strip()
    if monitorability not in VALID_MONITORABILITY:
        monitorability = "low"

    claims: list[dict[str, Any]] = []
    for position, claim in enumerate(raw_output.get("claims", []) if isinstance(raw_output.get("claims"), list) else [], start=1):
        if not isinstance(claim, dict):
            continue
        claim_text = normalized_text(claim.get("claim_text"))
        if not claim_text:
            continue
        claim_type = str(claim.get("claim_type", "")).strip() or "other"
        if claim_type not in VALID_CLAIM_TYPES:
            claim_type = "other"
        source_field = str(claim.get("source_field", "")).strip() or None
        if source_field not in VALID_CLAIM_SOURCE_FIELDS:
            source_field = None
        entities: list[dict[str, Any]] = []
        for entity in claim.get("entities", []) if isinstance(claim.get("entities"), list) else []:
            if not isinstance(entity, dict):
                continue
            entity_name = normalized_text(entity.get("entity_name"))
            if not entity_name:
                continue
            entity_type = str(entity.get("entity_type", "")).strip() or "other"
            if entity_type not in VALID_ENTITY_TYPES:
                entity_type = "other"
            relation_type = str(entity.get("relation_type", "")).strip() or None
            if relation_type and relation_type not in VALID_RELATION_TYPES:
                relation_type = None
            signals: list[dict[str, Any]] = []
            for signal in entity.get("signals", []) if isinstance(entity.get("signals"), list) else []:
                if not isinstance(signal, dict):
                    continue
                signal_type = str(signal.get("signal_type", "")).strip()
                if signal_type not in VALID_SIGNAL_TYPES:
                    continue
                signals.append(
                    {
                        "signal_type": signal_type,
                        "signal_label": normalized_text(signal.get("signal_label")) or None,
                        "direction": normalized_text(signal.get("direction")).lower() or None,
                        "evidence_scope": normalized_text(signal.get("evidence_scope")).lower() or None,
                        "materiality": normalized_text(signal.get("materiality")).lower() or None,
                        "observable": signal.get("observable") if isinstance(signal.get("observable"), bool) else None,
                        "signal_config_json": signal.get("signal_config_json") if isinstance(signal.get("signal_config_json"), dict) else {},
                        "rationale": normalized_text(signal.get("rationale")) or None,
                        "confidence": to_float(signal.get("confidence")),
                        "confirmation_required": bool(signal.get("confirmation_required", True)),
                        "raw_extraction_json": signal,
                    }
                )
            signals = filter_signal_payloads(
                signals,
                claim_text=claim_text,
                source_field=source_field,
                entity_name=entity_name,
                entity_ticker=normalized_text(entity.get("entity_ticker")).upper() or None,
                entity_type=entity_type,
                relation_type=relation_type,
            )
            entities.append(
                {
                    "entity_name": entity_name,
                    "entity_ticker": normalized_text(entity.get("entity_ticker")).upper() or None,
                    "entity_type": entity_type,
                    "relation_type": relation_type,
                    "rationale": normalized_text(entity.get("rationale")) or None,
                    "confidence": to_float(entity.get("confidence")),
                    "confirmation_required": bool(entity.get("confirmation_required", True)),
                    "raw_extraction_json": entity,
                    "signals": signals[:5],
                }
            )
        entities = cap_claim_signals(entities)
        claims.append(
            {
                "claim_text": claim_text,
                "source_field": source_field,
                "claim_type": claim_type,
                "confidence": to_float(claim.get("confidence")),
                "position": position,
                "raw_extraction_json": claim,
                "entities": entities[:5],
            }
        )

    return {
        "reason_type": reason_type,
        "monitorability": monitorability,
        "decomposition_confidence": to_float(raw_output.get("decomposition_confidence")),
        "claims": claims[:5],
    }
