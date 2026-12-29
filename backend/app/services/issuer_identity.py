"""SEC identifiers used to keep Research answers and filing comparisons on one issuer."""
import re


def normalize_cik(value: object) -> str | None:
    digits = str(value)
    if not (1 <= len(digits) <= 10 and digits.isascii() and digits.isdecimal()):
        return None
    return digits.lstrip("0") or None


def company_cik(company: tuple[str, dict] | None) -> str | None:
    """Check the ticker mapping against the issuer in the SEC response when present."""
    if not company:
        return None
    cik, facts = company
    issuer = normalize_cik(cik)
    return issuer if issuer and normalize_cik(facts.get("cik", cik)) == issuer else None


def filing_cik(url: str) -> str | None:
    """Read the issuer directory, not the accession (which can identify a filing agent)."""
    match = re.fullmatch(
        r"https://www\.sec\.gov/Archives/edgar/data/([0-9]{1,10})/[0-9]{18}/[\w.-]+\.html?", url,
    ) if isinstance(url, str) else None
    return normalize_cik(match[1]) if match else None


def saved_idea_cik(idea: dict, ticker: str, existing_cik: str | None = None) -> str | None:
    """Return None only when no issuer was recorded. Conflicting records are not a name fallback."""
    company = next((c for c in idea["companies"] if c["ticker"] == ticker), None)
    if not company:
        raise ValueError("No such company in the saved answer")
    issuers = {normalize_cik(value) for value in (existing_cik, company.get("cik")) if value is not None}
    if company.get("filing_url"):
        issuers.add(filing_cik(company["filing_url"]))
    if idea["mode"] == "filing":
        # Older comparisons have no explicit IDs. Don't use a different
        # company's citation if this ticker's is missing or ambiguous.
        filings = {
            filing_cik(source["url"]) for source in idea.get("sources") or []
            if len(idea["companies"]) == 1 or source["title"].startswith(ticker + " · ")
        }
        issuers.update(filings or {None})
    if None in issuers or len(issuers) > 1:
        raise ValueError("Conflicting issuers in saved answer")
    return next(iter(issuers), None)
