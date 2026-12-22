from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.services import edgar
from app.services.edgar_extractor import enrich_earnings_candidates


def _filing(item="2.02"):
    return {"event_type": "edgar_8k", "evidence": {
        "url": "https://www.sec.gov/Archives/edgar/data/123/456/report.htm",
        "edgar_accession": "456", "items": [item],
    }}


_INDEX = '<tr><td>EX-99.1</td><td><a href="exhibit.htm">Release</a></td></tr>'


async def test_failed_index_exhibit_and_material_downloads_keep_other_enrichments():
    candidates = [_filing(), _filing("1.01"), _filing(), _filing("8.01")]
    details = {"documents_checked": 4}
    material = "Item 1.01 " + "The company signed a new credit agreement with eight lenders. " * 5
    with patch("app.services.edgar_extractor.fetch_sec_text", side_effect=[
        httpx.ReadTimeout("private index URL"), material, _INDEX,
        httpx.ConnectError("private exhibit URL"), httpx.ReadError("private document URL"),
    ]):
        rows = await enrich_earnings_candidates(candidates, MagicMock(), diagnostics=details)
    assert len(rows) == 4
    assert all(rows[i] is candidates[i] for i in (0, 2, 3))
    assert "credit agreement" in rows[1]["description"]
    assert details == {"documents_checked": 4, "enrichment_failed": 3}


async def test_no_exhibit_or_no_llm_is_not_a_failed_sec_download():
    candidates = [_filing(), _filing()]
    details = {}
    with (
        patch("app.services.edgar_extractor.fetch_sec_text", side_effect=[
            "<tr><td>No earnings exhibit</td></tr>", _INDEX, "Quarterly results " * 20,
        ]),
        patch("app.services.edgar_extractor.settings.anthropic_api_key", ""),
    ):
        rows = await enrich_earnings_candidates(candidates, MagicMock(), diagnostics=details)
    assert rows == candidates
    assert not details


async def test_unreadable_model_output_keeps_other_results_without_reporting_an_sec_outage():
    cases = [_filing(), _filing()]
    details = {}
    with (
        patch("app.services.edgar_extractor.fetch_sec_text", side_effect=[_INDEX, "Results " * 30] * 2),
        patch("app.services.edgar_extractor._extract_with_claude", side_effect=[
            ValueError("bad model output"), {"headline_metric": "Revenue grew 12%"},
        ]),
    ):
        first, second = await enrich_earnings_candidates(cases, MagicMock(), diagnostics=details)
    assert first is cases[0] and "Revenue grew 12%" in second["description"]
    assert not details


async def test_two_written_cases_share_the_public_exhibit_but_not_its_interpretation(monkeypatch):
    monkeypatch.setattr(edgar, "_document_cache", {})
    candidate = _filing()
    first, second = MagicMock(), MagicMock()
    with (
        patch.object(edgar, "_request", side_effect=[
            httpx.Response(200, text=_INDEX),
            httpx.Response(200, text="<p>Quarterly results and details.</p>" * 20),
        ]) as request,
        patch("app.services.edgar_extractor._extract_with_claude", side_effect=[
            {"thesis_verdict": "confirms"}, {"thesis_verdict": "threatens"},
        ]) as extract,
    ):
        one, = await enrich_earnings_candidates([candidate], first)
        two, = await enrich_earnings_candidates([candidate], second)
    assert request.await_count == 2  # one index and one exhibit, across both cases
    assert [call.args[1] for call in extract.await_args_list] == [first, second]
    assert one["evidence"]["extracted"]["thesis_verdict"] == "confirms"
    assert two["evidence"]["extracted"]["thesis_verdict"] == "threatens"
    assert "extracted" not in candidate["evidence"]


@pytest.mark.asyncio
async def test_enrich_8k_material_filing_adds_item_summary():
    candidate = {
        "event_type": "edgar_8k",
        "description": "SEC 8-K filed by HIMS: Material Agreement, Other Material Event (2026-05-29)",
        "evidence": {
            "url": "https://www.sec.gov/Archives/edgar/data/1773751/000177375126000091/hims-20260529.htm",
            "items": ["1.01", "8.01", "9.01"],
            "description": "Material Agreement, Other Material Event",
        },
    }
    filing_text = """
    ITEM 1.01 Entry into a Material Definitive Agreement.
    On May 28, 2026, Hims & Hers Health, Inc. entered into Amendment No. 3 to its Fifth Third Credit Agreement to permit and facilitate the previously announced acquisition of Eucalyptus.
    The amendment also requires certain foreign subsidiaries acquired in the transaction to join as borrowers or guarantors after closing.

    ITEM 8.01 Other Events.
    The amendment also increases flexibility for restricted subsidiary investments tied to the acquisition through the closing date.
    """

    with patch("app.services.edgar_extractor._fetch_text", return_value=filing_text):
        enriched = await enrich_earnings_candidates([candidate], MagicMock())

    assert len(enriched) == 1
    description = enriched[0]["description"]
    evidence = enriched[0]["evidence"]

    assert "permit and facilitate the previously announced acquisition of Eucalyptus" in description
    assert "foreign subsidiaries acquired in the transaction to join as borrowers or guarantors" in description
    assert evidence["extracted"]["item_summary"] == description
    assert "1.01" in evidence["extracted"]["item_summaries"]

