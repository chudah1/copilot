"""Decide what the cited evidence proves, before and after any independent read."""
import asyncio
from dataclasses import dataclass, replace
from decimal import Decimal
import logging
import re

from app.services.ai_utils import strip_code_fences
from app.services.currencies import CURRENCIES, currency_prefix
from app.services.alert_measurements import extract_measurement
from app.services.calculation_contract import Contract, prepare_contract
from app.services.calculation_decision import ConditionNotMet
from app.services.calculation_engine import Plan
from app.services.calculation_grounding import bind_shared_rates, planned_measurement, verify_plan
from app.services.calculation_rules import condition_references, load_rules, references
from app.services.condition_verification import Verification, _QUANTITY, verify_condition
from app.services.financial_report import needs_report
from app.services.monitoring_pressure import pressure_observation, unsupported_relative_change
from app.services.numerical_audit import NumericalAudit, prepare_audit
from app.services.plan_identity import needs_reconstruction
from app.services.plan_reconstruction import IndependentCheck, prepare_check
from app.services.qualitative_exit import ExitCheck, ReviewCheck, exit_check, requires_review, review_check
from app.services.semantic_calculation import (
    SemanticRequest, prepare_review, prepare_semantic,
)

logger = logging.getLogger(__name__)


@dataclass
class ClassificationResult:
    severity: str  # info | warning | thesis_breaking
    analysis: str
    # supports | threatens | neutral | "" — separate from severity so a
    # low-severity event that clearly *validates* the thesis (e.g. an earnings
    # call quote confirming a stated pillar) surfaces on the "Held up this
    # week" positive channel instead of vanishing as an info/neutral FYI.
    direction: str = ""
    calculation: dict | None = None


@dataclass(frozen=True)
class Assessment:
    """The safe classification now, and at most one outstanding proof."""

    result: ClassificationResult
    check: IndependentCheck | NumericalAudit | Contract | SemanticRequest | ReviewCheck | ExitCheck | None = None


_SEVERITY_BY_BASIS = {
    "unrelated": "skip", "context": "info", "pressure": "warning", "breach": "thesis_breaking",
}


def _cited(excerpt: object, fields: tuple[str | None, ...]) -> bool:
    """Check provenance, not entailment. Never ground a breach in the model's own summary."""
    if not isinstance(excerpt, str) or not excerpt.strip():
        return False
    quote = " ".join(excerpt.casefold().split()).rstrip(".!?")
    if len(re.findall(r"\w+", quote)) < 2:
        return False
    # Don't accept partial numbers, a negated fragment, or a threshold
    # stripped of its required duration. Allow adjacent complete sentences.
    pattern = re.compile(rf"(?:^|(?<=[.!?]) ){re.escape(quote)}(?:[.!?](?= |$)|$)")
    return any(pattern.search(" ".join(field.casefold().split())) for field in fields if field)


_PERCENT = re.compile(r"(?<![\d.])([+-]?\d+(?:\.\d+)?)\s*%")
_OBSERVATION_COUNT = re.compile(
    r"\b(?:consecutive|straight|successive|repeated|sustained|single|even once|immediately|"
    r"(?:one|two|three|four|\d+)\s+(?:quarters?|years?|months?|periods?|reports?))\b", re.I,
)


_FIXED_TEST = re.compile(
    r"\b(?:binding|final|deadline|at (?:the )?close|by (?:the )?end|at (?:the )?end|"
    r"one (?:miss|breach|result)|first (?:miss|breach)|once is enough)\b", re.I,
)


def _ordinary_target(condition: str, observation: str, trigger: str, ids: list[str],
                     check: Verification | None) -> bool:
    """A one-off operating miss does not set its own exit policy."""
    if check and check.decisive:
        return False
    if trigger == "decisive" and (_FIXED_TEST.search(condition)
                                  or (check is None and any(key.startswith("break") for key in ids))):
        return False
    if not ids and _OBSERVATION_COUNT.search(condition):  # Legacy, unstructured replies only.
        return False
    return check is not None or bool(_PERCENT.search(condition) and _PERCENT.search(observation))


def _resolve_citation(ids: object, references: dict[str, str]) -> str:
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i in references for i in ids):
        return ""
    selected = " ".join(text for key, text in references.items() if key in ids)
    return selected if len(re.findall(r"\w+", selected)) >= 2 else ""


def _verified_result_text(receipt: dict) -> str:
    """Do not repeat arithmetic from model prose after correcting the proposed plan."""
    def display(raw):
        value = Decimal(raw)
        # Quoted fees can be fractions of a cent. Never display a nonzero
        # receipt as zero, even when the multiplier is very large.
        places = max(4, (9 if receipt.get("basis") else 3) - value.adjusted())
        digits = f"{value:,.{places}f}".rstrip("0").rstrip(".")
        prefix = "about " if value != Decimal(digits.replace(",", "")) else ""
        unit = receipt["unit"]
        suffix = " " + receipt["unit_label"] if receipt.get("unit_label") else ""
        if unit in CURRENCIES:
            basis = receipt.get("basis")
            money = currency_prefix(unit)
            return prefix + money + digits + (f" per {money}{basis:,}" if basis else suffix)
        return prefix + digits + {"%": "%", "points": " percentage points"}.get(unit, suffix)

    results = [display(v) for v in receipt["results"]]
    op = receipt["plan"]["steps"][-1]["operation"]
    label = {"rolling_average": "average", "rolling_sum": "total"}.get(op, "result")
    summary = (f"The {label} was {results[0]}." if len(results) == 1
               else f"The results were {', '.join(results[:-1])} and {results[-1]}.")
    return f'{summary} Your condition: {receipt["condition"]}'


def _breach(receipt: dict) -> ClassificationResult:
    return ClassificationResult("thesis_breaking", _verified_result_text(receipt), "threatens", receipt)


_COMPARISON = re.compile(
    r"\b(?:above|below|under|over|exceed\w*|cross\w*|threshold|limit|breach\w*|"
    r"floor|ceiling|shortfall|fell short|clear(?:ed|s)?|at (?:least|most))\b|[<>]", re.I,
)


def _claims_result(analysis: str, event: str) -> bool:
    """Discard uncited numbers and comparisons, not independent observations."""
    if _COMPARISON.search(analysis):
        return True
    amounts = {m[0].strip() for m in _QUANTITY.finditer(event.lower())}
    return any(m[0].strip() not in amounts for m in _QUANTITY.finditer(analysis.lower()))


def _attention(data: dict, context: dict, result: ClassificationResult) -> Assessment:
    """A review cue can raise attention. Only an explicit exit can raise urgency."""
    event = context.get("event", "")
    conditions = context.get("conditions", ())
    # A proposed exit can lack a date, scope or measurements. Don't show a
    # calculated breach in the warning if the verifier can't even start.
    if (event and data.get("trigger") == "decisive" and _QUANTITY.search(result.analysis.lower())
            and _claims_result(result.analysis, event)):
        result = replace(result, analysis=event, direction="neutral" if result.severity == "info" else result.direction)
    if data.get("measurement") is not None or data.get("plan") is not None:
        return Assessment(result)
    if data.get("trigger") == "review":
        if result.severity == "info":
            return Assessment(result, review_check(data, context))
        if (not data.get("observation_ids") and unsupported_relative_change(result.analysis, event, conditions)):
            direct = data.get("scope") == "direct" and data.get("stage") == "completed"
            return Assessment(ClassificationResult("info", event, "neutral"), prepare_review(context) if direct else None)
        return Assessment(result)
    # A classifier may have missed a formula altogether. Both readers must
    # still work from the written exit and the actual report.
    request = prepare_contract(data, context)
    if request and result.analysis != event and _claims_result(result.analysis, event):
        result = replace(result, analysis=event, direction="neutral" if result.severity == "info" else result.direction)
    return Assessment(result, request)


def assess(data: dict, context: dict) -> Assessment:
    """Resolve citations first. A plan is a suggestion, never evidence."""
    conditions, event = context.get("conditions", ()), context.get("event", "")
    severity = _SEVERITY_BY_BASIS.get(data["basis"]) if "basis" in data else data.get("severity")
    analysis = data.get("analysis")
    if severity not in {"skip", "info", "warning", "thesis_breaking"} or not isinstance(analysis, str):
        raise ValueError("Invalid classification payload")
    direction = data.get("direction")
    if direction not in {"supports", "threatens", "neutral"}:
        direction = ""
    scope, stage = data.get("scope"), data.get("stage")
    if scope == "unrelated" or severity == "skip":
        return Assessment(ClassificationResult("skip", "", "neutral"))
    direct = scope == "direct" and stage == "completed"
    neutral = Assessment(ClassificationResult("info", "", "neutral"))
    if severity in {"warning", "thesis_breaking"} and (
        direction in {"neutral", ""} or scope == "peer_results"
        or (stage == "none" and (direction != "supports" or severity == "thesis_breaking"))
    ):
        return neutral
    if severity != "thesis_breaking":
        if direct and data.get("basis") == "context" and direction in {"supports", "threatens"}:
            if movement := pressure_observation(conditions, event):
                return Assessment(ClassificationResult(
                    "warning", f"{movement} The result moved closer to your limit without crossing it.", "threatens",
                ))
        return _attention(data, context, ClassificationResult(severity, analysis, direction))

    structured = any(k in data for k in ("condition_ids", "observation_ids", "trigger", "measurement", "plan"))
    written, report = condition_references(conditions), references(fact=event)
    if structured:
        trigger = data.get("trigger")
        condition = _resolve_citation(data.get("condition_ids"), written)
        observation = _resolve_citation(data.get("observation_ids"), report)
        if not condition or not observation or trigger not in ("decisive", "target", "review"):
            return neutral
    else:
        trigger = "target"
        condition, observation = data.get("condition"), data.get("observation")
        if not _cited(condition, conditions) or not _cited(observation, (event,)):
            return neutral
    if (scope not in ("direct", "competitive_move", "industry_proxy")
            or stage not in ("completed", "precursor", "pending", "incomplete", "indirect")):
        return neutral

    warning = ClassificationResult("warning", observation, direction)
    if not direct or trigger == "review" or direction != "threatens":
        return Assessment(warning)
    if not structured:
        if needs_report(references(fact=observation), {"break": condition}) or _ordinary_target(
                condition, observation, trigger, [], None):
            return Assessment(warning)
        return Assessment(ClassificationResult(severity, analysis, direction))

    return _assess_exit(data, context, warning, written, report, condition)


def _assess_exit(data: dict, context: dict, warning: ClassificationResult, written: dict, report: dict,
                 condition: str) -> Assessment:
    """Only a completed, direct, adverse report with real citations reaches here."""
    conditions, event = context.get("conditions", ()), context.get("event", "")
    trigger = data["trigger"]
    facts = {k: v for k, v in report.items() if k in data["observation_ids"]}
    cited = {k: v for k, v in written.items() if k in data["condition_ids"]}
    raw = data.get("measurement")
    proposed = data.get("plan") is not None
    numeric = proposed or raw is not None or re.search(r"\d", condition + warning.analysis)
    table = needs_report(report, written) if numeric else needs_report(facts, cited)
    if table and not proposed:
        return Assessment(warning, prepare_semantic(data, context))
    compiled = load_rules(conditions, context.get("calculation_rules"))
    plan = extracted = None
    if proposed:
        if not isinstance(raw, dict) or trigger != "decisive":
            return Assessment(warning)
        try:
            plan = Plan.model_validate(data["plan"])
        except ValueError:
            pass  # The original source IDs can still stand on their own.
    if raw is not None and not table:
        try:
            measurement = planned_measurement(raw, plan, cited)
            extracted = extract_measurement(measurement, facts=facts, conditions=cited)
            if plan:
                extracted = bind_shared_rates(extracted, plan, cited, facts)
        except ValueError:
            extracted = None
    check = None
    if extracted is not None or raw is None:
        check = verify_condition(
            references=written, cited=data["condition_ids"], facts=list(facts.values()), extracted=extracted,
            trigger=trigger, issuer_names=(context.get("ticker"), context.get("company_name")), compiled=compiled,
        )
        if check and check.status == "contradicted":
            return Assessment(warning)

    if plan and not table:
        try:
            receipt = verify_plan(plan, extracted or raw, facts=facts, compiled=compiled, conditions=cited)
            return Assessment(_breach(receipt))
        except ConditionNotMet:
            return Assessment(warning)
        except ValueError:
            pass  # No deterministic proof. Only the original sources can establish one.
    if plan and (table or needs_reconstruction(plan)):
        try:
            proof = prepare_check(plan, raw, conditions=written, cited=cited, facts=report, observed=facts)
            return Assessment(warning, proof)
        except ConditionNotMet:
            return Assessment(warning)
        except ValueError:
            pass
    if plan:
        try:
            audit = prepare_audit(data, context, plan, written, report)
        except (ValueError, ArithmeticError, KeyError, TypeError):
            return Assessment(warning)
        if audit:
            return Assessment(warning, audit)
    if table:
        return Assessment(warning, prepare_semantic(data, context))
    if (proposed or (raw is not None and extracted is None) or (check and check.blocks_breach)
            or (check is None and requires_review(cited, event))
            or _ordinary_target(condition, warning.analysis, trigger, data["condition_ids"], check)):
        # Select one representation before asking anyone. A rejection or
        # disagreement never dispatches a different reader.
        request = prepare_contract(data, context) or prepare_semantic(data, context)
        return Assessment(warning, request)

    if cue := exit_check(data, context):
        return Assessment(replace(warning, analysis=event), cue if cue.prompt else None)
    return Assessment(ClassificationResult("thesis_breaking", data["analysis"], "threatens"))


async def verify(data: dict, context: dict, read) -> ClassificationResult:
    """One independent check, one decision. A failed read cannot promote an alert."""
    assessment = assess(data, context)
    fallback, check = assessment.result, assessment.check
    if check is None:
        return fallback

    async def ask(name):
        return strip_code_fences(await read(check.prompt, name=name))

    try:
        timeout = 15 if isinstance(check, (ExitCheck, ReviewCheck)) else 45 if isinstance(check, SemanticRequest) else 25
        async with asyncio.timeout(timeout):
            if isinstance(check, ExitCheck):
                if check.confirmed(await ask("confirm_exit")):
                    return ClassificationResult("thesis_breaking", data["analysis"], "threatens")
                return fallback
            if isinstance(check, ReviewCheck):
                return (ClassificationResult("warning", context["event"], "threatens")
                        if check.confirmed(await ask("confirm_review_cue")) else fallback)
            if isinstance(check, IndependentCheck):
                receipt = check.confirm(await ask("calculation_reconstruction"))
            elif isinstance(check, NumericalAudit):
                receipt = check.confirm(await ask("numerical_audit"))
            elif isinstance(check, Contract):
                reads = await asyncio.gather(ask("calculation_compile"), ask("calculation_audit"))
                receipt = check.confirm(*reads)
            else:
                proof = check.calculate(check.extract(await ask("semantic_extract")))
                if proof is None:
                    return fallback
                receipt = check.confirm(proof, await ask("semantic_audit"))
                if check.review:
                    return ClassificationResult("warning", _verified_result_text(receipt), "threatens")
            return _breach(receipt) if receipt else fallback
    except Exception as exc:
        logger.info("Unconfirmed %s: %s", type(check).__name__, type(exc).__name__)
        return fallback
