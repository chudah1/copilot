"""Qualitative ``news_watch`` signals: evaluate incoming news/filings against a
user's natural-language watch condition.

A news_watch signal stores ``{watch_for, direction}`` — e.g. "AMD lands a major
data-center design win" / "threatens". This module decides which incoming
news/8-K candidates satisfy which watch conditions, in two stages:

  1. a cheap EMBEDDING pre-filter (only consider semantically close pairs), then
  2. an LLM JUDGE on the close pairs ("does this news actually satisfy the
     condition?") that returns a severity.

Both stages are injected into ``match_news_watches`` so the orchestration is
pure and unit-testable; the real embedding/judge implementations live here too
and degrade gracefully (no key → no qualitative firing, never a crash).
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from app.config import settings
from app.services.ai_utils import strip_code_fences
from app.services.embeddings import embed_text_map
from app.services.matching_session import current_session
from app.services.model_usage import measured_call

logger = logging.getLogger(__name__)

# Candidate event types that carry news/filing prose worth matching.
NEWS_LIKE_EVENT_TYPES = {
    "news_or_earnings_candidate",
    "product_ramp_update",
    "contract_renewal_update",
    "funding_condition_update",
    "margin_pressure_update",
    "customer_capex_signal",
    "gemini_news",
    "news_keyword_match",
    "edgar_8k",
    "earnings_call_transcript",
}

# Cosine similarity floor for the embedding pre-filter (unit vectors → dot = cos).
# We do not use one flat threshold:
# - structured filing text can clear a slightly lower bar because it is rarer
#   and more information-dense;
# - noisy keyword/news candidates need a stricter bar so they do not fan out
#   into unnecessary judge calls.
DEFAULT_SIMILARITY_THRESHOLD = 0.45
EVENT_TYPE_SIMILARITY_THRESHOLDS = {
    "edgar_8k": 0.38,
    "news_or_earnings_candidate": 0.45,
    "product_ramp_update": 0.40,
    "contract_renewal_update": 0.40,
    "funding_condition_update": 0.40,
    "margin_pressure_update": 0.42,
    "customer_capex_signal": 0.40,
    "gemini_news": 0.50,
    "news_keyword_match": 0.58,
    "earnings_call_transcript": 0.15,
}
# Hard cap on judge LLM calls per thesis per run, so a busy news day can't fan
# out into an unbounded number of paid calls.
MAX_JUDGE_CALLS = 25
_QUERY_REPLACEMENTS: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (re.compile(r"\bdeployment\b", re.I), ("rollout", "ramp", "shipments")),
    (re.compile(r"\brollout\b", re.I), ("deployment", "ramp", "availability")),
    (re.compile(r"\bramp\b", re.I), ("deployment", "rollout", "production")),
    (re.compile(r"\bshipments?\b", re.I), ("deployment", "ramp", "availability")),
    (re.compile(r"\blaunch\b", re.I), ("release", "rollout", "availability")),
    (re.compile(r"\bdemand\b", re.I), ("orders", "adoption", "bookings")),
    (re.compile(r"\bcapex\b", re.I), ("capital spending", "infrastructure spending")),
    (re.compile(r"\bmargin\b", re.I), ("profitability", "pricing")),
)
_QUERY_SUFFIX_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(commentary|news flow|news|trends|trend|reports|report|updates|update)\b$", re.I),
    re.compile(r"\b(guidance changes|guidance change)\b$", re.I),
)


@dataclass
class NewsWatch:
    signal_id: str | None
    claim_id: str | None
    watch_for: str
    direction: str  # "threatens" | "supports"
    label: str | None = None


@dataclass
class NewsWatchVerdict:
    matches: bool
    severity: str  # info | warning | thesis_breaking
    reason: str


def expand_watch_queries(watch_for: str) -> list[str]:
    """Expand a qualitative watch into a small, conservative query bundle."""
    base = (watch_for or "").strip()
    if not base:
        return []
    variants: list[str] = []

    def _add_variant(value: str) -> None:
        candidate = re.sub(r"\s+", " ", value).strip(" ,.-")
        if candidate and candidate not in variants:
            variants.append(candidate)

    def _trim_suffix(value: str) -> str:
        trimmed = value
        for pattern in _QUERY_SUFFIX_PATTERNS:
            trimmed = pattern.sub("", trimmed).strip(" ,.-")
        return trimmed

    _add_variant(base)
    _add_variant(_trim_suffix(base))

    words = base.split()
    if words and re.fullmatch(r"[A-Z0-9._-]{1,5}", words[0]):
        without_prefix = " ".join(words[1:])
        _add_variant(without_prefix)
        _add_variant(_trim_suffix(without_prefix))

    seed_variants = list(variants)
    for seed in seed_variants:
        lowered = seed.lower()
        for pattern, replacements in _QUERY_REPLACEMENTS:
            if not pattern.search(lowered):
                continue
            for replacement in replacements:
                _add_variant(pattern.sub(replacement, seed))
    return variants[:6]


def candidate_text(candidate: dict[str, Any]) -> str:
    """The prose to match a candidate against — headline + summary if present."""
    evidence = candidate.get("evidence") or {}
    if candidate.get("event_type") == "earnings_call_transcript":
        highlights = evidence.get("highlights")
        if isinstance(highlights, list) and highlights:
            first = str(highlights[0]).strip()
            topic_context = (evidence.get("topic_context") or "").strip()
            if first:
                if topic_context:
                    return f"{first}. Topic context: {topic_context}".strip(". ").strip()
                return first
        excerpt = (evidence.get("excerpt") or "").strip()
        if excerpt:
            return excerpt
    headline = (evidence.get("headline") or "").strip()
    summary = (evidence.get("summary") or evidence.get("description") or "").strip()
    topic_context = (evidence.get("topic_context") or "").strip()
    if headline or summary or topic_context:
        base = f"{headline}. {summary}".strip(". ").strip()
        if topic_context:
            return f"{base}. Topic context: {topic_context}".strip(". ").strip()
        return base
    return (candidate.get("description") or "").strip()


def _word_overlap_similarity(a: str, b: str) -> float:
    """Cheap fallback similarity when embeddings are unavailable."""
    wa = {w for w in _norm_words(a)}
    wb = {w for w in _norm_words(b)}
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def _norm_words(text: str) -> list[str]:
    import re

    return [w for w in re.findall(r"\w{3,}", text.lower())]


def _direct_topic_match(text: str, query: str) -> bool:
    text_lower = text.lower()
    query_lower = query.lower().strip()
    if not query_lower:
        return False
    if query_lower in text_lower:
        return True
    terms = [term for term in _norm_words(query_lower) if len(term) >= 5]
    if not terms:
        return False
    hits = sum(1 for term in terms if term in text_lower)
    return hits >= min(2, len(terms))


async def build_embedding_similarity(texts: list[str]) -> Callable[[str, str], float]:
    """Pre-embed ``texts`` once and return a sync ``similarity(a, b)``.

    Uses OpenAI embeddings (unit vectors → dot product is cosine). On any failure
    or missing key, falls back to word-overlap similarity so the pre-filter still
    works (the LLM judge is the precision gate anyway).
    """
    unique = sorted({t for t in texts if t and t.strip()})
    if not unique or not settings.openai_api_key:
        return _word_overlap_similarity

    session = current_session.get()
    vecs = session.vectors if session else {}
    missing = [text for text in unique if text not in vecs]
    if missing:
        vecs.update(await embed_text_map(missing))
    if not vecs:
        logger.warning("news_watch embedding failed, falling back to word overlap")
        return _word_overlap_similarity

    def _similarity(a: str, b: str) -> float:
        va, vb = vecs.get(a), vecs.get(b)
        if va is None or vb is None:
            return _word_overlap_similarity(a, b)
        return sum(x * y for x, y in zip(va, vb))

    return _similarity


_JUDGE_SYSTEM = """You decide whether a news item satisfies a specific condition an investor is watching for.
Lead with the conclusion. Name the exact company, metric, customer, competitor, or event.
Name the exact difference instead of writing "this suggests", "supports the thesis", "weakens the case", "the story", or "a pillar".

The investor is watching for a discrete, recognisable event. Be strict: only say it matches if the news clearly reports that the specific event has actually occurred (or is officially confirmed) — not merely that it is related, rumoured, or could happen.

Important disqualifiers:
- If the article says the event was denied, did NOT happen, was only rumoured, was speculative, is merely being considered, is in talks, could happen, may happen, or lacks official confirmation, then matches=false.
- Pay close attention to negation and inversion. "denies partnership", "rules out acquisition", "no formal agreement", and "rumors of a ban" are NOT matches for the positive event.
- Related context is not enough. The article must report the watched event itself, not just discuss the same topic.
- An analyst's forecast of a business result is not the reported result. State who made the forecast and what has not yet been reported.

Output valid JSON: {"matches": true|false, "severity": "info|warning|thesis_breaking", "reason": "one short sentence"}
- matches=false → severity "info", reason states what the article reports and the exact missing fact. Example: "The companies are in talks; no customer contract has been signed."
- matches=true → severity is "thesis_breaking" if the event clearly and fully occurred, "warning" if it is occurring/partial/early. Never "info" when matches=true.
Output ONLY valid JSON."""

_JUDGE_USER = """Condition the investor is watching for ({direction}): "{watch_for}"

News item:
{evidence_text}"""


async def judge_news_watch(evidence_text: str, watch_for: str, direction: str) -> NewsWatchVerdict:
    """LLM judge: does this news satisfy the watch condition? Conservative — with
    no API key it returns no-match (qualitative signals simply don't fire rather
    than guess)."""
    prompt = _JUDGE_USER.format(direction=direction, watch_for=watch_for, evidence_text=evidence_text)

    openai_failed = False
    if settings.openai_api_key:
        try:
            from openai import AsyncOpenAI

            client = AsyncOpenAI(api_key=settings.openai_api_key)
            call = client.chat.completions.create(
                model=settings.openai_fast_model,
                max_completion_tokens=512,
                messages=[
                    {"role": "system", "content": _JUDGE_SYSTEM},
                    {"role": "user", "content": prompt},
                ],
                extra_body={"reasoning_effort": "low"},
                timeout=30.0,
            )
            resp = await measured_call("openai", "news_watch", settings.openai_fast_model, call)
            text = (resp.choices[0].message.content or "").strip()
            data = json.loads(strip_code_fences(text))
            if not isinstance(data.get("matches"), bool):
                raise ValueError("Missing news watch verdict")
            matches = data["matches"]
            severity = data.get("severity")
            if severity not in {"info", "warning", "thesis_breaking"}:
                severity = "warning" if matches else "info"
            if matches and severity == "info":
                severity = "warning"
            return NewsWatchVerdict(matches=matches, severity=severity, reason=str(data.get("reason") or ""))
        except Exception as exc:
            openai_failed = True
            logger.warning("OpenAI news_watch judge failed (%s)", type(exc).__name__)

    if settings.anthropic_api_key:
        try:
            import anthropic

            client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
            call = client.messages.create(
                model=settings.anthropic_model,
                max_tokens=256,
                system=_JUDGE_SYSTEM,
                messages=[{"role": "user", "content": prompt}],
                timeout=30.0,
            )
            resp = await measured_call("anthropic", "news_watch", settings.anthropic_model, call)
            data = json.loads(strip_code_fences(resp.content[0].text.strip()))
            if not isinstance(data.get("matches"), bool):
                raise ValueError("Missing news watch verdict")
            matches = data["matches"]
            severity = data.get("severity")
            if severity not in {"info", "warning", "thesis_breaking"}:
                severity = "warning" if matches else "info"
            if matches and severity == "info":
                severity = "warning"
            if openai_failed:
                logger.info("Anthropic news_watch fallback succeeded")
            return NewsWatchVerdict(matches=matches, severity=severity, reason=str(data.get("reason") or ""))
        except Exception as exc:
            logger.error("Anthropic news_watch judge failed (%s)", type(exc).__name__)

    return NewsWatchVerdict(matches=False, severity="info", reason="judge unavailable")


SimilarityFn = Callable[[str, str], float]
JudgeFn = Callable[[str, str, str], Awaitable[NewsWatchVerdict]]


def similarity_threshold_for_candidate(
    candidate: dict[str, Any],
    *,
    threshold: float | None = None,
) -> float:
    """Return the cosine floor for this candidate.

    A custom threshold overrides the adaptive mapping and is used verbatim.
    """
    if threshold is not None:
        return threshold
    return EVENT_TYPE_SIMILARITY_THRESHOLDS.get(
        str(candidate.get("event_type") or ""),
        DEFAULT_SIMILARITY_THRESHOLD,
    )


async def match_news_watches(
    candidates: list[dict[str, Any]],
    watches: list[NewsWatch],
    *,
    similarity: SimilarityFn,
    judge: JudgeFn,
    threshold: float | None = None,
) -> dict[int, tuple[NewsWatch, str, str]]:
    """Tag news/filing candidates that satisfy a watch condition.

    For each news-like candidate, find the most similar watch (>= threshold), ask
    the judge to confirm, and on a confirmed match link the candidate to that
    signal (so it fires with attribution + cooldown). Returns a map of
    ``id(candidate) -> (watch, severity, reason)`` for confirmed matches; the
    caller uses the judge's severity directly instead of re-classifying.
    """
    matched: dict[int, tuple[NewsWatch, str, str]] = {}
    if not watches or not candidates:
        return matched

    judge_calls = 0
    for candidate in candidates:
        if candidate.get("event_type") not in NEWS_LIKE_EVENT_TYPES:
            continue
        evidence = candidate.get("evidence") or {}
        if evidence.get("signal_id"):
            continue  # already linked to a specific signal — leave it
        text = candidate_text(candidate)
        if not text:
            continue
        candidate_threshold = similarity_threshold_for_candidate(candidate, threshold=threshold)

        best: tuple[float, NewsWatch] | None = None
        for watch in watches:
            watch_queries = expand_watch_queries(watch.watch_for) or [watch.watch_for]
            sim = max(similarity(text, query) for query in watch_queries)
            if candidate.get("event_type") == "earnings_call_transcript" and sim < candidate_threshold:
                if any(_direct_topic_match(text, query) for query in watch_queries):
                    sim = candidate_threshold
            if sim >= candidate_threshold and (best is None or sim > best[0]):
                best = (sim, watch)
        if best is None:
            continue

        if judge_calls >= MAX_JUDGE_CALLS:
            break
        judge_calls += 1
        watch = best[1]
        verdict = await judge(text, watch.watch_for, watch.direction)
        if not verdict.matches:
            continue

        # Two safety caps:
        #  - a "supports" watch firing is good news, not a threat → "info";
        #  - a "threatens" qualitative match is fuzzy (one embedding + one LLM
        #    judge), so cap it at "warning". We never let a single judge call
        #    declare "thesis_breaking" and auto-flip the thesis to needs_review;
        #    the user reviews it instead.
        if watch.direction == "supports":
            severity = "info"
        else:
            severity = "warning" if verdict.severity == "thesis_breaking" else verdict.severity

        evidence = candidate.setdefault("evidence", {})
        if watch.signal_id:
            evidence["signal_id"] = str(watch.signal_id)
        if watch.claim_id:
            evidence["claim_id"] = str(watch.claim_id)
        evidence["news_watch_direction"] = watch.direction
        matched[id(candidate)] = (watch, severity, verdict.reason)

    return matched
