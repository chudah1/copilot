"""Offline by default: python -m scripts.search_comparison [--live] [--case ceg].

Compare public, historical events against independently selected filings. A
matching citation is not a correct answer: check the claim and period by hand.
This never reads user data, calls the monitoring job or ingests Google results.
"""
import argparse
import asyncio
from dataclasses import dataclass
import json
from time import perf_counter
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Case:
    question: str
    check: str
    filing: str
    issuer_domain: str
    investor_host: str | None = None


# Existing editorial references: idea_guides.py and business-stories.ts.
CASES = {
    "ceg": Case(
        "What did Constellation Energy report about the Crane restart and Microsoft in its 2025 annual report?",
        "Distinguish a power purchase agreement from a plant already delivering power.",
        "https://www.sec.gov/Archives/edgar/data/1868275/000186827526000032/ceg-20251231.htm",
        "constellationenergy.com",
        "constellationenergy.gcs-web.com",
    ),
    "cost": Case(
        "Why did Costco's membership fee income rise in the fiscal year ended August 2025?",
        "Look for both membership growth and the fee increase, not just renewals.",
        "https://www.sec.gov/Archives/edgar/data/909832/000090983225000101/cost-20250831.htm",
        "costco.com",
    ),
    "nvda": Case(
        "Which business drove Nvidia's revenue growth in the fiscal year ended January 2025?",
        "Check that data centre sales, not gaming, drove growth. Check the fiscal year.",
        "https://www.sec.gov/Archives/edgar/data/1045810/000104581025000023/nvda-20250126.htm",
        "nvidia.com",
    ),
}


def source_kind(case: Case, url: str) -> str:
    link = urlsplit(url)
    if link.scheme != "https" or not link.hostname or link.username is not None:
        return "other"
    if link.netloc in {"www.sec.gov", "sec.gov"} and link.path == urlsplit(case.filing).path:
        return "reference_filing"
    if link.hostname in {case.issuer_domain, case.investor_host} or link.hostname.endswith("." + case.issuer_domain):
        return "issuer_site"
    return "other"


async def _search(question: str):
    from app.services.idea_research import checked_news

    return await checked_news(question)


async def run(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Run paid OpenAI searches, one request per case.")
    parser.add_argument("--case", choices=CASES, help="Limit the run to one company.")
    args = parser.parse_args(argv)
    rows = []
    for key, case in CASES.items():
        if args.case and key != args.case:
            continue
        row = dict(case=key, question=case.question, manual_check=case.check, reference=case.filing)
        rows.append(row)
        if not args.live:
            continue
        start = perf_counter()
        try:
            result = await _search(case.question)
            if not result.sources:
                raise ValueError("No citations")
            row.update(
                answer=result.text, search_calls=result.search_calls,
                input_tokens=result.input_tokens, output_tokens=result.output_tokens,
                citations=[dict(title=s.title, url=s.url, kind=source_kind(case, s.url)) for s in result.sources],
            )
        except Exception as exc:
            # Never echo provider errors, request contents or credentials.
            row["error"] = type(exc).__name__
        row["elapsed_ms"] = round((perf_counter() - start) * 1000)

    report = {"live": args.live, "cases": rows}
    if args.live:
        report["coverage"] = {
            "attempts": len(rows),
            "with_citations": sum("citations" in row for row in rows),
            "with_reference_filing": sum(
                any(c["kind"] == "reference_filing" for c in row.get("citations", [])) for row in rows
            ),
        }
    print(json.dumps(report, indent=2))
    return int(any("error" in row for row in rows))


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
