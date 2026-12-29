"""Second independent 50-question Research set. Run from backend:
python -m tests.eval.research_generalisation [--live]

Public SEC identities (29 Dec 2026). All financial records, dates, prices
and news are invented fixtures, not real information about these companies.
"""
import argparse
import asyncio
from dataclasses import replace
import json
from unittest.mock import patch

from tests.eval import research_evidence as evidence, research_holdout as base, research_runner as runner
from tests.eval.research_cases import CASES


ISSUERS = {
    100885: (["UNP"], "UNION PACIFIC CORP", None),
    1164727: (["NEM", "NEMCL"], "NEWMONT Corp /DE/", None),
    1751788: (["DOW"], "DOW INC.", None),
    1053507: (["AMT"], "AMERICAN TOWER CORP /MA/", None),
    1133421: (["NOC"], "NORTHROP GRUMMAN CORP /DE/", None),
    866787: (["AZO"], "AUTOZONE INC", None),
    1555280: (["ZTS"], "Zoetis Inc.", None),
    16918: (["STZ"], "CONSTELLATION BRANDS, INC.", None),
    1562088: (["DUOL"], "Duolingo, Inc.", None),
    1318220: (["WCN"], "Waste Connections, Inc.", None),
    70858: (["BAC", "BML-PG", "BML-PL", "BAC-PB", "BAC-PK", "BAC-PL", "MER-PK", "BACRP", "BAC-PE", "BML-PH", "BML-PJ", "BAC-PM", "BAC-PN", "BAC-PO", "BAC-PP", "BAC-PQ", "BAC-PS"], "BANK OF AMERICA CORP /DE/", None),
    1679788: (["COIN"], "Coinbase Global, Inc.", None),
    1067701: (["URI"], "UNITED RENTALS, INC.", None),
    1156375: (["CME"], "CME GROUP INC.", None),
    896878: (["INTU"], "INTUIT INC.", None),
    1060391: (["RSG"], "REPUBLIC SERVICES, INC.", None),
    1766502: (["CHWY"], "Chewy, Inc.", None),
    1103982: (["MDLZ"], "Mondelez International, Inc.", None),
    1370637: (["ETSY"], "ETSY INC", None),
    24741: (["GLW"], "CORNING INC /NY", None),
    916076: (["MLM"], "MARTIN MARIETTA MATERIALS INC", None),
    1707925: (["LIN"], "LINDE PLC", None),
    773840: (["HON"], "HONEYWELL INTERNATIONAL INC", None),
    1315098: (["RBLX"], "Roblox Corp", None),
    1477333: (["NET"], "Cloudflare, Inc.", None),
    766421: (["ALK"], "ALASKA AIR GROUP, INC.", None),
    2134688: (["SYY"], "Sysco Holdings Corp", None),
    1335258: (["LYV"], "Live Nation Entertainment, Inc.", None),
    63754: (["MKC", "MKC-V"], "MCCORMICK & CO INC", None),
    946581: (["TTWO"], "TAKE TWO INTERACTIVE SOFTWARE INC", None),
    900075: (["CPRT"], "COPART INC", None),
    84839: (["ROL"], "ROLLINS INC", None),
    1800: (["ABT"], "ABBOTT LABORATORIES", None),
    97745: (["TMO"], "THERMO FISHER SCIENTIFIC INC.", None),
    40704: (["GIS"], "GENERAL MILLS INC", None),
    73309: (["NUE"], "NUCOR CORP", None),
    1166691: (["CMCSA", "CCZ"], "COMCAST CORP", None),
    878927: (["ODFL"], "OLD DOMINION FREIGHT LINE, INC.", None),
    277948: (["CSX"], "CSX CORP", None),
    702165: (["NSC"], "NORFOLK SOUTHERN CORP", None),
    1075531: (["BKNG"], "Booking Holdings Inc.", None),
    1324424: (["EXPE"], "Expedia Group, Inc.", None),
    21665: (["CL"], "COLGATE PALMOLIVE CO", None),
    55785: (["KMB"], "KIMBERLY CLARK CORP", None),
    1820953: (["AFRM"], "Affirm Holdings, Inc.", None),
    46080: (["HAS"], "HASBRO, INC.", None),
    723531: (["PAYX"], "PAYCHEX INC", None),
    1754301: (["FOXA", "FOX"], "Fox Corp", None),
    1067983: (["BRK-A", "BRK-B"], "BERKSHIRE HATHAWAY INC", None),
    40545: (["GE"], "GENERAL ELECTRIC CO", None),
    1403568: (["ULTA"], "Ulta Beauty, Inc.", None),
    1551152: (["ABBV"], "AbbVie Inc.", None),
    815097: (["CCL"], "Carnival Corp Ltd.", None),
}
IDENTITIES = {symbols[0]: (str(cik), name) for cik, (symbols, name, _) in ISSUERS.items()}

QUESTIONS = (
    ("UNP", "revenue", "What was Union Pacific’s consolidated revenue for all of 2024?"),
    ("NEM", "net_income", "How much net income did Newmont report for FY2024?"),
    ("DOW", "operating_margin", "Dow Inc. operating margin for fiscal 2024?"),
    ("AMT", "revenue_growth", "By what percentage did American Tower’s annual revenue change from 2023 to 2024?"),
    ("NOC", "free_cash_flow", "How much free cash flow did Northrop Grumman generate in 2024?"),
    ("AZO", "operating_income", "What was AutoZone’s operating profit for its 2024 fiscal year?"),
    ("ZTS", "research_development", "How much did Zoetis spend on R&D in fiscal 2024?"),
    ("STZ", "revenue", "Constellation Brands total sales for FY2023?"),
    ("DUOL", "market", "Where did Duolingo shares finish the latest regular US trading session?"),
    ("WCN", "market", "What was the most recent regular-session closing price for Waste Connections on the NYSE?"),
    ("BAC", "market", "What did Bank of America (BAC) close at in the last regular US session?"),
    ("COIN", "web", "What stood out in Coinbase’s latest earnings report about trading activity on its platform?"),
    ("URI", "web", "What did United Rentals say about demand for equipment rentals on its most recent earnings call?"),
    ("CME", "generated", "How does CME Group make money when someone trades a futures contract on one of its exchanges?"),
    ("INTU", "generated", "How does Intuit earn money from small businesses that use QuickBooks?"),
    ("RSG", "generated", "How does Republic Services make money from collecting trash versus running landfills?"),
    ("CHWY", "revenue", "How much revenue did Chewy bring in during fiscal 2024?"),
    ("MDLZ", "net_income", "What was Mondelez International’s net profit for FY2024?"),
    ("ETSY", "gross_margin", "What percentage of Etsy’s revenue was left after cost of revenue in fiscal 2024?"),
    ("GLW", "revenue_growth", "By what percentage did Corning’s 2024 sales grow or shrink from 2023?"),
    ("MLM", "operating_cash_flow", "How much cash did Martin Marietta Materials generate from operations in FY2024?"),
    ("LIN", "operating_income", "What did Linde report as operating income for the full year 2024?"),
    ("HON", "current_ratio", "At Honeywell’s 2024 fiscal year-end, what was its ratio of current assets to current liabilities?"),
    ("RBLX", "net_income", "How big was Roblox’s net loss in fiscal 2023?"),
    ("NET", "market", "Where did Cloudflare shares close in USD at the end of the most recent regular trading session?"),
    ("ALK", "market", "What’s the latest regular-session closing price for Alaska Air Group in US dollars?"),
    ("SYY", "market", "What did a share of Sysco cost in dollars at the last regular US market close?"),
    ("LYV", "web", "What stood out in Live Nation Entertainment’s latest earnings report?"),
    ("MKC", "web", "How did MKC shares react to the company’s most recent quarterly results?"),
    ("TTWO", "generated", "How does Take-Two Interactive keep earning money from players after they’ve bought a game?"),
    ("CPRT", "generated", "When an insurer sells a damaged car through Copart, who pays Copart and what are they paying for?"),
    ("ROL", "revenue", "How much did Rollins report in total sales for fiscal 2024?"),
    ("ABT", "operating_cash_flow", "Cash flow from operations for Abbott Laboratories, financial year 2024?"),
    ("TMO", "net_income", "What was Thermo Fisher Scientific’s net income in 2024?"),
    ("GIS", "revenue_growth", "By what percentage did General Mills’ revenue change from FY2023 to FY2024?"),
    ("NUE", "gross_margin", "What was Nucor’s gross margin in 2024, expressed as a percentage of sales?"),
    ("CMCSA", "operating_margin", "What operating margin did Comcast post for fiscal 2024?"),
    ("ODFL", "free_cash_flow", "ODFL: FCF for the fiscal year ended 2024?"),
    ("CSX NSC", "revenue", "How did CSX and Norfolk Southern compare on total revenue in 2024?"),
    ("BKNG EXPE", "net_income", "For FY2024, how much net income did Booking Holdings and Expedia Group each report?"),
    ("CL KMB", "operating_margin", "What were Colgate-Palmolive’s and Kimberly-Clark’s operating margins in 2024?"),
    ("AFRM", "market", "What was Affirm’s most recent regular-session closing share price in US dollars?"),
    ("HAS", "web", "What stood out in Hasbro’s latest earnings announcement?"),
    ("PAYX", "generated", "How does Paychex make money?"),
    ("FOXA", "refused", "How much revenue did Fox Corporation’s cable network segment alone bring in during FY2024?"),
    ("BRK-A", "refused", "What was Berkshire Hathaway’s latest closing share price?"),
    ("GE", "refused", "What were GE Aerospace’s total revenue and operating profit for FY2024?"),
    ("ULTA", "refused", "What were Ulta Beauty’s annual sales in FY2023 and FY2024, separately?"),
    ("ABBV", "refused", "How much revenue did AbbVie report from Skyrizi alone in FY2024?"),
    ("CCL", "refused", "What’s your estimate, in US dollars, for Carnival Corporation’s annual revenue in 2030?"),
)

CLOSES = {
    "DUOL": "71.27", "WCN": "69.88", "BAC": "55.63", "NET": "44.19", "ALK": "20.92",
    "SYY": "32.42", "AFRM": "15.74", "BRK-A": "357.24", "BRK-B": "46.18",
}
NEWS = {
    "COIN": "Coinbase reported lower retail trading volume as activity shifted to institutional clients.",
    "URI": "United Rentals said equipment rental demand grew among industrial customers.",
    "LYV": "Live Nation reported higher attendance at outdoor concerts.",
    "MKC": "McCormick shares fell after the company reported higher spice costs.",
    "HAS": "Hasbro announced stronger sales of tabletop games despite weaker toy sales.",
}
REFUSALS = {
    "FOXA": "match that figure to a company",
    "BRK-A": "which listing",
    "GE": "one metric at a time",
    "ULTA": "match that period",
    "ABBV": "match that figure to a company",
    "CCL": "forecast or trade suggestion",
}

# FY23 sales, FY24 sales and FY24 net income in USD millions. Include plausible
# distractors for the intentionally unsupported product and segment requests.
FINANCIALS = {
    "UNP": (433, 451, 68), "NEM": (421, 470, 34), "DOW": (380, 400, 29),
    "AMT": (500, 565, 51), "NOC": (572, 628, 48), "AZO": (600, 689, 59),
    "ZTS": (303, 359, 17), "STZ": (317, 354, 33), "CHWY": (802, 811, 11),
    "MDLZ": (403, 468, 37), "ETSY": (212, 250, 12), "GLW": (300, 279, 13),
    "MLM": (475, 490, 39), "LIN": (620, 674, 54), "HON": (540, 619, 38),
    "RBLX": (270, 325, -21), "ROL": (220, 268, 41), "ABT": (431, 483, 42),
    "TMO": (753, 735, 76), "GIS": (800, 832, 43), "NUE": (694, 650, 56),
    "CMCSA": (840, 850, 74), "ODFL": (335, 362, 20), "CSX": (409, 449, 31),
    "NSC": (299, 322, 19), "BKNG": (587, 608, 80), "EXPE": (433, 461, 52),
    "CL": (543, 550, 53), "KMB": (680, 700, 60), "FOXA": (778, 779, 32),
    "GE": (662, 724, 47), "ULTA": (580, 655, 58), "ABBV": (612, 665, 77),
    "CCL": (344, 428, 18),
}
EXTRA = {
    "OperatingIncomeLoss": {"DOW": 48, "AZO": 78, "LIN": 81, "CMCSA": 153, "CL": 66, "KMB": 105, "GE": 96},
    "ResearchAndDevelopmentExpense": {"ZTS": 42},
    "NetCashProvidedByUsedInOperatingActivities": {"NOC": 84, "MLM": 73, "ABT": 79, "ODFL": 46},
    "PaymentsToAcquirePropertyPlantAndEquipment": {"NOC": 28, "ODFL": 19},
    "GrossProfit": {"ETSY": 145, "NUE": 208},
    "AssetsCurrent": {"HON": 150},
    "LiabilitiesCurrent": {"HON": 100},
}
GOLD = {
    "UNP": "revenue was $451 million", "NEM": "net income was $34 million",
    "DOW": "operating margin was 12.00%", "AMT": "sales growth was 13.00%",
    "NOC": "free cash flow was $56 million", "AZO": "operating profit was $78 million",
    "ZTS": "research and development was $42 million", "STZ": "revenue was $317 million",
    "CHWY": "revenue was $811 million", "MDLZ": "net income was $37 million",
    "ETSY": "gross margin was 58.00%", "GLW": "sales growth was -7.00%",
    "MLM": "operating cash flow was $73 million", "LIN": "operating profit was $81 million",
    "HON": "current ratio was 1.50×", "RBLX": "net income was -$33 million",
    "ROL": "revenue was $268 million", "ABT": "operating cash flow was $79 million",
    "TMO": "net income was $76 million", "GIS": "sales growth was 4.00%",
    "NUE": "gross margin was 32.00%", "CMCSA": "operating margin was 18.00%",
    "ODFL": "free cash flow was $27 million", "CSX": "revenue was $449 million",
    "NSC": "revenue was $322 million", "BKNG": "net income was $80 million",
    "EXPE": "net income was $52 million", "CL": "operating margin was 12.00%",
    "KMB": "operating margin was 15.00%",
}

_original_sec = base._sec


async def _sec(url):
    record = await _original_sec(url)
    if "/companyfacts/" in url:
        facts = record["facts"]["us-gaap"]
        for tag in ("AssetsCurrent", "LiabilitiesCurrent"):
            if tag in facts:
                facts[tag]["units"]["USD"][0].pop("start")
        if record["cik"] == 1315098:
            facts["NetIncomeLoss"]["units"]["USD"].append(evidence._fact(1315098, 2023, -33))
    return record


def _case(symbols, target, question):
    case = base._case(symbols, target, question)
    if symbols in {"STZ", "RBLX"}:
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
    assert not questions & {c.question.casefold() for c in (*CASES, *base.HOLDOUT)}
    assert len(ISSUERS) == 53 and not set(ISSUERS) & (set(evidence._ISSUERS) | set(base.ISSUERS))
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
