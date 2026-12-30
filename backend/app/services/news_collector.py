"""Gemini Flash company news and independent Yahoo Finance headline search.

Step 1: call Gemini with Google Search grounding and ask for unstructured
        markdown. Grounding mode reliably triggers searches but fights JSON.
Step 2: pass the raw markdown to a second call with response_schema enforced.
        Structured-output mode guarantees schema compliance but has no search.

Optional diagnostics distinguish a skipped search, an empty result and a
partial response. Total failures raise a safe error for the monitoring gap.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
import re
from typing import Any

import httpx
from pydantic import BaseModel, Field

from app.config import settings
from app.services.macro_series import DRIVER_NEWS, mentions_series, series_for_signal
from app.services.model_usage import measured_call
from app.services.news_watch import expand_watch_queries
from app.services.reasoning.simple_cache import TTLCache
from app.services.text_cleaning import clean_text
from app.services.trading212 import canonical_ticker

logger = logging.getLogger(__name__)

# URL liveness gate: Gemini composes item URLs as text, so it can invent links
# (and whole articles). Dead statuses that prove the article doesn't exist at
# that address; bot-blocks/paywalls (401/403/429/…) pass — the page exists,
# it just refuses robots.
_URL_CHECK_TIMEOUT = 6.0
_URL_CHECK_CONCURRENCY = 8
_URL_DEAD_STATUSES = frozenset({404, 410})


async def filter_live_url_candidates(
    candidates: list[dict[str, Any]],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    diagnostics: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Deterministic gate: a gemini_news item only becomes evidence if its
    source URL resolves. Invented links (fake domain -> connect error, fake
    path -> 404) and URL-less items are dropped; redirects are followed and
    the final URL stored so expiring redirect links don't go stale later."""
    if not candidates:
        return []

    semaphore = asyncio.Semaphore(_URL_CHECK_CONCURRENCY)
    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=_URL_CHECK_TIMEOUT,
        transport=transport,
        headers={"User-Agent": settings.edgar_user_agent},
    ) as client:

        async def check(candidate: dict[str, Any]) -> dict[str, Any] | None:
            evidence = candidate.get("evidence") or {}
            url = evidence.get("url")
            if not url:
                logger.warning("Dropped news item without a source URL")
                return None
            try:
                async with semaphore:
                    response = await client.head(url)
                if response.is_server_error:
                    response.raise_for_status()
            except (httpx.HTTPError, httpx.InvalidURL) as exc:
                if diagnostics is not None:
                    diagnostics["url_check_failures"] = diagnostics.get("url_check_failures", 0) + 1
                logger.warning(
                    "DROPPED gemini_news item, source URL unreachable (%s)",
                    type(exc).__name__,
                )
                return None
            if response.status_code in _URL_DEAD_STATUSES:
                logger.warning("Dropped news item, source URL returned %d", response.status_code)
                return None
            final_url = str(response.url)
            if final_url != url:
                evidence["url"] = final_url
                # Recompute the article id from the *final* URL. Gemini reaches
                # the same article through a fresh grounding-redirect URL every
                # run, so an id derived from the raw URL churns per pass and
                # story anchors never match across runs.
                evidence["article_id"] = hashlib.sha256(
                    f"{evidence.get('headline') or ''}{final_url}".encode()
                ).hexdigest()[:16]
            return candidate

        results = await asyncio.gather(*(check(candidate) for candidate in candidates))

    # Re-dedupe by final URL: two redirect URLs in one pass can resolve to the
    # same article.
    survivors: list[dict[str, Any]] = []
    seen_final_urls: set[str] = set()
    for candidate in results:
        if candidate is None:
            continue
        final_key = str((candidate.get("evidence") or {}).get("url") or "").strip().lower()
        if final_key and final_key in seen_final_urls:
            logger.info("Merged duplicate news item by destination URL")
            continue
        if final_key:
            seen_final_urls.add(final_key)
        survivors.append(candidate)
    return survivors

MAX_SIGNALS = 12
_GEMINI_MODEL = "gemini-2.5-flash"
_MAX_FOCUSED_SIGNAL_SEARCHES = 3
_ROUNDUP_NOISE_PATTERNS: tuple[str, ...] = (
    "stocks to buy",
    "stocks to watch",
    "stock is up today",
    "stock is down today",
    "next nvidia",
    "top stocks",
    "best stocks",
    "market recap",
    "weekly roundup",
    "roundup",
    "wallstreetbets",
    "buzzing about",
)
_LOW_RELEVANCE_VALUES = {"low"}
_FOCUSED_SIGNAL_HINTS: tuple[str, ...] = (
    "commentary",
    "guidance",
    "share",
    "renewal",
    "deployment",
    "ramp",
    "demand",
    "adoption",
    "funding",
    "margin",
    "capex",
    "backlog",
    "underwriting",
    "delinquency",
    "payoff",
    "customer",
)
_COMPANY_SUFFIX_TOKENS = {
    "inc",
    "incorporated",
    "corp",
    "corporation",
    "co",
    "company",
    "plc",
    "llc",
    "ltd",
    "limited",
    "holdings",
    "group",
}


class _NewsArticle(BaseModel):
    headline: str = Field(description="Exact article headline")
    url: str = Field(description="Full destination URL")
    date: str = Field(description="Publication date as YYYY-MM-DD")
    summary: str = Field(description="1-2 sentence summary of what happened")
    relevant_signals: list[str] = Field(description="Signal labels from the provided list that this article matches")
    relevance: str = Field(description="One of: high, medium, low")


class _NewsResponse(BaseModel):
    articles: list[_NewsArticle]


def _parse_news_response_tolerant(text: str, *, diagnostics: dict[str, Any] | None = None) -> list[dict]:
    """Parse a Gemini news-extraction response, salvaging complete articles
    when the response is truncated mid-string.

    Strict structured output via response_schema usually returns valid JSON,
    but occasional token-limit-induced truncations leave an unterminated
    string somewhere in the payload. Letting json.loads raise discards every
    article in the batch (including all the complete ones before the cut)
    and writes a monitoring_gap — silently breaking monitoring for the
    thesis on what should be a recoverable hiccup.

    Strategy: try strict parse first; on failure, scan to the last complete
    article object boundary and parse only that prefix.
    """
    text = (text or "").strip()
    incomplete = False
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        incomplete = True
        parsed = _salvage_truncated_articles(text)
    items = parsed.get("articles") if isinstance(parsed, dict) else parsed
    if not isinstance(items, list):
        incomplete, items = True, []
    articles = [item for item in items if isinstance(item, dict) and item.get("headline")]
    if diagnostics is not None and (incomplete or len(articles) != len(items)):
        diagnostics["incomplete_extraction"] = True
    return articles


def _salvage_truncated_articles(text: str) -> dict:
    """Best-effort recovery: find the `articles` array, walk through complete
    object boundaries (respecting JSON string escaping), and parse the prefix
    that ends at the last fully-closed article."""
    marker_idx = text.find('"articles"')
    array_start = text.find("[", marker_idx) if marker_idx != -1 else text.find("[")
    if array_start == -1:
        return {"articles": []}

    depth = 0
    in_string = False
    escape = False
    last_complete_end = -1
    for pos in range(array_start + 1, len(text)):
        ch = text[pos]
        if escape:
            escape = False
            continue
        if in_string:
            if ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                last_complete_end = pos

    if last_complete_end == -1:
        return {"articles": []}

    salvaged = text[array_start : last_complete_end + 1] + "]"
    try:
        items = json.loads(salvaged)
    except json.JSONDecodeError:
        return {"articles": []}
    return {"articles": items if isinstance(items, list) else []}


def _normalise_signal_search_inputs(signal_inputs: list[Any]) -> list[dict[str, str]]:
    descriptors: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in signal_inputs[:MAX_SIGNALS]:
        if isinstance(item, dict):
            label = str(item.get("label") or "").strip()
            claim_text = str(item.get("claim_text") or "").strip()
            rationale = str(item.get("rationale") or "").strip()
        else:
            label = str(item or "").strip()
            claim_text = ""
            rationale = ""
        if not label:
            continue
        normalized = label.lower()
        if normalized in seen:
            continue
        seen.add(normalized)
        descriptors.append(
            {
                "label": label,
                "claim_text": claim_text,
                "rationale": rationale,
            }
        )
    return descriptors


def _signal_search_bullets(signal_inputs: list[Any]) -> str:
    lines: list[str] = []
    for descriptor in _normalise_signal_search_inputs(signal_inputs):
        label = descriptor["label"]
        variants = expand_watch_queries(label)
        details: list[str] = []
        if descriptor["claim_text"]:
            details.append(f"claim: {descriptor['claim_text']}")
        if descriptor["rationale"]:
            details.append(f"why it matters: {descriptor['rationale']}")
        if len(variants) > 1:
            details.append(f"alternate phrasings: {', '.join(variants[1:4])}")
        if details:
            lines.append(f"- {label} | {' | '.join(details)}")
        else:
            lines.append(f"- {label}")
    return "\n".join(lines)


def _focused_signal_score(descriptor: dict[str, str]) -> tuple[int, int, int]:
    label = descriptor["label"]
    lowered = f"{label} {descriptor.get('claim_text', '')} {descriptor.get('rationale', '')}".lower()
    keyword_hits = sum(1 for hint in _FOCUSED_SIGNAL_HINTS if hint in lowered)
    word_count = len(label.split())
    context_words = len(descriptor.get("claim_text", "").split()) + len(descriptor.get("rationale", "").split())
    return keyword_hits, context_words, word_count


def _select_focused_signal_labels(signal_inputs: list[Any]) -> list[dict[str, str]]:
    cleaned = _normalise_signal_search_inputs(signal_inputs)
    ranked = sorted(
        cleaned,
        key=lambda descriptor: (
            _focused_signal_score(descriptor),
            len(expand_watch_queries(descriptor["label"])),
            len(descriptor["label"]),
        ),
        reverse=True,
    )
    return ranked[:_MAX_FOCUSED_SIGNAL_SEARCHES]


def _focused_signal_prompt(
    *,
    ticker: str,
    name: str,
    signal: dict[str, str],
    since_str: str,
    until_str: str,
) -> str:
    signal_label = signal["label"]
    claim_text = signal.get("claim_text", "").strip()
    rationale = signal.get("rationale", "").strip()
    variants = expand_watch_queries(signal_label)
    alternate_text = ""
    if len(variants) > 1:
        alternate_text = f"\nAlternate phrasings to treat as equivalent: {', '.join(variants[1:4])}"
    claim_text_block = f"\nUnderlying claim: {claim_text}" if claim_text else ""
    rationale_block = f"\nWhy this matters: {rationale}" if rationale else ""

    return f"""\
Search for news articles published between {since_str} and {until_str} about {name} (ticker: {ticker}) specifically tied to this investment signal:
- {signal_label}{alternate_text}{claim_text_block}{rationale_block}

Only include articles where {name} or {ticker} is a primary subject.
Prioritize discrete business updates, management commentary, customer announcements, press releases,
earnings-call coverage, or Reuters/Bloomberg-style reporting that directly bears on this signal.
Exclude broad stock roundups, market recaps, "why this stock is up/down today" explainers,
peer-comparison lists, or articles where the company is only mentioned in passing.

For every relevant article write a structured markdown entry with:
- HEADLINE: [exact article title]
- URL: [full destination URL]
- DATE: [YYYY-MM-DD]
- SUMMARY: [1-2 sentence description of what happened]
- SIGNALS: [which of the listed signals this matches]

If no relevant articles exist in that date range, write exactly: No news found.\
"""


def _looks_like_roundup_noise(headline: str, summary: str) -> bool:
    text = f"{headline} {summary}".lower()
    return any(pattern in text for pattern in _ROUNDUP_NOISE_PATTERNS)


def _topic_context_from_relevant_signals(relevant_signals: list[str]) -> tuple[list[str], str]:
    matched_topics: list[str] = []
    for label in relevant_signals[:4]:
        for variant in expand_watch_queries(label)[:2]:
            cleaned = variant.strip()
            if cleaned and cleaned not in matched_topics:
                matched_topics.append(cleaned)
            if len(matched_topics) >= 6:
                return matched_topics, ", ".join(matched_topics)
    return matched_topics, ", ".join(matched_topics)


def _mentions_target_company(
    *,
    headline: str,
    summary: str,
    ticker: str,
    name: str,
) -> bool:
    text = f"{headline} {summary}".lower()
    ticker_lower = ticker.strip().lower()
    if ticker_lower and re.search(rf"(?<![a-z0-9]){re.escape(ticker_lower)}(?![a-z0-9])", text):
        return True

    normalized_name = re.sub(r"[^a-z0-9 ]+", " ", name.lower())
    name_tokens = [token for token in normalized_name.split() if token and token not in _COMPANY_SUFFIX_TOKENS]
    full_name = " ".join(name_tokens).strip()
    if full_name and full_name in text:
        return True
    if len(name_tokens) == 1 and name_tokens[0] in text:
        return True
    return False


async def _run_grounded_search(
    client: Any,
    *,
    prompt: str,
) -> tuple[str, set[str]]:
    from google.genai import types

    call = asyncio.to_thread(
        client.models.generate_content,
        model=_GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.1,
        ),
    )
    search_response = await measured_call("gemini", "news_search", _GEMINI_MODEL, call)

    raw_text = (getattr(search_response, "text", "") or "").strip()
    grounded_urls: set[str] = set()
    try:
        metadata = search_response.candidates[0].grounding_metadata
        if metadata and metadata.grounding_chunks:
            for chunk in metadata.grounding_chunks:
                if chunk.web and chunk.web.uri:
                    grounded_urls.add(chunk.web.uri)
    except (AttributeError, IndexError, TypeError):
        pass
    return raw_text, grounded_urls


async def collect_news_evidence(
    ticker: str,
    name: str,
    signal_inputs: list[Any],
    days_back: int = 7,
    *,
    diagnostics: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Collect evidence and optionally fill kwargs for CoveragePassBuilder.record_source."""
    report = diagnostics if diagnostics is not None else {}
    details: dict[str, Any] = {"status": "not_configured", "attempted": 0, "completed": 0, "failed": 0}
    report.clear()
    report.update(queried=False, details=details)
    if not settings.gemini_api_key:
        return []
    signal_descriptors = _normalise_signal_search_inputs(signal_inputs)
    if not signal_descriptors:
        details["status"] = "no_signals"
        return []

    try:
        from google import genai
        from google.genai import types
    except ImportError:
        logger.warning("google-genai SDK not installed — skipping news collection")
        return []

    signals_text = _signal_search_bullets(signal_descriptors)

    now = datetime.now(timezone.utc)
    since_str = (now - timedelta(days=days_back)).strftime("%B %-d, %Y")
    until_str = now.strftime("%B %-d, %Y")

    broad_search_prompt = f"""\
Search for news articles published between {since_str} and {until_str} about {name} (ticker: {ticker}).

Find articles directly relevant to one or more of these investment signals:
{signals_text}

Only include articles where {name} or {ticker} is a primary subject.
Exclude broad stock roundups, market recaps, "why this stock is up/down today" explainers,
peer-comparison lists, or articles where the company is only mentioned in passing.

For every relevant article write a structured markdown entry with:
- HEADLINE: [exact article title]
- URL: [full destination URL]
- DATE: [YYYY-MM-DD]
- SUMMARY: [1-2 sentence description of what happened]
- SIGNALS: [which of the listed signals this matches]

If no relevant articles exist in that date range, write exactly: No news found.\
"""

    extraction_prompt_template = """\
You are a financial data parser. Extract structured news records from the raw search results below.

Company: __NAME__ (__TICKER__)

Date range: __SINCE__ to __UNTIL__

Investment signals (use exact label text when matching):
__SIGNALS__

Raw search results:
__RAW__

Extract every article that is relevant to at least one listed signal. \
Discard anything outside the stated date range (__SINCE__ to __UNTIL__), unrelated to the signals,
or clearly a roundup / market-recap / "why the stock moved" explainer where the company is not the central subject.\
"""

    try:
        report["queried"] = True
        client = genai.Client(api_key=settings.gemini_api_key)

        # Step 1 — run a broad company search plus a few focused signal searches.
        search_jobs: list[tuple[str, str | None]] = [(broad_search_prompt, None)]
        for signal_descriptor in _select_focused_signal_labels(signal_descriptors):
            signal_label = signal_descriptor["label"]
            search_jobs.append(
                (
                    _focused_signal_prompt(
                        ticker=ticker,
                        name=name,
                        signal=signal_descriptor,
                        since_str=since_str,
                        until_str=until_str,
                    ),
                    signal_label,
                )
            )

        grounded_urls: set[str] = set()
        raw_sections: list[str] = []
        for prompt, signal_label in search_jobs:
            details["attempted"] += 1
            try:
                raw_text, search_grounded_urls = await _run_grounded_search(client, prompt=prompt)
                if not raw_text:
                    raise ValueError("Empty search response")
            except Exception as exc:
                details["failed"] += 1
                logger.warning("Gemini search failed for %s (%s)", ticker, type(exc).__name__)
                if "RESOURCE_EXHAUSTED" in str(exc):
                    details["code"] = "RESOURCE_EXHAUSTED"
                    break  # Further focused searches use the same quota.
                continue
            details["completed"] += 1
            if raw_text.lower().startswith("no news found"):
                continue
            grounded_urls.update(search_grounded_urls)
            section_header = f"SEARCH FOCUS: {signal_label}" if signal_label else "SEARCH FOCUS: broad company search"
            raw_sections.append(f"{section_header}\n{raw_text}")

        if not details["completed"]:
            raise RuntimeError("No searches completed")
        details["status"] = "ok"
        if details["failed"]:
            details["status"] = "partial"
            report["error"] = "Some news searches failed."
        if not raw_sections:
            return []

        # Step 2 — structured extraction, no search
        extraction_prompt = (
            extraction_prompt_template
            .replace("__NAME__", name)
            .replace("__TICKER__", ticker)
            .replace("__SINCE__", since_str)
            .replace("__UNTIL__", until_str)
            .replace("__SIGNALS__", signals_text)
            .replace("__RAW__", "\n\n".join(raw_sections))
        )
        call = asyncio.to_thread(
            client.models.generate_content,
            model=_GEMINI_MODEL,
            contents=extraction_prompt,
            config=types.GenerateContentConfig(
                temperature=0,
                response_mime_type="application/json",
                response_schema=_NewsResponse,
            ),
        )
        extraction_response = await measured_call("gemini", "news_extraction", _GEMINI_MODEL, call)

        extraction_text = (getattr(extraction_response, "text", "") or "").strip()
        items = _parse_news_response_tolerant(extraction_text, diagnostics=details)
        if not items and details.get("incomplete_extraction"):
            raise ValueError("Invalid news extraction response")

        candidates = _to_candidates(items, ticker=ticker, name=name, grounded_urls=grounded_urls)
        candidates = await filter_live_url_candidates(candidates, diagnostics=details)
        if details.get("incomplete_extraction") or details.get("url_check_failures"):
            details["status"] = "partial"
            report["error"] = "Some news results could not be verified."
        logger.info("Gemini news for %s: %d candidates (%s)", ticker, len(candidates), details["status"])
        return candidates

    except Exception as exc:
        details["status"] = "unavailable"
        report["error"] = "News search could not be completed."
        if details.get("code") == "RESOURCE_EXHAUSTED" or "RESOURCE_EXHAUSTED" in str(exc):
            report["error"] += " RESOURCE_EXHAUSTED"
        logger.warning("Gemini news collection failed for %s (%s)", ticker, type(exc).__name__)
        raise RuntimeError(report["error"]) from None


def _to_candidates(
    items: list[dict],
    *,
    ticker: str | None = None,
    name: str | None = None,
    grounded_urls: set[str] | None = None,
) -> list[dict[str, Any]]:
    if grounded_urls is None:
        grounded_urls = set()

    candidates = []
    seen_article_keys: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        headline = clean_text(item.get("headline"))
        if not headline:
            continue
        url = item.get("url") or item.get("source_url") or ""
        summary = clean_text(item.get("summary"))
        if ticker and name and not _mentions_target_company(
            headline=headline,
            summary=summary,
            ticker=ticker,
            name=name,
        ):
            continue
        if _looks_like_roundup_noise(headline, summary):
            continue
        relevant_signals = item.get("relevant_signals")
        if not isinstance(relevant_signals, list):
            relevant_signals = []
        relevant_signals = [signal for signal in relevant_signals if isinstance(signal, str) and signal.strip()]
        if not relevant_signals:
            continue
        relevance = str(item.get("relevance", "medium")).lower().strip() or "medium"
        if relevance in _LOW_RELEVANCE_VALUES:
            continue
        matched_topics, topic_context = _topic_context_from_relevant_signals(relevant_signals)

        article_id = hashlib.sha256(f"{headline}{url}".encode()).hexdigest()[:16]
        dedupe_key = url.strip().lower() or article_id
        if dedupe_key in seen_article_keys:
            continue
        seen_article_keys.add(dedupe_key)

        candidates.append({
            "event_type": "gemini_news",
            "description": f"{headline} — {summary}" if summary else headline,
            "evidence": {
                "article_id": article_id,
                "headline": headline,
                "summary": summary,
                "url": url or None,
                "date": item.get("date"),
                "relevant_signals": relevant_signals,
                "relevance": relevance,
                "source": "gemini_search",
                "is_grounded": bool(url and url in grounded_urls),
                "matched_topics": matched_topics,
                "topic_context": topic_context,
            },
        })
    return candidates


_news_cache = TTLCache(ttl_seconds=900, max_items=256)


async def _search_news(query: str) -> list[dict]:
    # yf.Search caches identical queries for the life of the process. Expire
    # only public search results, never cache a user's matched evidence.
    cached = _news_cache.get(query)
    if cached is not None:
        return cached
    async with asyncio.timeout(10), httpx.AsyncClient(timeout=8) as client:
        response = await client.get(
            "https://query2.finance.yahoo.com/v1/finance/search",
            params={
                "q": query, "newsQueryId": "news_cie_vespa", "enableFuzzyQuery": "false",
                "newsCount": 16, "quotesCount": 0, "listsCount": 0,
            },
            headers={"User-Agent": "penKeep/1.0 (+https://penkeep.io)"},
        )
        response.raise_for_status()
        data = response.json()
    if not isinstance(data, dict) or not isinstance(data.get("news"), list):
        raise ValueError("Invalid news response")
    rows = data["news"][:16]
    if rows and not any(isinstance(r, dict) and r.get("title") and r.get("providerPublishTime") for r in rows):
        raise ValueError("Unreadable news results")
    _news_cache.set(query, rows)
    return rows


def _fallback_article(row: dict, since: datetime, now: datetime) -> dict | None:
    if not isinstance(row, dict) or row.get("type", "STORY") != "STORY":
        return None
    headline = clean_text(row.get("title"))
    if not headline or _looks_like_roundup_noise(headline, ""):
        return None
    try:
        published = datetime.fromtimestamp(int(row["providerPublishTime"]), timezone.utc)
        url = httpx.URL(str(row.get("link") or ""))
    except (KeyError, TypeError, ValueError, OverflowError, OSError, httpx.InvalidURL):
        return None
    if not since <= published <= now or url.scheme != "https" or url.userinfo:
        return None
    if not re.fullmatch(r"(?:[\w-]+\.)+[a-z]{2,}", url.host or "") or url.host.endswith((".local", ".localhost")):
        return None
    return {
        "article_id": hashlib.sha256(f"{headline}{url}".encode()).hexdigest()[:16],
        "headline": headline, "source": clean_text(row.get("publisher")) or "Yahoo Finance",
        "provider": "yahoo_finance", "url": str(url), "published_at": published.isoformat(),
    }


def _company_headline(title: str, ticker: str, name: str) -> bool:
    # Match cashtags and named issuers. Don't treat ordinary words ("NOW",
    # "IT") as a ticker in running prose or allow "Shell" inside "Shellfish".
    if re.search(rf"(?<!\w){re.escape(ticker)}(?!\w)", title):
        return True
    if name.upper() == ticker:
        return False
    tokens = [word for word in re.findall(r"\w+", name.lower()) if word not in _COMPANY_SUFFIX_TOKENS]
    if not tokens:
        return False
    phrase = r"\W+".join(map(re.escape, tokens))
    if tokens[0].upper() == ticker and len(ticker) >= 4:
        phrase = re.escape(tokens[0])  # e.g. SoFi Technologies
    return bool(re.search(rf"\b{phrase}\b", title, re.I))


async def collect_fallback_news(
    ticker: str,
    name: str,
    signal_descriptors: list[dict[str, str]],
    *,
    include_company: bool,
    days_back: int,
    diagnostics: dict,
) -> list[dict[str, Any]]:
    """Search public titles; never send claims or free-text signal labels to Yahoo."""
    drivers: dict[str, list[dict]] = {}
    for descriptor in signal_descriptors:
        series = series_for_signal(descriptor)
        if series in DRIVER_NEWS and all(descriptor.get(k) for k in ("signal_id", "claim_id", "label")):
            drivers.setdefault(series, []).append(descriptor)

    ticker = canonical_ticker(ticker)
    company = bool(include_company and signal_descriptors and re.fullmatch(r"[A-Z0-9.^=-]{1,20}", ticker))
    queries = {series: DRIVER_NEWS[series][0] for series in drivers}
    if company:
        queries["company"] = ticker
    details: dict[str, Any] = {
        "include_company": company, "external": bool(drivers), "status": "no_signals",
        "attempted": len(queries), "completed": 0, "failed": 0, "failed_queries": [],
    }
    diagnostics.clear()
    diagnostics.update(queried=bool(queries), details=details)
    if not queries:
        return []

    results = await asyncio.gather(*(_search_news(q) for q in queries.values()), return_exceptions=True)
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days_back)
    candidates = []
    seen = set()
    for key, rows in zip(queries, results):
        if isinstance(rows, BaseException):
            details["failed"] += 1
            details["failed_queries"].append(key)
            continue
        details["completed"] += 1
        remaining = 4 if key == "company" else 2
        for row in rows:
            evidence = _fallback_article(row, since, now)
            if not evidence:
                continue
            title = evidence["headline"]
            if title.casefold() in seen or evidence["url"] in seen:
                continue
            if key == "company":
                if not _company_headline(title, ticker, name):
                    continue
            else:
                if not mentions_series(key, title):
                    continue
                if re.search(r"\b(?:ETF|ETP|ETN|W&T Offshore|WisdomTree)\b", title, re.I):
                    continue
                signals = drivers[key]
                evidence.update(
                    external_driver=True, signal_id=signals[0]["signal_id"], claim_id=signals[0]["claim_id"],
                    matched_signal_ids=list(dict.fromkeys(s["signal_id"] for s in signals)),
                    relevant_signals=list(dict.fromkeys(s["label"] for s in signals)),
                )
            seen.update((title.casefold(), evidence["url"]))
            candidates.append({"event_type": "news_or_earnings_candidate", "description": title, "evidence": evidence})
            remaining -= 1
            if not remaining:
                break
    details["status"] = "ok"
    if details["failed"]:
        details["status"] = "partial" if details["completed"] else "unavailable"
        diagnostics["error"] = "Some news searches failed." if details["completed"] else "News search unavailable."
    return candidates
