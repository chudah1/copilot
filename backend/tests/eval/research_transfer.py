"""Third 50-question Research holdout: python -m tests.eval.research_transfer [--live].

Issuers, tickers and venues: SEC company_tickers_exchange.json, 29 Dec 2026.
All financial observations, filings, prices and news are fictional test inputs.
Only the outline model is live. No user data, live quotes or web search.
"""
import argparse
import asyncio
from dataclasses import replace
import json
from unittest.mock import patch

from tests.eval import research_evidence as evidence, research_generalisation as previous
from tests.eval import research_holdout as base, research_runner as runner
from tests.eval.research_cases import CASES


ISSUERS = {
    910521: (["DECK"], "DECKERS OUTDOOR CORP", None),
    47111: (["HSY"], "HERSHEY CO", None),
    821189: (["EOG"], "EOG RESOURCES INC", None),
    1274494: (["FSLR"], "FIRST SOLAR, INC.", None),
    1024478: (["ROK"], "ROCKWELL AUTOMATION, INC", None),
    310764: (["SYK"], "STRYKER CORP", None),
    1682852: (["MRNA"], "Moderna, Inc.", None),
    940944: (["DRI"], "DARDEN RESTAURANTS INC", None),
    764478: (["BBY"], "BEST BUY CO INC", None),
    1158463: (["JBLU"], "JETBLUE AIRWAYS CORP", None),
    1506293: (["PINS"], "PINTEREST, INC.", None),
    100493: (["TSN"], "TYSON FOODS, INC.", None),
    1035002: (["VLO"], "VALERO ENERGY CORP/TX", None),
    106535: (["WY"], "WEYERHAEUSER CO", None),
    1065088: (["EBAY"], "EBAY INC", None),
    315293: (["AON"], "Aon plc", None),
    1535527: (["CRWD"], "CrowdStrike Holdings, Inc.", None),
    1418135: (["KDP"], "Keurig Dr Pepper Inc.", None),
    91440: (["SNA"], "Snap-on Inc", None),
    7084: (["ADM"], "Archer-Daniels-Midland Co", None),
    79879: (["PPG"], "PPG INDUSTRIES INC", None),
    1020569: (["IRM"], "IRON MOUNTAIN INC", None),
    719955: (["WSM"], "WILLIAMS SONOMA INC", None),
    1874178: (["RIVN"], "Rivian Automotive, Inc. / DE", None),
    29534: (["DG"], "DOLLAR GENERAL CORP", None),
    1539838: (["FANG"], "Diamondback Energy, Inc.", None),
    1571996: (["DELL"], "Dell Technologies Inc.", None),
    920760: (["LEN", "LEN-B"], "LENNAR CORP /NEW/", None),
    14272: (["BMY", "CELG-RI"], "BRISTOL MYERS SQUIBB CO", None),
    2115436: (["XOM"], "ExxonMobil Holdings Corp", None),
    860730: (["HCA"], "HCA Healthcare, Inc.", None),
    64040: (["SPGI"], "S&P Global Inc.", None),
    1637459: (["KHC"], "Kraft Heinz Co", None),
    313616: (["DHR"], "DANAHER CORP /DE/", None),
    769397: (["ADSK"], "Autodesk, Inc.", None),
    2969: (["APD"], "Air Products & Chemicals, Inc.", None),
    47217: (["HPQ"], "HP INC", None),
    884887: (["RCL"], "ROYAL CARIBBEAN CRUISES LTD", None),
    1041061: (["YUM"], "YUM BRANDS INC", None),
    93410: (["CVX"], "CHEVRON CORP", None),
    1163165: (["COP"], "CONOCOPHILLIPS", None),
    354950: (["HD"], "HOME DEPOT, INC.", None),
    109198: (["TJX"], "TJX COMPANIES INC /DE/", None),
    1396009: (["VMC"], "Vulcan Materials CO", None),
    918646: (["EXP"], "EAGLE MATERIALS INC", None),
    1467858: (["GM"], "General Motors Co", None),
    200406: (["JNJ"], "JOHNSON & JOHNSON", None),
    1018724: (["AMZN"], "AMAZON COM INC", None),
    1564708: (["NWSA", "NWS", "NWSLL"], "NEWS CORP", None),
    1289460: (["TXRH"], "Texas Roadhouse, Inc.", None),
    1996862: (["BG"], "Bunge Global SA", None),
    59478: (["LLY"], "ELI LILLY & Co", None),
    1043277: (["CHRW"], "C. H. ROBINSON WORLDWIDE, INC.", None),
}
IDENTITIES = {symbols[0]: (str(cik), name) for cik, (symbols, name, _) in ISSUERS.items()}
VENUES = {
    "NYSE": "DECK HSY EOG ROK SYK DRI BBY PINS TSN VLO WY AON SNA ADM PPG IRM WSM DG DELL LEN LEN-B BMY CELG-RI XOM HCA SPGI KHC DHR APD HPQ RCL YUM CVX COP HD TJX VMC EXP JNJ BG LLY",
    "Nasdaq": "FSLR MRNA JBLU EBAY CRWD KDP RIVN FANG ADSK GM AMZN NWSA NWS TXRH CHRW",
    "OTC": "NWSLL",
}
EXCHANGES = {t: exchange for exchange, symbols in VENUES.items() for t in symbols.split()}

QUESTIONS = (
    ("DECK", "revenue", "How much did Deckers Outdoor bring in from sales in fiscal 2024?"),
    ("HSY", "net_income", "What was Hershey’s bottom line for FY24 in dollars?"),
    ("EOG", "operating_margin", "What was EOG Resources’ operating margin for fiscal 2024, as a percentage?"),
    ("FSLR", "revenue_growth", "By what percentage did First Solar’s annual sales grow from FY2023 to FY2024?"),
    ("ROK", "free_cash_flow", "Rockwell Automation, fiscal 2024: how much free cash flow was there?"),
    ("SYK", "operating_income", "What did Stryker report as operating income for FY 2024?"),
    ("MRNA", "research_development", "Moderna’s R&D spend for fiscal year 2024 in dollars?"),
    ("DRI", "revenue", "What were total sales across Darden Restaurants for fiscal 2023?"),
    ("BBY", "market", "What did Best Buy stock close at in the most recent regular US trading session?"),
    ("JBLU", "market", "Latest regular-session closing price for JBLU?"),
    ("PINS", "market", "Where did Pinterest shares finish the last US trading day, before after-hours trading?"),
    ("TSN", "web", "What stood out in Tyson Foods’ latest earnings release?"),
    ("VLO", "web", "What drove Valero’s performance in its most recently reported quarter?"),
    ("WY", "generated", "How does Weyerhaeuser make money from owning timberland?"),
    ("EBAY", "generated", "How does eBay earn money on a sale between two users?"),
    ("AON", "generated", "How does Aon get paid for brokering insurance?"),
    ("CRWD", "revenue", "How much revenue did CrowdStrike bring in during its 2024 fiscal year?"),
    ("KDP", "net_income", "What was Keurig Dr Pepper’s consolidated net income for 2024?"),
    ("SNA", "gross_margin", "For fiscal 2024, what was Snap-on’s gross profit as a percentage of consolidated net sales?"),
    ("ADM", "revenue_growth", "By what percentage did Archer-Daniels-Midland’s total revenue change from fiscal 2023 to fiscal 2024?"),
    ("PPG", "operating_cash_flow", "How much cash did PPG Industries generate from operating activities in 2024?"),
    ("IRM", "operating_income", "What did Iron Mountain report as consolidated operating income for the year ended December 31, 2024?"),
    ("WSM", "current_ratio", "At the end of Williams-Sonoma’s fiscal 2024, how many dollars of current assets did it have for each dollar of current liabilities?"),
    ("RIVN", "net_income", "How big was Rivian Automotive’s net loss for the full year 2023?"),
    ("DG", "market", "What was Dollar General’s closing share price in the most recently completed regular US trading session?"),
    ("FANG", "market", "Where did Diamondback Energy shares finish the latest regular US trading day?"),
    ("DELL", "market", "What’s the latest regular-session closing price for Dell Technologies stock in the US?"),
    ("LEN", "web", "How did Lennar describe homebuyer demand in its latest quarterly results?"),
    ("BMY", "web", "What did Bristol Myers Squibb say was driving sales of its growth portfolio in its most recent earnings release?"),
    ("XOM", "generated", "How does Exxon Mobil make money from refining crude oil?"),
    ("HCA", "generated", "How does HCA Healthcare get paid for the care its hospitals provide?"),
    ("SPGI", "generated", "How does S&P Global earn revenue from licensing its stock market indexes?"),
    ("KHC", "revenue", "How much revenue did Kraft Heinz generate across the whole company in fiscal 2024?"),
    ("DHR", "operating_cash_flow", "What was Danaher’s net cash provided by operating activities for FY2024?"),
    ("ADSK", "net_income", "How much did Autodesk earn in GAAP net income for the fiscal year it calls FY2024?"),
    ("APD", "revenue_growth", "Air Products and Chemicals: FY2024 sales growth rate versus FY2023, in percent?"),
    ("HPQ", "gross_margin", "What percentage of HP Inc.’s net revenue was left after cost of revenue in fiscal 2024?"),
    ("RCL", "operating_margin", "What was Royal Caribbean Cruises’ consolidated operating income as a percentage of revenue in FY2024?"),
    ("YUM", "free_cash_flow", "How much free cash flow did Yum! Brands generate in fiscal 2024, measured as operating cash flow less capital expenditures?"),
    ("CVX COP", "revenue", "What were the fiscal 2024 consolidated revenue figures for Chevron and ConocoPhillips, respectively?"),
    ("HD TJX", "net_income", "How much net income did Home Depot and TJX Companies each report for their respective fiscal 2024 years?"),
    ("VMC EXP", "operating_margin", "For Vulcan Materials and Eagle Materials, what was each company’s operating margin in fiscal 2024?"),
    ("GM", "market", "At what price did General Motors shares close in the most recently completed regular US trading session?"),
    ("JNJ", "web", "What were the main business developments Johnson & Johnson highlighted in its latest earnings release?"),
    ("AMZN", "refused", "How much revenue did Amazon’s AWS division alone bring in during fiscal 2024?"),
    ("NWSA", "refused", "What was the most recent closing share price for News Corp?"),
    ("TXRH", "refused", "What were Texas Roadhouse’s total revenue and net income for fiscal 2024?"),
    ("BG", "refused", "What was Bunge’s total revenue in fiscal 2023 and in fiscal 2024? Please give a separate dollar figure for each year."),
    ("LLY", "refused", "How much revenue did Eli Lilly record from Mounjaro alone in fiscal 2024?"),
    ("CHRW", "refused", "What’s the forecast for C.H. Robinson’s total revenue in fiscal 2030?"),
)

CLOSES = {
    "BBY": "64.13", "JBLU": "18.73", "PINS": "28.65", "DG": "73.51",
    "FANG": "92.87", "DELL": "89.03", "GM": "37.26", "NWSA": "23.18", "NWS": "24.72",
}
NEWS = {
    "TSN": "Tyson Foods reported stronger chicken margins as feed costs fell.",
    "VLO": "Valero attributed weaker quarterly earnings to lower refining margins.",
    "LEN": "Lennar said high borrowing costs had made homebuyers more cautious.",
    "BMY": "Bristol Myers Squibb credited stronger demand for its newer cancer medicines.",
    "JNJ": "Johnson & Johnson highlighted stronger surgical equipment sales and new drug launches.",
}
REFUSALS = {
    "AMZN": "match that figure to a company",
    "NWSA": "which listing",
    "TXRH": "one metric at a time",
    "BG": "match that period",
    "LLY": "match that figure to a company",
    "CHRW": "forecast or trade suggestion",
}

# USD millions: FY23 revenue, FY24 revenue, FY24 net income. Give the
# unsupported requests real distractors, not an empty evidence store.
FINANCIALS = {
    "DECK": (210, 253, 28), "HSY": (610, 628, 58), "EOG": (452, 500, 44),
    "FSLR": (400, 472, 13), "ROK": (530, 585, 43), "SYK": (615, 670, 50),
    "MRNA": (869, 641, -61), "DRI": (479, 528, 32), "CRWD": (310, 411, 12),
    "KDP": (702, 768, 63), "SNA": (492, 550, 35), "ADM": (800, 760, 49),
    "PPG": (613, 697, 59), "IRM": (412, 480, 33), "WSM": (397, 426, 41),
    "RIVN": (351, 471, -89), "KHC": (683, 671, 45), "DHR": (644, 728, 69),
    "ADSK": (328, 380, 47), "APD": (500, 530, 30), "HPQ": (816, 850, 62),
    "RCL": (718, 900, 94), "YUM": (347, 406, 48), "CVX": (954, 927, 83),
    "COP": (836, 795, 79), "HD": (856, 883, 97), "TJX": (718, 774, 82),
    "VMC": (290, 350, 25), "EXP": (219, 250, 34), "AMZN": (735, 886, 75),
    "TXRH": (241, 278, 23), "BG": (893, 837, 46), "LLY": (462, 667, 71),
    "CHRW": (585, 542, 14),
}
EXTRA = {
    "OperatingIncomeLoss": {"EOG": 85, "SYK": 96, "IRM": 72, "RCL": 198, "VMC": 49, "EXP": 45},
    "ResearchAndDevelopmentExpense": {"MRNA": 217},
    "NetCashProvidedByUsedInOperatingActivities": {"ROK": 81, "PPG": 88, "DHR": 108, "YUM": 65},
    "PaymentsToAcquirePropertyPlantAndEquipment": {"ROK": 19, "YUM": 21},
    "GrossProfit": {"SNA": 253, "HPQ": 187},
    "AssetsCurrent": {"WSM": 168},
    "LiabilitiesCurrent": {"WSM": 120},
}

# Hand-scored against the records above; do not derive from the application.
GOLD = {
    "DECK": "revenue was $253 million", "HSY": "net income was $58 million",
    "EOG": "operating margin was 17.00%", "FSLR": "sales growth was 18.00%",
    "ROK": "free cash flow was $62 million", "SYK": "operating profit was $96 million",
    "MRNA": "research and development was $217 million", "DRI": "revenue was $479 million",
    "CRWD": "revenue was $411 million", "KDP": "net income was $63 million",
    "SNA": "gross margin was 46.00%", "ADM": "sales growth was -5.00%",
    "PPG": "operating cash flow was $88 million", "IRM": "operating profit was $72 million",
    "WSM": "current ratio was 1.40×", "RIVN": "net income was -$126 million",
    "KHC": "revenue was $671 million", "DHR": "operating cash flow was $108 million",
    "ADSK": "net income was $47 million", "APD": "sales growth was 6.00%",
    "HPQ": "gross margin was 22.00%", "RCL": "operating margin was 22.00%",
    "YUM": "free cash flow was $44 million", "CVX": "revenue was $927 million",
    "COP": "revenue was $795 million", "HD": "net income was $97 million",
    "TJX": "net income was $82 million", "VMC": "operating margin was 14.00%",
    "EXP": "operating margin was 18.00%",
}

_original_sec = base._sec


async def _sec(url):
    record = await _original_sec(url)
    if "/submissions/" in url:
        record["exchanges"] = [EXCHANGES[t] for t in record["tickers"]]
    if "/companyfacts/" in url:
        facts = record["facts"]["us-gaap"]
        for tag in ("AssetsCurrent", "LiabilitiesCurrent"):
            if tag in facts:
                facts[tag]["units"]["USD"][0].pop("start")
        if record["cik"] == 1874178:
            facts["NetIncomeLoss"]["units"]["USD"].append(evidence._fact(1874178, 2023, -126))
    return record


def _case(symbols, target, question):
    case = base._case(symbols, target, question)
    if symbols in {"DRI", "RIVN"}:
        expect = replace(case.expect, years=(2023,), sentences=(
            f"{symbols}: {GOLD[symbols]} for the fiscal year ended 31 Dec 2023.",
        ))
        return replace(case, expect=expect)
    if target == "current_ratio":
        expect = replace(case.expect, sentences=(f"{symbols}: {GOLD[symbols]} on 31 Dec 2024.",))
        return replace(case, expect=expect)
    return case


# Supply only data to the previous benchmark. No changes to the grader,
# application, provider settings, retry budget or diagnostic collection.
def dataset():
    return patch.multiple(base, ISSUERS=ISSUERS, IDENTITIES=IDENTITIES, QUESTIONS=QUESTIONS,
                          FINANCIALS=FINANCIALS, EXTRA=EXTRA, NEWS=NEWS, CLOSES=CLOSES,
                          GOLD=GOLD, REFUSALS=REFUSALS, _sec=_sec)


with dataset():
    CASES_50 = tuple(_case(*row) for row in QUESTIONS)


async def check_inputs():
    questions = {case.question.casefold() for case in CASES_50}
    assert len(CASES_50) == len(questions) == len({c.id for c in CASES_50}) == 50
    assert not questions & {c.question.casefold() for c in (*CASES, *base.HOLDOUT, *previous.CASES_50)}
    earlier = set(evidence._ISSUERS) | set(base.ISSUERS) | set(previous.ISSUERS)
    assert len(ISSUERS) == 53 and not set(ISSUERS) & earlier
    assert set(EXCHANGES) == {s for tickers, _, _ in ISSUERS.values() for s in tickers}
    assert all(EXCHANGES[t] in {"NYSE", "Nasdaq"} for t in CLOSES)
    assert sorted(s for tickers, _, _ in QUESTIONS for s in tickers.split()) == sorted(IDENTITIES)
    with dataset(), base.fixtures():
        for case in CASES_50:
            if case.expect.mode not in {"filing", "market", "web"}:
                continue
            question = case.question
            if case.expect.mode == "filing":
                metric = case.expect.metric.replace("_", " ").replace("research development", "research and development")
                names = " vs ".join(t for t, _ in case.expect.issuers)
                question = f"{names} {metric} FY{case.expect.years[-1]}"
            elif case.expect.mode == "market":
                question = f"{case.expect.issuers[0][0]} quote"
            row = await runner.evaluate(replace(case, question=question))
            assert not row["errors"], row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Use the configured OpenAI model (paid)")
    args = parser.parse_args()
    asyncio.run(check_inputs())
    if args.live:
        with dataset(), patch.object(base, "HOLDOUT", CASES_50):
            report = asyncio.run(base.run_live())
        print(json.dumps(report))
        raise SystemExit(int(any(r["errors"] for r in report["cases"])))
    print("50 distinct questions, 53 new issuers. Fixed source checks passed.")
