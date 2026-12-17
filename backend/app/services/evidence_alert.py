"""The saved evidence snapshot used in notification links and emails."""
from dataclasses import dataclass
import re
from urllib.parse import quote, urlencode, urlsplit


def evidence_review_path(ticker: str, event_id=None) -> str:
    query = {"tab": "monitoring"}
    if event_id is not None:
        query["event"] = str(event_id)
    return f"/dashboard/positions/{quote(ticker, safe='')}?{urlencode(query)}"


def safe_source_url(value: str | None) -> str | None:
    try:
        parsed = urlsplit(value or "")
        return value if parsed.scheme in {"https", "http"} and parsed.hostname else None
    except ValueError:
        return None


def evidence_sections(summary: str | None) -> dict[str, str]:
    keys = (
        "Your thesis", "Your reason", "You said", "We were watching",
        "We watched", "What the app was checking", "What changed",
        "What happened", "Why it matters now", "Why this matters now",
        "Next step", "Decision to consider", "Verdict",
    )
    sections: dict[str, str] = {}
    current = None
    for line in (summary or "").splitlines():
        label, _, value = line.partition(":")
        if label in keys:
            current = label
            sections[current] = value.strip()
        elif current and line.strip():
            sections[current] += "\n" + line.strip()
    return sections


def is_analyst_forecast(text: str) -> bool:
    """Identify unambiguous forward-looking analyst estimates, not results.

    Mixed reports may contain actual evidence, so don't label those as forecasts.
    This is deliberately narrow; general analyst revisions are not forecasts.
    """
    # Remove explicit statements that the reporting event hasn't happened.
    factual_text = re.sub(
        r"\b(?:has|have|had)\s+not\s+(?:yet\s+)?reported\b|\bnot yet reported\b",
        "", text, flags=re.I,
    )
    return bool(
        re.search(
            r"\banalysts?\b[^.!?]{0,100}\b(?:forecast|expect|project|anticipate|predict)s?\b",
            text, re.I,
        )
        and not re.search(
            r"\b(?:reported|announced|posted|recorded|released|confirmed|rose|fell|declined|grew|missed)\b",
            factual_text, re.I,
        )
    )


@dataclass(frozen=True)
class EvidenceAlert:
    review_path: str
    claim: str | None
    fact: str
    analysis: str | None
    source_url: str | None
    forecast: bool

    @classmethod
    def from_event(cls, ticker: str, event) -> "EvidenceAlert":
        sections = evidence_sections(getattr(event, "evidence_summary", None))
        claim = next((sections[key].strip('"') for key in ("Your thesis", "Your reason", "You said") if sections.get(key)), None)
        fact = sections.get("What changed") or sections.get("What happened") or getattr(event, "summary", None) or getattr(event, "title", None) or "New evidence was checked."
        return cls(
            review_path=evidence_review_path(ticker, getattr(event, "id", None)),
            claim=claim,
            fact=fact,
            analysis=getattr(event, "ai_analysis", None) or sections.get("Why it matters now") or sections.get("Why this matters now"),
            source_url=safe_source_url(getattr(event, "source_url", None)),
            forecast=is_analyst_forecast(fact),
        )
