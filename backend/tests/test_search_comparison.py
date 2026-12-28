import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from scripts import search_comparison as comparison


async def test_preview_is_offline_and_shows_the_baseline(monkeypatch, capsys):
    search = AsyncMock()
    monkeypatch.setattr(comparison, "_search", search)
    assert await comparison.run([]) == 0
    search.assert_not_called()
    preview = json.loads(capsys.readouterr().out)
    assert not preview["live"] and "coverage" not in preview
    assert all(row["manual_check"] and row["reference"] for row in preview["cases"])


def test_only_the_correct_filings_and_issuer_hosts_match():
    ceg = comparison.CASES["ceg"]
    assert comparison.source_kind(ceg, "https://constellationenergy.gcs-web.com/report") == "issuer_site"
    assert comparison.source_kind(ceg, "https://unrelated.gcs-web.com/report") == "other"
    case = comparison.CASES["nvda"]
    assert comparison.source_kind(case, case.filing + "?utm_source=example#sales") == "reference_filing"
    assert comparison.source_kind(case, "https://investor.nvidia.com/press") == "issuer_site"
    for url in (comparison.CASES["cost"].filing, "https://nvidia.com.example.com/",
                "https://notnvidia.com/", case.filing.replace("sec.gov", "sec.gov.example.com")):
        assert comparison.source_kind(case, url) == "other"


async def test_live_smoke_uses_only_the_selected_public_question(monkeypatch, capsys):
    case = comparison.CASES["ceg"]
    filing = SimpleNamespace(url=case.filing, title="Annual report")
    search = AsyncMock(return_value=SimpleNamespace(
        text="A proposed restart.", sources=[filing, filing], search_calls=2, input_tokens=120, output_tokens=34,
    ))
    monkeypatch.setattr(comparison, "_search", search)
    assert await comparison.run(["--live", "--case", "ceg"]) == 0
    search.assert_awaited_once_with(case.question)
    report = json.loads(capsys.readouterr().out)
    assert report["coverage"] == {"attempts": 1, "with_citations": 1, "with_reference_filing": 1}
    row, = report["cases"]
    assert row["elapsed_ms"] >= 0
    assert (row["search_calls"], row["input_tokens"], row["output_tokens"]) == (2, 120, 34)


async def test_outages_and_uncited_results_do_not_inflate_coverage(monkeypatch, capsys):
    search = AsyncMock(side_effect=[
        RuntimeError("private provider detail"), SimpleNamespace(sources=[]),
        SimpleNamespace(text="Other source.", sources=[SimpleNamespace(url="https://example.org", title="News")],
                        search_calls=1, input_tokens=10, output_tokens=20),
    ])
    monkeypatch.setattr(comparison, "_search", search)
    assert await comparison.run(["--live"]) == 1
    output = capsys.readouterr().out
    assert "private provider detail" not in output
    report = json.loads(output)
    assert report["coverage"] == {"attempts": 3, "with_citations": 1, "with_reference_filing": 0}
