"""Connect verified event subjects to search results without a second model call."""
import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from app.schemas.research_idea import ResearchIdeaCompany
from app.services import edgar
from app.services.research_search import SearchResult


def _contains(text: str, name: str) -> bool:
    return bool(re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.I))


def _mentions(text: str, company: ResearchIdeaCompany, subject: str | None) -> bool:
    if re.search(edgar.listing_pattern(company.ticker), text):
        return True
    if subject and subject.upper() != company.ticker and len(subject) >= 3 and _contains(text, subject):
        return True
    # A shortened name needs a single owner in this SEC directory.
    words = re.findall(r"[\w'’]+|&", company.name)
    # A common word inside a name (e.g. "energy") is not itself a company.
    candidates = [" ".join(words[:n]) for n in range(1, len(words) + 1)]
    candidates.extend(w for w in words[1:] if re.search(r"(?<!\w)" + re.escape(w.title()) + r"(?!\w)", text))
    return any(len(name) >= 3 and _contains(text, name)
               and edgar.current_issuer_name(company.ticker, company.cik, company.name, name)
               for name in candidates)


_GENERIC = set("""
    what when where which how why happened latest news recently recent suddenly this that these
    did does have been about with from after before into their they them today yesterday week
    month quarter year last past stock stocks price prices shares share company companies
    market markets earnings results reported call move moved rise fall
    the and for its was has had are can you any all who out new now why
    industry sector
""".split())


def _topics(text: str) -> set[str]:
    return {word.removesuffix("s") for word in re.findall(r"\b[a-z]{3,}\b", text.casefold())
            if word not in _GENERIC} | set(re.findall(r"\b[A-Z]{2}\b", text))


@dataclass(frozen=True)
class EventScope:
    companies: list[ResearchIdeaCompany]
    subjects: tuple[str | None, ...]
    thematic: bool

    def supports(self, question: str, result: SearchResult) -> bool:
        titles = " ".join(source.title for source in result.sources)
        sources = titles
        for source in result.sources:
            link = urlsplit(source.url)
            sources += " " + re.sub(r"[./_-]", " ", link.hostname + " " + unquote(link.path))
        for company, subject in zip(self.companies, self.subjects, strict=True):
            in_text = _mentions(result.text, company, subject)
            in_sources = _mentions(sources, company, subject)
            if self.thematic:
                if not (in_text or in_sources):
                    return False
            elif not (in_text and in_sources):
                return False
        # An explicit topic ("what happened to X's lawsuit?") needs more
        # than just the issuer name. Don't treat ordinary earnings questions
        # as keyword queries: sales and revenue, for example, are synonyms.
        topic = question if self.thematic else ""
        if not self.thematic and (match := re.search(r"['’]s\s+(.+)", question)):
            topic = match.group(1)
            if re.search(r"\b(?:quarter\w*|earnings|results|revenue|sales|stock|share|price|performance)\b", topic, re.I):
                topic = ""
        terms = _topics(topic)
        return (not self.thematic and not terms) or bool(terms & _topics(result.text + " " + titles))


async def event_scope(
    question: str, companies: list[ResearchIdeaCompany], subjects: tuple[str | None, ...],
    history: edgar.IssuerNames,
) -> EventScope | None:
    directory = await edgar.sec_listing_directory()
    named = edgar.named_issuers(question, directory)
    if not named.issubset({company.cik for company in companies}):
        return None
    for company, subject in zip(companies, subjects, strict=True):
        if subject is not None:
            if not subject.strip() or subject not in question or not _contains(question, subject):
                return None
            if not (company.ticker == subject.upper()
                    or edgar.current_issuer_name(company.ticker, company.cik, company.name, subject)
                    or await history.matches(company.ticker, company.cik, company.name, subject)):
                return None
            named.add(company.cik)
        elif _mentions(question, company, None):
            named.add(company.cik)
    if named and any(company.cik not in named for company in companies):
        return None
    return EventScope(companies, subjects, not named)
