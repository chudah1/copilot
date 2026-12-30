"""EDGAR (SEC) filing client.

Polls the SEC submissions API for 8-K filings and Form 4 insider transactions
for US-listed tickers. All SEC traffic goes through one conservative request
budget so scheduled and manual checks cannot burst past the SEC's fair-access
limit.
"""
from __future__ import annotations

import asyncio
import logging
import random
import re
import sys
import time
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from io import BytesIO
from typing import Any

import httpx

from app.config import settings
from app.services.issuer_identity import normalize_cik
from app.services.text_cleaning import clean_text
from app.services.trading212 import canonical_ticker

logger = logging.getLogger(__name__)

EDGAR_BASE = "https://data.sec.gov"
SEC_BASE = "https://www.sec.gov"
TICKERS_URL = f"{SEC_BASE}/files/company_tickers.json"
EDGAR_LOOKBACK_DAYS = 7
_SUBMISSIONS_CACHE_TTL_SECONDS = 15 * 60
_SUBMISSIONS_CACHE_MAX_ENTRIES = 128
_REQUESTS_PER_SECOND = 5
_MIN_REQUEST_INTERVAL_SECONDS = 1 / _REQUESTS_PER_SECOND
_MAX_REQUEST_ATTEMPTS = 4
_TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}
_MAX_RETRY_AFTER_SECONDS = 60.0
_NAME_INDEX_MAX_BYTES = 192 * 1024 * 1024
_NAME_INDEX_MAX_KEYS = 150_000

# 8-K items that are investment-relevant
MATERIAL_8K_ITEMS: dict[str, str] = {
    "1.01": "Material Agreement",
    "1.02": "Agreement Termination",
    "1.03": "Bankruptcy or Receivership",
    "2.01": "Acquisition or Disposal",
    "2.02": "Earnings Release",
    "2.05": "Restructuring",
    "2.06": "Material Impairment",
    "4.02": "Non-Reliance on Financials",
    "5.02": "Executive Change",
    "7.01": "Guidance / Reg FD",
    "8.01": "Other Material Event",
}

# Administrative items that appear in almost every 8-K but carry no signal alone
_ADMIN_ONLY_ITEMS = {"9.01"}

_ticker_cik_cache: dict[str, str] | None = None
_ticker_names: dict[str, str] = {}
_ticker_directory_expires = 0.0
_ticker_retry_after = 0.0
_current_name_owners: dict[str, set[str]] = {}
_word_owners: dict[str, set[str]] = {}
_ticker_cik_lock = asyncio.Lock()
_search_warmup: asyncio.Task[None] | None = None
_name_index: _NameIndex | None = None
_submissions_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_submissions_inflight: dict[str, asyncio.Task[dict[str, Any]]] = {}
_submissions_lock = asyncio.Lock()
_company_facts_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_company_facts_inflight: dict[str, asyncio.Task[dict[str, Any]]] = {}
_company_facts_lock = asyncio.Lock()
_COMPANY_FACTS_TTL_SECONDS = 60 * 60
_COMPANY_FACTS_MAX_ENTRIES = 24
# Only public document bodies are shared. Never reuse a user's interpretation.
_DOCUMENT_CACHE_TTL_SECONDS = 24 * 60 * 60
_DOCUMENT_CACHE_MAX_ENTRIES = 128
_DOCUMENT_CACHE_MAX_BYTES = 16 * 1024 * 1024
_document_cache: dict[str, tuple[float, str]] = {}
_document_inflight: dict[str, asyncio.Task[str]] = {}
_http_client: httpx.AsyncClient | None = None
_http_client_lock = asyncio.Lock()
_request_slot_lock = asyncio.Lock()
_last_request_started_at = 0.0


@dataclass
class EdgarFiling:
    form_type: str  # "8-K" or "8-K/A"
    filing_date: date
    accession_number: str  # e.g. "0001193125-25-012345"
    items: list[str]  # e.g. ["2.02", "9.01"]
    document_url: str
    description: str  # human-readable item summary


async def _get_http_client() -> httpx.AsyncClient:
    """Return the one connection-pooled client used for all SEC requests."""
    global _http_client
    async with _http_client_lock:
        if _http_client is None or _http_client.is_closed:
            _http_client = httpx.AsyncClient(
                headers={
                    "User-Agent": settings.edgar_user_agent,
                    "Accept-Encoding": "gzip, deflate",
                },
                timeout=20,
                follow_redirects=True,
            )
        return _http_client


async def close_edgar_client() -> None:
    """Close the shared SEC connection pool during application shutdown."""
    global _http_client, _search_warmup, _name_index
    if _name_index and (task := _name_index.task):
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    _name_index = None
    if _search_warmup is not None:
        _search_warmup.cancel()
        await asyncio.gather(_search_warmup, return_exceptions=True)
        _search_warmup = None
    async with _http_client_lock:
        client = _http_client
        _http_client = None
    if client is not None and not client.is_closed:
        await client.aclose()


async def _wait_for_request_slot() -> None:
    """Space SEC request starts to a conservative five requests per second."""
    global _last_request_started_at
    async with _request_slot_lock:
        now = time.monotonic()
        delay = _MIN_REQUEST_INTERVAL_SECONDS - (now - _last_request_started_at)
        if delay > 0:
            await asyncio.sleep(delay)
        _last_request_started_at = time.monotonic()


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    """Use Retry-After when supplied, otherwise exponential backoff plus jitter."""
    retry_after = response.headers.get("Retry-After")
    if retry_after:
        try:
            return min(max(float(retry_after), 0.0), _MAX_RETRY_AFTER_SECONDS)
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(retry_after)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                seconds = (retry_at - datetime.now(timezone.utc)).total_seconds()
                return min(max(seconds, 0.0), _MAX_RETRY_AFTER_SECONDS)
            except (TypeError, ValueError, OverflowError):
                pass
    return min((2 ** attempt) + random.uniform(0, 0.25), _MAX_RETRY_AFTER_SECONDS)


async def _request(url: str, *, stream: bool = False) -> httpx.Response:
    """Fetch one SEC URL with global throttling and transient-error retries."""
    client = await _get_http_client()
    response: httpx.Response | None = None
    for attempt in range(_MAX_REQUEST_ATTEMPTS):
        await _wait_for_request_slot()
        try:
            if stream:
                response = await client.send(client.build_request("GET", url), stream=True)
            else:
                response = await client.get(url)
        except httpx.TransportError as exc:
            if attempt == _MAX_REQUEST_ATTEMPTS - 1:
                raise
            delay = min((2 ** attempt) + random.uniform(0, 0.25), 8.0)
            logger.warning(
                "SEC transport error; retrying in %.2fs (%d/%d): %s",
                delay,
                attempt + 1,
                _MAX_REQUEST_ATTEMPTS,
                exc,
            )
            await asyncio.sleep(delay)
            continue

        if stream and not response.is_success:
            await response.aclose()
        if response.status_code not in _TRANSIENT_STATUS_CODES:
            response.raise_for_status()
            return response
        if attempt == _MAX_REQUEST_ATTEMPTS - 1:
            response.raise_for_status()
        delay = _retry_delay(response, attempt)
        logger.warning(
            "SEC returned %d; retrying in %.2fs (%d/%d): %s",
            response.status_code,
            delay,
            attempt + 1,
            _MAX_REQUEST_ATTEMPTS,
            url,
        )
        await asyncio.sleep(delay)

    if response is not None:  # Defensive: the loop always returns or raises.
        response.raise_for_status()
    raise RuntimeError(f"SEC request failed without a response: {url}")


async def _request_json(url: str) -> dict[str, Any]:
    response = await _request(url)
    return response.json()


async def _fetch_document(url: str) -> str:
    text = (await _request(url)).text
    if not text.strip():
        raise ValueError("Empty SEC document")
    size = sys.getsizeof(text)
    if size <= _DOCUMENT_CACHE_MAX_BYTES:
        used = sum(sys.getsizeof(body) for _, body in _document_cache.values())
        # Insertion order is also expiry order. Limit both large exhibits and
        # many small ownership documents without retaining a separate size index.
        while _document_cache and (
            len(_document_cache) >= _DOCUMENT_CACHE_MAX_ENTRIES or used + size > _DOCUMENT_CACHE_MAX_BYTES
        ):
            _, oldest = _document_cache.pop(next(iter(_document_cache)))
            used -= sys.getsizeof(oldest)
        _document_cache[url] = (time.monotonic(), text)
    return text


async def fetch_sec_text(url: str) -> str:
    """Share public SEC downloads, not thesis-dependent extraction results."""
    if not url.startswith((f"{SEC_BASE}/", f"{EDGAR_BASE}/")):
        raise ValueError("fetch_sec_text only accepts SEC URLs")
    cached = _document_cache.get(url)
    if cached:
        if time.monotonic() - cached[0] < _DOCUMENT_CACHE_TTL_SECONDS:
            return cached[1]
        _document_cache.pop(url)

    # No await between checking and registering: one download per event loop.
    task = _document_inflight.get(url)
    if task is None:
        task = asyncio.create_task(_fetch_document(url))
        _document_inflight[url] = task

        def finished(done: asyncio.Task[str]) -> None:
            _document_inflight.pop(url, None)
            if not done.cancelled():
                done.exception()  # A sole waiter may have cancelled before failure.

        task.add_done_callback(finished)
    return await asyncio.shield(task)


async def _fetch_and_cache_submissions(cik: str) -> dict[str, Any]:
    url = f"{EDGAR_BASE}/submissions/CIK{cik.zfill(10)}.json"
    data = await _request_json(url)
    if not isinstance(data.get("filings", {}).get("recent", {}).get("form"), list):
        # Profile lookups can still use the issuer metadata. Don't cache this
        # as a successful history lookup or let it stand for an empty history.
        return data
    async with _submissions_lock:
        _submissions_cache[cik] = (time.monotonic(), data)
        if len(_submissions_cache) > _SUBMISSIONS_CACHE_MAX_ENTRIES:
            oldest_cik = min(
                _submissions_cache,
                key=lambda cached_cik: _submissions_cache[cached_cik][0],
            )
            _submissions_cache.pop(oldest_cik, None)
    return data


async def _get_submissions(cik: str) -> dict[str, Any]:
    """Return one cached/coalesced submissions payload per CIK."""
    normalized_cik = str(int(cik))
    now = time.monotonic()
    async with _submissions_lock:
        expired = [
            cached_cik
            for cached_cik, (cached_at, _) in _submissions_cache.items()
            if now - cached_at >= _SUBMISSIONS_CACHE_TTL_SECONDS
        ]
        for cached_cik in expired:
            _submissions_cache.pop(cached_cik, None)

        cached = _submissions_cache.get(normalized_cik)
        if cached:
            return cached[1]

        task = _submissions_inflight.get(normalized_cik)
        if task is None:
            task = asyncio.create_task(_fetch_and_cache_submissions(normalized_cik))
            _submissions_inflight[normalized_cik] = task

            # Readers can hit their own deadlines. Clean up even when every
            # reader has left, otherwise a failed task poisons the next lookup.
            def finished(done: asyncio.Task) -> None:
                if _submissions_inflight.get(normalized_cik) is done:
                    _submissions_inflight.pop(normalized_cik, None)
                if not done.cancelled():
                    done.exception()

            task.add_done_callback(finished)
    return await asyncio.shield(task)


async def _load_ticker_cik_map() -> dict[str, str]:
    global _ticker_cik_cache, _ticker_names, _ticker_directory_expires, _ticker_retry_after
    async with _ticker_cik_lock:
        if _ticker_cik_cache is not None:
            if time.monotonic() < _ticker_directory_expires:
                return _ticker_cik_cache
            if time.monotonic() < _ticker_retry_after:
                raise RuntimeError("SEC issuer directory refresh unavailable")
        try:
            data = await _request_json(TICKERS_URL)
            if not data:
                raise ValueError("Empty SEC issuer directory")
            names = {v["ticker"].upper(): v["title"].strip() for v in data.values() if isinstance(v.get("title"), str)}
            mapping = {}
            for item in data.values():
                symbol = item["ticker"].upper()
                cik = normalize_cik(item["cik_str"])
                if not cik or (symbol in mapping and mapping[symbol] != cik):
                    raise ValueError("Invalid or conflicting issuer in SEC directory")
                mapping[symbol] = cik
        except Exception:
            # Never verify a recycled ticker against stale data or have each
            # queued caller start its own retry sequence during a refresh outage.
            _ticker_retry_after = time.monotonic() + 60
            raise
        _ticker_names, _ticker_cik_cache = names, mapping
        _current_name_owners.clear()  # Rebuilt lazily for short and former names.
        _word_owners.clear()
        _ticker_retry_after = 0.0
        _ticker_directory_expires = time.monotonic() + 24 * 60 * 60
        return _ticker_cik_cache


async def warm_issuer_directory() -> None:
    """Populate the shared public ticker map without delaying app startup."""
    try:
        await _load_ticker_cik_map()
    except Exception as exc:
        logger.warning("SEC directory warmup failed (%s); will retry on demand", type(exc).__name__)


async def get_sec_issuer(ticker: str) -> tuple[str, str, str] | None:
    """Resolve the listing once. Don't let broker codes from a model select a different exchange."""
    if "_" in ticker:
        return None
    symbol, cik = await _resolve_issuer(ticker)
    if not cik:
        return None
    if not (name := _ticker_names.get(symbol)):
        raise ValueError("SEC issuer directory is missing a company name")
    return symbol, cik, name


@dataclass(frozen=True)
class ListingDirectory:
    names: Mapping[str, str]
    ciks: Mapping[str, str]

    def exact_symbol(self, query: str) -> str | None:
        if "_" in query:  # A broker code isn't a public listing.
            return None
        symbol = _issuer_symbol(query, self.ciks)
        return symbol if symbol in self.ciks else None


async def sec_listing_directory() -> ListingDirectory:
    """Names and issuer IDs from the same directory refresh."""
    global _search_warmup
    # A slow refresh must outlive the shorter autocomplete deadline. Share
    # one task across keystrokes; the normal EDGAR lock also covers startup.
    if _ticker_cik_cache is None or time.monotonic() >= _ticker_directory_expires:
        if time.monotonic() < _ticker_retry_after:
            raise RuntimeError("SEC issuer directory refresh unavailable")
        if _search_warmup is None or _search_warmup.done():
            _search_warmup = asyncio.create_task(warm_issuer_directory())
        await asyncio.shield(_search_warmup)
        if _ticker_cik_cache is None or time.monotonic() >= _ticker_directory_expires:
            raise RuntimeError("SEC issuer directory refresh unavailable")
    # Refresh replaces these maps together rather than mutating them.
    return ListingDirectory(_ticker_names, _ticker_cik_cache)


def issuer_name_key(name: str) -> str:
    """Ignore punctuation and legal endings, never business words like Holdings."""
    name = re.sub(r"^\s*the\s+", "", name.casefold().replace("&", " and "))
    name = re.sub(r"/(?:[a-z]{2}/|new)\s*$", "", name)
    name = re.sub(
        r"(?:\b(?:inc|incorporated|corp|corporation|company|co|plc|ltd|limited|de|n\.?v)\b[\s.,/]*)+$",
        "", name,
    )
    return "".join(c for c in name if c.isalnum())


def _name_words(text: str) -> list[str]:
    # An apostrophe inside a name is punctuation, not a reason to lose the s.
    text = re.sub(r"(?<=\w)['’](?=\w)", "", text.casefold().replace("&", " and "))
    return re.findall(r"\w+", text.removeprefix("the "))


def _name_owners(directory: Mapping[str, str]) -> dict[str, set[str]]:
    if not _current_name_owners:
        for symbol, title in _ticker_names.items():
            _current_name_owners.setdefault(issuer_name_key(title), set()).add(directory[symbol])
    return _current_name_owners


def named_issuers(text: str, directory: ListingDirectory) -> set[str]:
    """Find explicit symbols and unique business names, independently of model suggestions."""
    owners = _name_owners(directory.ciks)
    found = set()
    tokens = re.findall(r"\$?[\w]+(?:[.-]\w+)*", text.replace("&", " and "))
    covered = 0
    for i, token in enumerate(tokens):
        if i < covered:
            continue
        symbol = token.lstrip("$")
        if token.startswith("$") or (len(symbol) >= 3 and symbol.isupper() and not symbol.isdigit()):
            if ticker := directory.exact_symbol(symbol):
                found.add(directory.ciks[ticker])
                continue
        # Prefer the longest match, not a shorter issuer embedded in a name.
        for end in range(min(i + 6, len(tokens)), i, -1):
            key = issuer_name_key(" ".join(tokens[i:end]))
            if len(key) >= 4 and len(matches := owners.get(key, ())) == 1:
                found.update(matches)
                covered = end
                break
    return found


def current_issuer_name(ticker: str, cik: str | None, name: str, subject: str) -> bool:
    """Short names in user questions need a unique owner. Model output still needs full verification."""
    key = issuer_name_key(subject)
    if not key:
        return False
    full = issuer_name_key(name)
    if key == full:
        return True
    if (not cik or not _ticker_cik_cache or _ticker_cik_cache.get(ticker) != cik
            or _ticker_names.get(ticker) != name or len(key) < 4
            or _ticker_cik_cache.get(key.upper(), cik) != cik):
        return False
    words, mentioned = _name_words(name), _name_words(subject)
    if "".join(mentioned) != key:
        return False
    # Only the entire business name may stand for a multi-word parent.
    # Keep this out of issuer_name_key: a model's proposed legal name
    # and the SEC's own former names still require full verification.
    if len(mentioned) > 1:
        if words[:len(mentioned)] != mentioned or full not in {key + "holdings", key + "group"}:
            return False
        names = _name_owners(_ticker_cik_cache)
        return all(owners == {cik} for label, owners in names.items() if label.startswith(key))
    if key not in words or {"group", "holdings"}.intersection(words[2:]):
        return False
    if not _word_owners:
        for symbol, title in _ticker_names.items():
            for word in _name_words(title):
                _word_owners.setdefault(word, set()).add(_ticker_cik_cache[symbol])
    return _word_owners.get(key) == {cik}


def listing_pattern(ticker: str) -> str:
    """Preserve class suffixes and never take the prefix of a foreign ticker."""
    pattern = re.escape(ticker)
    dotted = ticker.replace("-", ".")
    if ticker.endswith(("-A", "-B")) and dotted not in (_ticker_cik_cache or {}):
        pattern = re.escape(ticker[:-2]) + r"[.-]" + ticker[-1]
    return rf"(?<![\w.-]){pattern}(?!\w|[.-]\w)(?:['’]s)?"


_PREDECESSOR = re.compile(
    r"(?:^|,\s+|\.\s+)(?P<name>[^,;\n]{1,160}?(?:,\s*(?:Inc|Corp|Ltd)\.?)?)"
    r"(?:,\s+|\s+\()(?:(?:an? [a-z ]{1,45} corporation|an? [a-z ]{1,45} company),?\s+(?:and )?)?"
    r'(?:the )?["“]?predecessor (?:registrant|issuer)\b', re.I | re.M,
)
_SHELL_NAME = re.compile(r"\b(?:acquisition|spac|blank[ -]check)\b", re.I)


async def _named_predecessor(cik: str, recent: dict, proposed: str) -> bool:
    """A new CIK has no previous name. Require an explicit link in a succession filing."""
    forms = recent.get("form", [])
    accessions = recent.get("accessionNumber", [])
    documents = recent.get("primaryDocument", [])
    if not all(isinstance(column, list) for column in (forms, accessions, documents)):
        return False
    for form, accession, doc in zip(forms, accessions, documents):
        if form not in ("8-K12B", "8-K12G3", "8-K15D5"):
            continue
        if not (isinstance(accession, str) and re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession)
                and isinstance(doc, str) and re.fullmatch(r"[\w-]{1,120}\.html?", doc, re.I)):
            return False
        # Only the latest succession, never an arbitrary filing mentioning the company.
        html = await fetch_sec_text(_filing_url(cik, accession, doc))
        text = clean_text(html[:250_000])
        return any(_historical_match(m["name"], proposed) for m in _PREDECESSOR.finditer(text))
    return False


def _historical_match(name: str, proposed: str) -> bool:
    # A shell's CIK can outlive the shell; its name isn't the operating business.
    return not _SHELL_NAME.search(name) and issuer_name_key(name) == proposed


async def _fetch_name_index() -> bytes:
    # Download a public directory, never send a user's words to a listing provider.
    response = await _request(f"{SEC_BASE}/Archives/edgar/cik-lookup-data.txt", stream=True)
    try:
        with BytesIO() as body:
            async for chunk in response.aiter_bytes(65536):
                if body.tell() + len(chunk) > _NAME_INDEX_MAX_BYTES:
                    raise ValueError("Oversized SEC name directory")
                body.write(chunk)
            return body.getvalue()
    finally:
        await response.aclose()


def _index_names(data: bytes, directory: ListingDirectory) -> dict[str, str]:
    # Company facts belong to a CIK. Several symbols for the same CIK
    # are not competing issuers, but two active CIKs remain ambiguous.
    listings = {cik.zfill(10).encode(): cik for cik in directory.ciks.values()}
    names = {}
    with BytesIO(data) as lines:
        while row := lines.readline(1024):
            if len(row) == 1024:
                raise ValueError("Invalid SEC name directory row")
            # Work from the fixed :0000000000: suffix; names can contain
            # colons. Only decode and normalise rows for listed companies.
            row = row.rstrip(b"\r\n")
            if not row.endswith(b":") or row[-12:-11] != b":":
                continue
            cik = listings.get(row[-11:-1])
            if cik is None:
                continue
            name = row[:-12].decode("utf-8", errors="replace")
            if "\ufffd" in name or _SHELL_NAME.search(name):
                continue
            key = issuer_name_key(name)
            if key:
                names[key] = cik if names.get(key, cik) == cik else ""
            if len(names) > _NAME_INDEX_MAX_KEYS:
                raise ValueError("Too many active SEC names")
    if not names:
        raise ValueError("Empty SEC name directory")
    for name in directory.names.values():
        names.pop(issuer_name_key(name), None)
    for symbol in directory.ciks:
        names.pop(issuer_name_key(symbol), None)
    return names


@dataclass
class _NameIndex:
    directory: ListingDirectory
    names: dict[str, str] | None = None
    task: asyncio.Task[None] | None = None
    retry_after: float = 0

    async def load(self) -> None:
        try:
            async with asyncio.timeout(45):
                data = await _fetch_name_index()
                self.names = await asyncio.to_thread(_index_names, data, self.directory)
        except Exception as exc:
            logger.warning("SEC name directory unavailable (%s)", type(exc).__name__)
            self.retry_after = time.monotonic() + 60
        finally:
            self.task = None


async def former_listing_candidates(subject: str) -> list[str]:
    """Suggest listings for one issuer only. The caller must verify its name history."""
    global _name_index
    key = issuer_name_key(subject)
    if not key:
        return []
    directory = await sec_listing_directory()
    # Directory refresh always replaces the maps, even when their contents match.
    if _name_index is None or _name_index.directory.ciks is not directory.ciks:
        _name_index = _NameIndex(directory)
    index = _name_index
    if index.names is None and time.monotonic() >= index.retry_after:
        if not index.task:
            index.task = asyncio.create_task(index.load())
        await asyncio.shield(index.task)
    if directory.ciks is not _ticker_cik_cache or time.monotonic() >= _ticker_directory_expires:
        return []
    cik = index.names and index.names.get(key)
    return [symbol for symbol, owner in directory.ciks.items() if owner == cik] if cik else []


async def verify_sec_previous_name(symbol: str, cik: str, issuer: str, proposed: str) -> bool:
    """Verify normalised names against this exact listing, using shared SEC caches."""
    if not proposed:
        return False
    data = await _get_submissions(cik)
    if not (str(data.get("cik", "")).lstrip("0") == cik
            and isinstance(data.get("tickers"), list) and symbol in data["tickers"]
            and isinstance(data.get("name"), str) and issuer_name_key(data["name"]) == issuer):
        return False
    former = data.get("formerNames")
    matched = isinstance(former, list) and any(
        isinstance(item, dict) and isinstance(item.get("name"), str) and _historical_match(item["name"], proposed)
        for item in former
    )
    if not matched and not await _named_predecessor(cik, data.get("filings", {}).get("recent", {}), proposed):
        return False
    # A former name may now belong to another listed company. Never guess which one.
    directory = await _load_ticker_cik_map()
    if directory.get(symbol) != cik or issuer_name_key(_ticker_names.get(symbol, "")) != issuer:
        return False
    return not (_name_owners(directory).get(proposed, set()) - {cik})


class IssuerNames:
    """One question's verified name history, shared across model retries, quotes and facts."""

    def __init__(self, timeout: float = 4.0):
        self.timeout = timeout
        self._matches: dict[tuple[str, str, str, str], bool] = {}

    async def matches(self, ticker: str, cik: str | None, name: str, candidate: str) -> bool:
        current, proposed = issuer_name_key(name), issuer_name_key(candidate)
        if not proposed or not current:
            return False
        if current == proposed:
            return True
        if not cik:
            return False
        key = ticker, cik, current, proposed
        if key not in self._matches:
            try:
                async with asyncio.timeout(self.timeout):
                    self._matches[key] = await verify_sec_previous_name(*key)
            except Exception as exc:
                logger.warning("SEC name history unavailable for %s (%s)", ticker, type(exc).__name__)
                self._matches[key] = False
        return self._matches[key]


async def _resolve_issuer(ticker: str) -> tuple[str, str | None]:
    mapping = await _load_ticker_cik_map()
    symbol = _issuer_symbol(ticker, mapping)
    return symbol, mapping.get(symbol)


def _issuer_symbol(ticker: str, mapping: Mapping[str, str]) -> str:
    """Prefer the SEC's exact symbol, then only known broker and share-class aliases.

    A listing suffix like .L is not an SEC share class like -L.
    """
    symbol = ticker.strip().upper()
    if symbol not in mapping:
        symbol = canonical_ticker(symbol)
    if symbol not in mapping and re.fullmatch(r"[A-Z0-9]+\.[AB]", symbol):
        # A dotted class is safe only when the directory confirms paired
        # classes of the same issuer. Never reinterpret exchange suffixes.
        base, share = symbol.split(".")
        if mapping.get(base + "-A") and mapping[base + "-A"] == mapping.get(base + "-B"):
            symbol = f"{base}-{share}"
    return symbol


async def get_cik_for_ticker(ticker: str, *, diagnostics: dict | None = None) -> str | None:
    try:
        _, cik = await _resolve_issuer(ticker)
        if not cik and diagnostics is not None:
            diagnostics["unsupported"] = True
        return cik
    except Exception as exc:
        if diagnostics is not None:
            raise
        logger.warning("Failed to load EDGAR ticker→CIK map: %s", exc)
        return None


async def _fetch_and_cache_company_facts(cik: str) -> dict[str, Any]:
    try:
        data = await _request_json(f"{EDGAR_BASE}/api/xbrl/companyfacts/CIK{cik.zfill(10)}.json")
        if normalize_cik(data.get("cik", cik)) != cik:
            raise ValueError("SEC facts do not match the requested issuer")
        async with _company_facts_lock:
            _company_facts_cache[cik] = (time.monotonic(), data)
            if len(_company_facts_cache) > _COMPANY_FACTS_MAX_ENTRIES:
                oldest = min(_company_facts_cache, key=lambda key: _company_facts_cache[key][0])
                _company_facts_cache.pop(oldest, None)
        return data
    finally:
        async with _company_facts_lock:
            _company_facts_inflight.pop(cik, None)


async def get_company_facts(ticker: str) -> tuple[str, dict[str, Any]] | None:
    """Annual financial research uses the same SEC limiter as monitoring.

    Resolve exactly, never silently fall back to a different company. Unlike
    monitoring's optional CIK lookups, a provider failure propagates here so
    the public research page can distinguish unavailable from unsupported.
    """
    _, cik_value = await _resolve_issuer(ticker)
    if not cik_value:
        return None
    cik = str(int(cik_value))
    async with _company_facts_lock:
        cached = _company_facts_cache.get(cik)
        if cached and time.monotonic() - cached[0] < _COMPANY_FACTS_TTL_SECONDS:
            return cik, cached[1]
        task = _company_facts_inflight.get(cik)
        if task is None:
            task = asyncio.create_task(_fetch_and_cache_company_facts(cik))
            _company_facts_inflight[cik] = task
    return cik, await asyncio.shield(task)


async def get_company_profile(ticker: str) -> dict[str, Any] | None:
    """Current issuer identity and industry, from SEC submissions metadata."""
    symbol, cik_value = await _resolve_issuer(ticker)
    if not cik_value:
        return None
    cik = str(int(cik_value))
    data = await _get_submissions(cik)
    if normalize_cik(data.get("cik", cik)) != cik:
        raise ValueError("SEC profile does not match the requested issuer")
    tickers = data.get("tickers") or []
    exchanges = data.get("exchanges") or []
    exchange = next((exchanges[i] for i, item in enumerate(tickers)
                     if item == symbol and i < len(exchanges)), None)
    return {
        "cik": cik,
        "name": data.get("name") or symbol,
        "industry": data.get("sicDescription") or None,
        "exchange": exchange,
        "fiscal_year_end": data.get("fiscalYearEnd") or None,
        "filings_url": f"https://www.sec.gov/edgar/browse/?CIK={cik}",
        "listed_symbols": tickers,
    }


def _filing_url(cik: str, accession: str, primary_doc: str) -> str:
    accession_clean = accession.replace("-", "")
    if primary_doc:
        # Strip EDGAR XSL stylesheet prefix (e.g. "xslF345X06/ownership.xml" → "ownership.xml")
        doc = primary_doc.split("/")[-1] if primary_doc.startswith("xsl") else primary_doc
        return f"{SEC_BASE}/Archives/edgar/data/{cik}/{accession_clean}/{doc}"
    return f"{SEC_BASE}/cgi-bin/browse-edgar?action=getcompany&CIK={cik.zfill(10)}&type=8-K"


def _is_material(items: list[str]) -> bool:
    """True if the filing has at least one item beyond administrative exhibits."""
    return any(i not in _ADMIN_ONLY_ITEMS for i in items)


def _describe_items(items: list[str]) -> str:
    labels = [MATERIAL_8K_ITEMS[i] for i in items if i in MATERIAL_8K_ITEMS]
    return ", ".join(labels) if labels else "Material Event"


async def _recent_filings(cik: str) -> dict[str, Any]:
    data = await _get_submissions(cik)
    recent = data.get("filings", {}).get("recent", {})
    if not isinstance(recent.get("form"), list):
        raise ValueError("Missing recent SEC filings data")
    return recent


async def get_recent_8k_filings(
    ticker: str, since: date | None = None, *, diagnostics: dict | None = None,
) -> list[EdgarFiling]:
    """Supply diagnostics to distinguish unsupported listings from SEC outages."""
    if since is None:
        since = (datetime.now(timezone.utc) - timedelta(days=EDGAR_LOOKBACK_DAYS)).date()

    cik = await get_cik_for_ticker(ticker, diagnostics=diagnostics)
    if not cik:
        return []

    recent = await _recent_filings(cik)
    forms: list[str] = recent["form"]
    filing_dates: list[str] = recent.get("filingDate", [])
    accessions: list[str] = recent.get("accessionNumber", [])
    primary_docs: list[str] = recent.get("primaryDocument", [])
    items_raw: list[str] = recent.get("items", [])

    filings: list[EdgarFiling] = []
    checked = failed = 0
    for i, form in enumerate(forms):
        if form not in ("8-K", "8-K/A"):
            continue
        try:
            filing_date = date.fromisoformat(filing_dates[i])
        except (TypeError, ValueError, IndexError):
            failed += 1
            continue
        if filing_date < since:
            break  # EDGAR returns filings in reverse chronological order

        accession = accessions[i] if i < len(accessions) else ""
        primary_doc = primary_docs[i] if i < len(primary_docs) else ""
        if i >= len(items_raw) or not isinstance(items_raw[i], str):
            failed += 1
            continue
        checked += 1
        items_str = items_raw[i]
        items = [item.strip() for item in items_str.split(",") if item.strip()]

        if not _is_material(items):
            continue

        filings.append(EdgarFiling(
            form_type=form,
            filing_date=filing_date,
            accession_number=accession,
            items=items,
            document_url=_filing_url(cik, accession, primary_doc),
            description=_describe_items(items),
        ))

    if diagnostics is not None and failed:
        diagnostics.update(documents_checked=checked, documents_failed=failed)
        if not checked:
            raise ValueError("Could not read any SEC 8-K filing records")
    return filings


def build_edgar_candidates(ticker: str, filings: list[EdgarFiling]) -> list[dict[str, Any]]:
    """Convert EDGAR filings into monitoring candidate dicts."""
    clean = ticker.replace("_US_EQ", "").replace("_EQ", "")
    return [
        {
            "event_type": "edgar_8k",
            "description": f"SEC 8-K filed by {clean}: {f.description} ({f.filing_date})",
            "evidence": {
                "url": f.document_url,
                "edgar_accession": f.accession_number,
                "filing_date": f.filing_date.isoformat(),
                "form_type": f.form_type,
                "items": f.items,
                "description": f.description,
            },
        }
        for f in filings
    ]


# ---------------------------------------------------------------------------
# Form 4 — insider transactions
# ---------------------------------------------------------------------------

# Only open-market discretionary trades — exclude option exercises (M/X),
# gifts (G), tax withholding (F), awards (A), and other non-discretionary codes.
_F4_OPEN_MARKET: dict[str, str] = {
    "S": "Open market sale",
    "P": "Open market purchase",
}


def _xml_val(element: ET.Element, *tags: str) -> str | None:
    """Find the first matching tag's <value> text in an XML element."""
    for tag in tags:
        el = element.find(f".//{tag}/value")
        if el is not None and el.text and el.text.strip():
            return el.text.strip()
        el = element.find(f".//{tag}")
        if el is not None and el.text and el.text.strip():
            return el.text.strip()
    return None


def _parse_form4_xml(
    xml_text: str,
    accession: str,
    filing_date: date,
) -> list[dict[str, Any]]:
    """An unreadable filing is different from one without open-market trades."""
    root = ET.fromstring(xml_text)
    if root.tag != "ownershipDocument":
        raise ValueError("Unexpected SEC Form 4 document")

    owner_name = _xml_val(root, "rptOwnerName") or "Unknown"
    owner_title = _xml_val(root, "officerTitle") or ""

    # Only process directors, officers, 10%+ owners
    if not (
        _xml_val(root, "isOfficer") == "1"
        or _xml_val(root, "isDirector") == "1"
        or _xml_val(root, "isTenPercentOwner") == "1"
    ):
        return []

    filing_dt = datetime.combine(filing_date, datetime.min.time()).replace(tzinfo=timezone.utc)
    transactions = []

    for i, txn in enumerate(root.findall(".//nonDerivativeTransaction")):
        code = _xml_val(txn, "transactionCode") or ""
        if code not in _F4_OPEN_MARKET:
            continue

        date_str = _xml_val(txn, "transactionDate")
        shares_str = _xml_val(txn, "transactionShares")
        price_str = _xml_val(txn, "transactionPricePerShare")

        try:
            txn_date = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc) if date_str else filing_dt
        except ValueError:
            txn_date = filing_dt

        try:
            shares = float(shares_str) if shares_str else None
        except ValueError:
            shares = None

        try:
            price = float(price_str) if price_str else None
        except ValueError:
            price = None

        transactions.append({
            "id": f"{accession}_{i}",
            "filing_date": filing_dt,
            "transaction_date": txn_date,
            "insider_name": owner_name,
            "title": owner_title,
            "transaction_type": _F4_OPEN_MARKET[code],
            "shares": shares,
            "share_price": price,
            "value": shares * price if shares and price else None,
        })

    return transactions


async def get_recent_form4_transactions(
    ticker: str, since: date | None = None, *, diagnostics: dict | None = None,
) -> list[dict[str, Any]]:
    """Keep valid trades on partial failure. With diagnostics, report gaps and
    propagate total outages instead of presenting them as a quiet trading day.
    """
    if since is None:
        since = (datetime.now(timezone.utc) - timedelta(days=EDGAR_LOOKBACK_DAYS)).date()

    cik = await get_cik_for_ticker(ticker, diagnostics=diagnostics)
    if not cik:
        return []

    try:
        recent = await _recent_filings(cik)
    except Exception as exc:
        if diagnostics is not None:
            raise
        logger.warning("EDGAR Form 4 submissions fetch failed for %s: %s", ticker, exc)
        return []

    forms: list[str] = recent["form"]
    filing_dates: list[str] = recent.get("filingDate", [])
    accessions: list[str] = recent.get("accessionNumber", [])
    primary_docs: list[str] = recent.get("primaryDocument", [])

    transactions: list[dict[str, Any]] = []
    checked = failed = 0
    for i, form in enumerate(forms):
        if form not in ("4", "4/A"):
            continue
        try:
            filing_date = date.fromisoformat(filing_dates[i])
        except (TypeError, ValueError, IndexError):
            failed += 1
            continue
        if filing_date < since:
            break

        accession = accessions[i] if i < len(accessions) else ""
        primary_doc = primary_docs[i] if i < len(primary_docs) else ""
        if not accession or not primary_doc:
            failed += 1
            continue
        doc_url = _filing_url(cik, accession, primary_doc)

        try:
            xml_text = await fetch_sec_text(doc_url)
            parsed = _parse_form4_xml(xml_text, accession, filing_date)
        except Exception as exc:
            _document_cache.pop(doc_url, None)  # Even an HTTP 200 may contain invalid XML.
            logger.warning("Could not read SEC Form 4 for %s (%s)", ticker, type(exc).__name__)
            failed += 1
            continue

        checked += 1
        transactions.extend(parsed)

    if diagnostics is not None and (checked or failed):
        diagnostics.update(documents_checked=checked, documents_failed=failed)
        if not checked:
            raise ValueError("Could not read any SEC Form 4 documents")
    return transactions


def build_form4_candidates(
    ticker: str, transactions: list[dict[str, Any]], *, now: datetime
) -> list[dict[str, Any]]:
    """Convert Form 4 transaction dicts into monitoring candidate dicts.

    Groups same-insider same-day transactions to avoid N candidates per
    chunked trade (brokers often split one decision into many lots).
    """
    # Group by (insider_name, transaction_date_date, transaction_type)
    groups: dict[tuple, dict[str, Any]] = {}
    for txn in transactions:
        txn_date = txn["transaction_date"] or txn["filing_date"]
        if txn_date is None or txn_date < now - timedelta(days=30):
            continue
        key = (txn["insider_name"], txn_date.date(), txn["transaction_type"])
        if key not in groups:
            groups[key] = {**txn, "transaction_date": txn_date, "_total_shares": 0.0, "_total_value": 0.0}
        g = groups[key]
        if txn.get("shares"):
            g["_total_shares"] += txn["shares"]
        if txn.get("value"):
            g["_total_value"] += txn["value"]

    candidates = []
    for (_, txn_date, _), g in groups.items():
        txn_type = g["transaction_type"].lower()
        if any(k in txn_type for k in ("sale", "sell")):
            direction = "sale"
        elif any(k in txn_type for k in ("purchase", "acqui")):
            direction = "purchase"
        else:
            continue

        total_shares = g["_total_shares"] or None
        total_value = g["_total_value"] or None
        shares_text = f"{total_shares:,.0f} shares" if total_shares else "shares"
        title = g.get("title", "")

        # Use accession of first transaction in group as the dedup key
        candidates.append({
            "event_type": "insider_transaction",
            "description": (
                f"{g['insider_name'] or 'An insider'}"
                f"{f' ({title})' if title else ''} reported a {direction} of {shares_text}."
            ),
            "evidence": {
                "transaction_id": g["id"],
                "transaction_date": txn_date.isoformat(),
                "filing_date": g["filing_date"].isoformat() if g.get("filing_date") else None,
                "insider_name": g["insider_name"],
                "title": title,
                "transaction_type": g["transaction_type"],
                "shares": total_shares,
                "share_price": g.get("share_price"),
                "value": total_value if total_value else g.get("value"),
            },
        })

    return candidates
