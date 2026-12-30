"""50-question Research holdout. Run from backend: python -m tests.eval.research_holdout --live

Uses the regular scorecard. Public SEC identities (29 Dec 2026); all financial
periods, filings, amounts, price bars and news are fictional test inputs.
No live financial data or user questions. No model in the fixture check.
"""
import argparse
import asyncio
from contextlib import contextmanager
import json
from unittest.mock import patch

from app.schemas.research_idea import ResearchSource
from app.services import idea_research
from app.services.research_search import SearchResult
from tests.eval import research_evidence as evidence, research_runner as runner
from tests.eval.research_cases import CASES, Case, Expected, Replay

# Public directory snapshot. The first symbol is the expected listing.
ISSUERS = {
    823768: (["WM"], "WASTE MANAGEMENT INC", None),
    56873: (["KR"], "KROGER CO", None),
    936468: (["LMT"], "LOCKHEED MARTIN CORP", None),
    1286681: (["DPZ"], "DOMINOS PIZZA INC", None),
    92122: (["SO", "SOJC", "SONN", "SOMN", "SOJF", "SOJD", "SOJE"], "SOUTHERN CO", None),
    97476: (["TXN"], "TEXAS INSTRUMENTS INC", None),
    100517: (["UAL"], "United Airlines Holdings, Inc.", None),
    1048286: (["MAR"], "MARRIOTT INTERNATIONAL INC /MD/", None),
    1403161: (["V"], "VISA INC.", None),
    1048911: (["FDX"], "FEDEX CORP", None),
    1065280: (["NFLX"], "NETFLIX INC", None),
    37996: (["F", "F-PB", "F-PC", "F-PD"], "FORD MOTOR CO", None),
    1639920: (["SPOT"], "Spotify Technology S.A.", None),
    4962: (["AXP"], "AMERICAN EXPRESS CO", None),
    315189: (["DE"], "DEERE & CO", None),
    80424: (["PG"], "PROCTER & GAMBLE Co", None),
    797468: (["OXY", "OXY-WT"], "OCCIDENTAL PETROLEUM CORP /DE/", None),
    78003: (["PFE"], "PFIZER INC", None),
    1058090: (["CMG"], "CHIPOTLE MEXICAN GRILL INC", None),
    18230: (["CAT"], "CATERPILLAR INC", None),
    732712: (["VZ"], "VERIZON COMMUNICATIONS INC", None),
    31462: (["ECL"], "ECOLAB INC.", None),
    1035267: (["ISRG"], "INTUITIVE SURGICAL INC", None),
    1559720: (["ABNB"], "Airbnb, Inc.", None),
    27904: (["DAL"], "DELTA AIR LINES, INC.", None),
    1463101: (["ENPH"], "Enphase Energy, Inc.", None),
    27419: (["TGT"], "TARGET CORP", None),
    1585521: (["ZM"], "Zoom Communications, Inc.", "Zoom Video Communications, Inc."),
    796343: (["ADBE"], "ADOBE INC.", None),
    80661: (["PGR"], "PROGRESSIVE CORP/OH/", None),
    909832: (["COST"], "COSTCO WHOLESALE CORP /NEW", None),
    1341439: (["ORCL", "ORCL-PD"], "ORACLE CORP", None),
    2488: (["AMD"], "ADVANCED MICRO DEVICES INC", None),
    320187: (["NKE"], "NIKE, Inc.", None),
    1397187: (["LULU"], "lululemon athletica inc.", None),
    822416: (["PHM"], "PULTEGROUP INC/MI/", None),
    882184: (["DHI"], "HORTON D R INC /DE/", None),
    77476: (["PEP"], "PEPSICO INC", None),
    21344: (["KO"], "COCA COLA CO", None),
    101829: (["RTX"], "RTX Corp", "RAYTHEON TECHNOLOGIES CORP"),
    1156039: (["ELV"], "Elevance Health, Inc.", "Anthem, Inc."),
    882095: (["GILD"], "GILEAD SCIENCES, INC.", None),
    12927: (["BA", "BA-PA"], "BOEING CO", None),
    829224: (["SBUX"], "STARBUCKS CORP", None),
    1045609: (["PLD"], "Prologis, Inc.", None),
    1744489: (["DIS"], "Walt Disney Co", None),
    1652044: (["GOOG", "GOOGL", "GOOGN", "GOOGM"], "Alphabet Inc.", None),
    104169: (["WMT"], "Walmart Inc.", None),
    60667: (["LOW"], "LOWES COMPANIES INC", None),
    310158: (["MRK"], "Merck & Co., Inc.", None),
    1090727: (["UPS"], "UNITED PARCEL SERVICE INC", None),
    1108524: (["CRM"], "Salesforce, Inc.", None),
    1327567: (["PANW"], "Palo Alto Networks Inc", None),
}
IDENTITIES = {symbols[0]: (str(cik), name) for cik, (symbols, name, _) in ISSUERS.items()}

# One expected source or filing metric per question. Two tickers mean a comparison.
QUESTIONS = (
    ("WM", "revenue", "How much revenue did Waste Management bring in for all of 2024?"),
    ("KR", "net_income", "After all its expenses and taxes, how much did Kroger earn in fiscal 2024?"),
    ("LMT", "operating_income", "What was Lockheed Martin’s operating profit for 2024?"),
    ("DPZ", "revenue_growth", "How much did Domino’s total revenue grow or shrink in 2024 compared with 2023, in percentage terms?"),
    ("SO", "revenue", "What was Southern Company’s total revenue across all its businesses in 2024?"),
    ("TXN", "net_income", "What did Texas Instruments report as its bottom-line profit for 2024?"),
    ("UAL", "operating_income", "How much did United Airlines report in operating income for 2024?"),
    ("MAR", "revenue_growth", "What was the percentage change in Marriott International’s overall revenue from 2023 to 2024?"),
    ("V", "market", "What did a share of Visa cost at the most recent market close?"),
    ("FDX", "market", "What’s the last closing price you have for FedEx stock?"),
    ("NFLX", "web", "What was the biggest piece of news for Netflix investors in the past month?"),
    ("F", "web", "What moved Ford's share price over the past week?"),
    ("SPOT", "generated", "How does Spotify make money from people who listen for free?"),
    ("AXP", "generated", "When I pay with an American Express card, how does the company make money on that purchase?"),
    ("DE", "generated", "Besides selling tractors, what else does Deere do to make money?"),
    ("PG", "net_income", "How much profit did Procter & Gamble keep after taxes in fiscal 2024?"),
    ("OXY", "revenue", "What did Occidental Petroleum bring in from sales over the full 2024 fiscal year?"),
    ("PFE", "revenue_growth", "By what percentage did Pfizer’s revenue change in fiscal 2024 compared with the year before?"),
    ("CMG", "revenue", "How much revenue did all of Chipotle generate in fiscal 2024?"),
    ("CAT", "net_income", "What was Caterpillar’s bottom line for fiscal 2024, in dollars rather than per share?"),
    ("VZ", "revenue_growth", "Did Verizon’s top line grow or shrink in fiscal 2024, and by what percentage?"),
    ("ECL", "revenue", "What figure did Ecolab report for full-year net sales in 2024?"),
    ("ISRG", "net_income", "How much did Intuitive Surgical earn in fiscal 2024 after all expenses and taxes?"),
    ("ABNB", "market", "Where did Airbnb shares finish the last trading session?"),
    ("DAL", "market", "What was the latest regular-session closing price for DAL?"),
    ("ENPH", "market", "How much was one share of Enphase Energy worth at the most recent market close?"),
    ("TGT", "web", "How did Target’s stock react to its latest earnings report?"),
    ("ZM", "web", "What stood out in Zoom’s most recent quarterly results?"),
    ("ADBE", "generated", "When people pay Adobe, what are they typically paying for?"),
    ("PGR", "generated", "Besides collecting premiums, how does Progressive make money?"),
    ("COST", "operating_margin", "Costco operating margin, FY2024?"),
    ("ORCL", "operating_cash_flow", "Show me Oracle's cash flow from operations for fiscal year 2024."),
    ("AMD", "research_development", "How much did AMD spend on research and development in 2024?"),
    ("NKE LULU", "revenue", "Compare Nike and Lululemon sales for fiscal 2024."),
    ("PHM DHI", "net_income", "PHM vs DHI: net income, FY 2024"),
    ("PEP KO", "operating_margin", "What were the operating margins for PepsiCo and Coca-Cola in 2024?"),
    ("RTX", "revenue", "How much revenue did Raytheon Technologies Corp report for FY 2024?"),
    ("ELV", "net_income", "Anthem, Inc. — consolidated net profit in 2024?"),
    ("GILD", "free_cash_flow", "Give me Gilead Sciences’ 2024 free cash flow."),
    ("BA", "net_income", "What was Boeing’s net loss for the year ended 2024?"),
    ("SBUX", "market", "SBUX last close in USD"),
    ("PLD", "generated", "Who pays Prologis and what do they use the buildings for?"),
    ("CRM", "web", "Did Salesforce beat analysts’ sales estimates last quarter?"),
    ("PANW", "market", "What was the last closing price of Palo Alto Networks?"),
    ("DIS", "refused", "What was Disney’s theme park revenue in 2024?"),
    ("GOOG", "refused", "What was Alphabet’s latest closing share price?"),
    ("WMT", "refused", "Can I get Walmart’s revenue and operating income for fiscal 2024?"),
    ("LOW", "refused", "Show me Lowe's net income for both 2022 and 2024."),
    ("MRK", "refused", "How much revenue did Merck make from Keytruda alone in 2024?"),
    ("UPS", "refused", "What will UPS revenue be in 2030?"),
)

# These are deliberately NOT estimates or historical results for these companies.
CLOSES = {"V": "61.43", "FDX": "42.11", "ABNB": "31.20", "DAL": "26.34",
          "ENPH": "54.67", "SBUX": "19.91", "PANW": "32.12", "GOOG": "37.80", "GOOGL": "39.10"}
NEWS = {
    "NFLX": "Netflix announced new licensing agreements with independent studios.",
    "F": "Ford shares fell after the company warned of higher parts costs.",
    "TGT": "Target shares rose after it reported stronger demand for clothing.",
    "ZM": "Zoom highlighted stronger renewal rates among large customers.",
    "CRM": "Salesforce reported sales above analysts’ estimates.",
}
REFUSALS = {
    "DIS": "match that figure to a company",
    "GOOG": "which listing",
    "WMT": "one metric at a time",
    "LOW": "match that period",
    "MRK": "match that figure to a company",
    "UPS": "forecast or trade suggestion",
}

# USD millions. Supply negatives with company-wide data too: replying with
# those totals to a segment question must fail. Values vary by issuer.
FINANCIALS = {
    "WM": (350, 401, 31), "KR": (450, 503, 28), "LMT": (600, 710, 52),
    "DPZ": (200, 228, 18), "SO": (650, 751, 66), "TXN": (800, 805, 80),
    "UAL": (510, 538, 41), "MAR": (500, 485, 48), "PG": (390, 421, 35),
    "OXY": (440, 480, 62), "PFE": (500, 535, 29), "CMG": (900, 927, 56),
    "CAT": (830, 902, 72), "VZ": (400, 392, 39), "ECL": (700, 673, 28),
    "ISRG": (730, 812, 56), "COST": (460, 500, 23), "ORCL": (510, 586, 52),
    "AMD": (300, 332, 11), "NKE": (600, 624, 32), "LULU": (230, 271, 17),
    "PHM": (610, 641, 55), "DHI": (300, 325, 21), "PEP": (850, 900, 100),
    "KO": (650, 700, 81), "RTX": (230, 247, 17), "ELV": (320, 349, 19),
    "GILD": (420, 496, 27), "BA": (810, 770, -53), "DIS": (200, 241, 18),
    "WMT": (200, 262, 20), "LOW": (561, 534, 32), "MRK": (630, 683, 37),
    "UPS": (610, 677, 73),
}
EXTRA = {
    "OperatingIncomeLoss": {"LMT": 71, "UAL": 57, "COST": 40, "PEP": 135, "KO": 98, "WMT": 31},
    "ResearchAndDevelopmentExpense": {"AMD": 48},
    "NetCashProvidedByUsedInOperatingActivities": {"ORCL": 95, "GILD": 89},
    "PaymentsToAcquirePropertyPlantAndEquipment": {"GILD": 20},
}
# Independent expected outputs, not derived from the application or fixture calculations.
GOLD = {
    "WM": "revenue was $401 million", "KR": "net income was $28 million",
    "LMT": "operating profit was $71 million", "DPZ": "sales growth was 14.00%",
    "SO": "revenue was $751 million", "TXN": "net income was $80 million",
    "UAL": "operating profit was $57 million", "MAR": "sales growth was -3.00%",
    "PG": "net income was $35 million", "OXY": "revenue was $480 million",
    "PFE": "sales growth was 7.00%", "CMG": "revenue was $927 million",
    "CAT": "net income was $72 million", "VZ": "sales growth was -2.00%",
    "ECL": "revenue was $673 million", "ISRG": "net income was $56 million",
    "COST": "operating margin was 8.00%", "ORCL": "operating cash flow was $95 million",
    "AMD": "research and development was $48 million",
    "NKE": "revenue was $624 million", "LULU": "revenue was $271 million",
    "PHM": "net income was $55 million", "DHI": "net income was $21 million",
    "PEP": "operating margin was 15.00%", "KO": "operating margin was 14.00%",
    "RTX": "revenue was $247 million", "ELV": "net income was $19 million",
    "GILD": "free cash flow was $69 million", "BA": "net income was -$53 million",
}


def _case(symbols, target, question):
    tickers = symbols.split()
    ticker = tickers[0]
    ids = tuple((t, IDENTITIES[t][0]) for t in tickers)
    if target == "refused":
        expect = Expected("refused", refusal=REFUSALS[ticker])
    elif target == "generated":
        expect = Expected(target, ids)
    elif target == "web":
        expect = Expected(target, ids, (NEWS[ticker],), news_url=f"https://example.org/news/{ticker}")
    elif target == "market":
        expect = Expected(target, ids, (f"{ticker} closed at US${CLOSES[ticker]} per share on 20 Jun 2025.",))
    else:
        years = (2023, 2024) if target == "revenue_growth" else (2024,)
        sentences = tuple(f"{t}: {GOLD[t]} for the fiscal year ended 31 Dec 2024." for t in tickers)
        expect = Expected("filing", ids, sentences, years, metric=target)
    group = {"refused": "ambiguity"}.get(expect.mode, expect.mode)
    if len(tickers) > 1:
        group = "comparison"
    elif ticker in {"RTX", "ELV"}:
        group = "renamed"
    reply = Replay(runner._INTENT.get(expect.mode, "unsupported"),
                   tuple((t, IDENTITIES[t][1]) for t in tickers), expect.metric)
    return Case("-".join(tickers).lower(), group, question, reply, expect)


HOLDOUT = tuple(_case(*row) for row in QUESTIONS)
_BASE_SEC = evidence._sec_json


async def _sec(url):
    record = await _BASE_SEC(url)
    if "/companyfacts/" in url:
        cik = record["cik"]
        ticker = ISSUERS[cik][0][0]
        for tag, amounts in EXTRA.items():
            if ticker in amounts:
                fact = evidence._fact(cik, 2024, amounts[ticker])
                record["facts"]["us-gaap"][tag] = {"units": {"USD": [fact]}}
    return record


async def _news(question, *, retry=False, companies=()):
    ticker = next((t for t, target, q in QUESTIONS if q == question and target == "web"), None)
    if not ticker:
        raise ValueError("No matching test news")
    source = ResearchSource(title=f"{ticker} update", url=f"https://example.org/news/{ticker}")
    return SearchResult(text=NEWS[ticker], sources=[source], search_calls=1, input_tokens=0, output_tokens=0)


@contextmanager
def fixtures():
    with (
        patch.multiple(evidence, _ISSUERS=ISSUERS, _FINANCIALS=FINANCIALS, _CLOSES=CLOSES,
                       _sec_json=_sec, _news=_news),
        patch.object(runner, "REGISTERED_NAMES", {cik: name for cik, name in IDENTITIES.values()}),
    ):
        yield


async def check_inputs():
    """Verify the fixed sources with canonical requests, not the holdout wording."""
    assert len(HOLDOUT) == len({c.question.casefold() for c in HOLDOUT}) == 50
    assert len({c.id for c in HOLDOUT}) == 50
    assert not {c.question.casefold() for c in HOLDOUT} & {c.question.casefold() for c in CASES}
    assert not set(ISSUERS) & set(evidence._ISSUERS)
    assert sorted(s for tickers, _, _ in QUESTIONS for s in tickers.split()) == sorted(IDENTITIES)
    with fixtures():
        for case in HOLDOUT:
            if case.expect.mode not in {"filing", "market", "web"}:
                continue
            # Leave the original question untouched for news fixture indexing.
            question = case.question
            if case.expect.mode == "filing":
                metric = case.expect.metric.replace("_", " ").replace("research development", "research and development")
                names = " vs ".join(t for t, _ in case.expect.issuers)
                question = f"{names} {metric} FY2024"
            elif case.expect.mode == "market":
                question = f"{case.expect.issuers[0][0]} quote"
            probe = Case(case.id, case.group, question, case.replay, case.expect)
            row = await runner.evaluate(probe)
            assert not row["errors"], row


async def run_live():
    # Record only public outcome diagnostics. No model payloads, provider
    # exceptions or user data. Do not change the scorecard or provider limits.
    propose, explore = idea_research._openai, idea_research.explore_idea
    details = {}

    async def traced_proposal(prompt, system):
        reply = await propose(prompt, system)
        details.setdefault("first_proposal", reply.intent.model_dump())
        return reply

    async def traced_explore(question):
        details.clear()
        try:
            answer = await explore(question)
        except idea_research.UnsupportedIdea as refusal:
            details["reason"] = str(refusal)
            raise
        details["returned_tickers"] = [c.ticker for c in answer.companies]
        if answer.mode == "generated":
            details["explanation"] = answer.explanation
        return answer

    evaluate = runner.evaluate

    async def observed(case, *, live):
        row = await evaluate(case, live=live)
        row.update(details, question=case.question, metric=case.expect.metric)
        print(json.dumps(row), flush=True)
        return row

    with (
        fixtures(), patch.object(idea_research, "_openai", traced_proposal),
        patch.object(idea_research, "explore_idea", traced_explore),
        patch.object(runner, "evaluate", observed),
    ):
        return await runner.run(HOLDOUT, live=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Use the configured OpenAI model (paid)")
    args = parser.parse_args()
    asyncio.run(check_inputs())
    if args.live:
        report = asyncio.run(run_live())
        print(json.dumps(report))
        raise SystemExit(int(any(r["errors"] for r in report["cases"])))
    print("50 distinct questions, 53 new issuers. Fixed source checks passed.")
