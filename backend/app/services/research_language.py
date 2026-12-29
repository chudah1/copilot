"""Local checks for Research prose, independent of providers and citations.

Check the action and its object together. A commercial use of a word does
not exempt the rest of the sentence, and validation never edits the answer.
"""
import re
import unicodedata
from collections.abc import Iterable

from app.schemas.research_idea import ResearchIdeaCompanyDraft


_MARKUP = re.compile(r"[<>]|https?://|www\.", re.I)
_RATING = re.compile(
    r"\b(?:overweight|underweight|outperform|underperform|(?:stock|top) picks?|price targets?|"
    r"undervalued|overvalued|must own|go long|take a position|safe bet|sure thing|"
    r"(?:a|strong|rated|rating|good|obvious) (?:buy|sell|hold))\b"
)
_SECURITIES = set("stock stocks share shares equities securities position positions portfolio ticker investment investments".split())
_PAYOFF = set("return returns gain gains profit profits upside income dividends yield wealth money earnings".split())
_FINANCIAL = _SECURITIES | _PAYOFF | set("sales revenue margin margins growth price prices valuation profitable results".split())
_AUDIENCE = set("you your investors investor traders trader shareholders shareholder".split())
_DIRECTION = (_AUDIENCE - {"you", "your"}) | set("should must consider recommend recommends recommending better time wise".split())
_TRADE = set("buy sell hold short buying selling holding shorting".split())
_OBLIGATIONS = set("loan loans financing debt credit mortgage mortgages bonds repayment payments deposits delivery service".split())
_MOVEMENT = set("""
    grow increase decrease gain rise fall drop beat double triple outpace rally surge crash
    reach hit exceed earn trade climb jump soar decline outperform rebound recover
""".split())
_CLAUSE = re.compile(r"[.!?;:,\n—–]+")
_INTRO = {"so", "then", "please", "now", "instead", "just", "also", "therefore"}
_ADVISERS = set("i we analyst analysts broker brokers adviser advisers expert experts".split())
_INVESTING = _SECURITIES | _TRADE | {"invest", "investing", "rating", "ratings"}
_ALLOCATE = set("add allocate trim dump accumulate exit reduce increase avoid".split())


def issuer_terms(companies: Iterable[ResearchIdeaCompanyDraft]) -> set[str]:
    """Names are language cues, never a substitute for SEC identity checks."""
    terms = set()
    for company in companies:
        terms.add(company.ticker.casefold())
        name = company.name.casefold().removeprefix("the ")
        if first := re.search(r"\w+", name):
            terms.add(first.group())
    return terms - {"a", "i", "it", "the", "in", "on", "of", "and", "for"}


def _trade_advice(word: str, before: list[str], after: list[str], directed: bool, named: bool) -> bool:
    following = after[0] if after else ""
    if word == "short" and following in {"term", "form", "videos", "video", "clips", "clip"}:
        return False
    if directed or _SECURITIES.intersection(after):
        return True
    if not before and word in {"buy", "sell", "hold", "short"}:
        return True
    if before and before[-1] in _INTRO:
        return True
    if named or following in {"it", "this", "them"}:
        if before and before[-1] == "to":
            return True
        return bool(_AUDIENCE.intersection(before) or {"now", "today", "immediately"}.intersection(after)
                    or before[-1:] in (["and"], ["or"], ["but"]))
    return False


def _unsafe_clause(clause: str, issuers: set[str]) -> bool:
    original = re.findall(r"\w+(?:'\w+)?", clause)
    words = [w.casefold() for w in original]
    if _RATING.search(" ".join(words)):
        return True
    for i, word in enumerate(words):
        before = words[max(0, i - 5):i]
        after = words[i + 1:i + 7]
        preceding = before[-1] if before else ""
        following = after[0] if after else ""
        directed = bool(_DIRECTION.intersection(before)) or preceding in {"i'd", "i"} or before[-2:] == ["i", "would"]
        imperative = not before or preceding in _INTRO
        named = bool(following and (original[i + 1][0].isupper() or following in issuers))
        if word in _TRADE and _trade_advice(word, before, after, directed, named):
            return True
        if word in _ALLOCATE:
            if (directed or imperative or "you" in before) and (named or _SECURITIES.intersection(before + after)):
                return True
        if word in {"invest", "investing", "invests", "invested"} and following == "in":
            if (imperative or directed or _AUDIENCE.intersection(before) or _SECURITIES.intersection(after)
                    or issuers.intersection(after[1:4]) or _PAYOFF.intersection(after)
                    or (word == "invest" and preceding == "to")):
                return True
        if word.startswith("recommend"):
            if _INVESTING.intersection(before + after) or _ADVISERS.intersection(before):
                return True
            if named or "top" in before or preceding == "our" or following == "you" or issuers.intersection(after):
                return True
        if word.startswith(("guarante", "assure", "promise")):
            if _PAYOFF.intersection(after) or (_PAYOFF.intersection(before[-3:]) and preceding not in _OBLIGATIONS):
                return True
            if word.startswith("guarante") and not _OBLIGATIONS.intersection(before[-2:] + after[:4]):
                return True
        if word == "risk" and following == "free" and _FINANCIAL.intersection(before + after):
            return True
        if word in {"will", "going", "expected", "set", "poised"} or word.endswith("'ll"):
            if (word == "will" or word.endswith("'ll") or following == "to") and (
                _MOVEMENT.intersection(after) or _FINANCIAL.intersection(before + after)
            ):
                return True
        if word.startswith(("forecast", "predict", "projected")) or word in {"expect", "expects"}:
            if (_FINANCIAL.intersection(before + after) or _ADVISERS.intersection(before)
                    or _MOVEMENT.intersection(after) or issuers.intersection(after)):
                return True
    return False


def unsafe_research_language(text: str, issuers: set[str]) -> bool:
    normalized = unicodedata.normalize("NFKC", text).replace("’", "'")
    return bool(_MARKUP.search(normalized)) or any(_unsafe_clause(part, issuers) for part in _CLAUSE.split(normalized))
