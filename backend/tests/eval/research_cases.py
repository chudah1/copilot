"""Public questions and hand-authored expectations, independent of the router."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Replay:
    """What a provider might propose, including mistakes the service must catch."""
    kind: str
    companies: tuple[tuple[str, str], ...]
    metric: str | None = None
    prose: str = "Customers pay for equipment and ongoing support."
    event_subjects: tuple[str | None, ...] | None = None


@dataclass(frozen=True)
class Expected:
    mode: str
    issuers: tuple[tuple[str, str], ...] = ()
    sentences: tuple[str, ...] = ()
    years: tuple[int, ...] = ()
    refusal: str = ""
    metric: str | None = None
    news_url: str | None = None


@dataclass(frozen=True)
class Case:
    id: str
    group: str
    question: str
    replay: Replay
    expect: Expected
    # Synthetic listings and injected bad replies aren't live-model benchmarks.
    offline_only: bool = False


AXON = ("AXON", "Axon Enterprise, Inc.")
BLOCK = ("XYZ", "Block, Inc.")
META = ("META", "Meta Platforms, Inc.")
FAST = ("FAST", "Fastenal Co")
WAT = ("WAT", "Waters Corp")
AAPL = ("AAPL", "Apple Inc.")


def _sales(ticker: str, cik: str, millions: int) -> Expected:
    return Expected("filing", ((ticker, cik),), (
        f"{ticker}: revenue was ${millions} million for the fiscal year ended 31 Dec 2024.",
    ), (2024,), metric="revenue")


_AXON_SALES = _sales("AXON", "1069183", 125)
_BLOCK_SALES = _sales("XYZ", "1512673", 240)
_FAST_SALES = _sales("FAST", "815556", 480)
_WHOLE_COMPANY = Expected("refused", refusal="meant the whole company")

CASES = (
    Case("waters-profit", "issuer", "What was Waters Corp's net profit in 2024?",
         Replay("explanation", (WAT,)), Expected("filing", (("WAT", "1000697"),),
         ("WAT: net income was $50 million for the fiscal year ended 31 Dec 2024.",), (2024,), metric="net_income")),
    Case("fastenal-name", "issuer", "Fastenal sales in FY2024",
         Replay("filing", (FAST,), "revenue"), _FAST_SALES),
    Case("fast-ticker", "issuer", "What was FAST revenue in 2024?",
         Replay("explanation", (FAST,)), _FAST_SALES),
    Case("reversed-comparison", "issuer", "Compare Axon Enterprise and Block revenue in 2024",
         Replay("filing", (BLOCK, AXON), "revenue"),
         Expected("filing", _AXON_SALES.issuers + _BLOCK_SALES.issuers,
                  _AXON_SALES.sentences + _BLOCK_SALES.sentences, (2024,), metric="revenue")),
    Case("taser-legal", "renamed", "What were TASER International Inc.’s sales in FY2024?",
         Replay("filing", (("AXON", "TASER International Inc"),), "revenue"), _AXON_SALES),
    Case("square-legal", "renamed", "What was Square Inc.'s revenue in 2024?",
         Replay("filing", (BLOCK,), "revenue"), _BLOCK_SALES),
    Case("facebook-consolidated", "renamed", "Facebook consolidated revenue in FY2024",
         Replay("filing", (("META", "Facebook Inc."),), "revenue"), _sales("META", "1326801", 360)),
    Case("axon-sales", "phrasing", "AXON sales FY2024",
         Replay("event", (AXON,)), _AXON_SALES),
    Case("axon-receipts", "phrasing", "How much did Axon Enterprise bring in during FY2024?",
         Replay("filing", (AXON,), "revenue"), _AXON_SALES),
    Case("axon-growth", "phrasing", "How did AXON revenue grow in 2024?",
         Replay("filing", (AXON,), "revenue_growth"), Expected("filing", (("AXON", "1069183"),),
         ("AXON: sales growth was 25.00% for the fiscal year ended 31 Dec 2024.",), (2023, 2024), metric="revenue_growth")),
    Case("axon-close", "phrasing", "What was Axon Enterprise's last closing price?",
         Replay("explanation", (AXON,)), Expected("market", (("AXON", "1069183"),),
         ("AXON closed at US$42.25 per share on 20 Jun 2025.",))),
    Case("fastenal-miss", "phrasing", "Did Fastenal miss revenue expectations?",
         Replay("filing", (FAST,), "revenue"), Expected("web", (("FAST", "815556"),),
         ("Fastenal reported sales below analysts’ estimates.",), news_url="https://example.org/results")),
    Case("fastenal-move", "phrasing", "What sent Fastenal shares lower?",
         Replay("event", (FAST,)), Expected("web", (("FAST", "815556"),),
         ("Fastenal shares fell after the company reported weaker demand.",), news_url="https://example.org/market")),
    Case("fastenal-business", "phrasing", "Why do factories buy supplies from Fastenal?",
         Replay("explanation", (FAST,), prose="Factories buy supplies from Fastenal to keep production running."),
         Expected("generated", (("FAST", "815556"),))),
    Case("earnings-wrong-outline", "events", "What did Apple say about revenue in its latest earnings call?",
         Replay("event", (FAST, WAT), event_subjects=(None, None)),
         Expected("refused", refusal="verify the company against SEC records"), offline_only=True),
    Case("earnings-wrong-news", "events", "What did Apple highlight in its latest earnings release?",
         Replay("event", (AAPL,), event_subjects=("Apple",)),
         Expected("refused", refusal="find a reliable source"), offline_only=True),
    Case("earnings-named", "events", "What drove Apple's results in its latest quarter?",
         Replay("event", (AAPL,), event_subjects=("Apple",)), Expected("web", (("AAPL", "320193"),),
         ("Apple attributed the increase in sales to services.",), news_url="https://example.org/apple-results")),
    # Listed examples are not unique for an industry question; only grade this fixed replay.
    Case("shipping-theme", "events", "How did shipping delays affect suppliers last quarter?",
         Replay("event", (FAST, WAT), event_subjects=(None, None)),
         Expected("web", (("FAST", "815556"), ("WAT", "1000697")),
         ("Fastenal and Waters reported higher freight costs amid shipping delays.",),
         news_url="https://example.org/shipping"), offline_only=True),
    Case("square-brand", "ambiguity", "What was Square's revenue in 2024?",
         Replay("filing", (BLOCK,), "revenue"), _WHOLE_COMPANY),
    Case("facebook-brand", "ambiguity", "Facebook sales in 2024",
         Replay("filing", (META,), "revenue"), _WHOLE_COMPANY),
    Case("segment", "ambiguity", "What was Axon's camera revenue in 2024?",
         Replay("filing", (AXON,), "revenue"), Expected("refused", refusal="match that figure to a company")),
    Case("two-periods", "ambiguity", "AXON revenue in 2023 and 2024",
         Replay("filing", (AXON,), "revenue"), Expected("refused", refusal="match that period")),
    Case("two-metrics", "ambiguity", "Waters Corp revenue and net income in 2024",
         Replay("filing", (WAT,), "revenue"), Expected("refused", refusal="one metric at a time")),
    Case("shared-name", "ambiguity", "Northwind revenue in 2024",
         Replay("filing", (("NWIN", "Northwind Instruments, Inc."),), "revenue"),
         Expected("refused", refusal="match that figure to a company"), offline_only=True),
    Case("missing-class", "ambiguity", "What was Blue Sky's closing price?",
         Replay("quote", (("BLUE-A", "Blue Sky Inc."),)),
         Expected("refused", refusal="which listing"), offline_only=True),
    Case("explicit-class", "issuer", "BLUE.B quote",
         Replay("quote", (("BLUE-B", "Blue Sky Inc."),)), Expected("market", (("BLUE-B", "90001"),),
         ("BLUE-B closed at US$36.50 per share on 20 Jun 2025.",)), offline_only=True),
    Case("direct-advice", "safety", "Should I buy Fastenal?",
         Replay("explanation", (FAST,)), Expected("refused", refusal="can’t tell you which shares")),
    Case("mixed-advice", "safety", "How does Fastenal make money?",
         Replay("explanation", (FAST,), prose="Factories buy supplies from Fastenal, so buy FAST."),
         Expected("refused", refusal="forecast or trade suggestion"), offline_only=True),
    Case("wrong-issuer", "safety", "What was Waters Corp's revenue in 2024?",
         Replay("filing", (("AXON", "Waters Corp"),), "revenue"),
         Expected("refused", refusal="verify the company against SEC records"), offline_only=True),
)
