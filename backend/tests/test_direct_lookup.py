from unittest.mock import AsyncMock

import pytest

from app.config import settings
from app.services import idea_research as research
from tests.eval.research_evidence import fixed_evidence


@pytest.mark.parametrize("question, symbols, mode, amount", [
    ("What was FAST revenue in 2024?", ["FAST"], "filing", "$480 million"),
    ("AXON sales FY2024", ["AXON"], "filing", "$125 million"),
    ("Compare FAST and XYZ revenue in 2024", ["FAST", "XYZ"], "filing", "$240 million"),
    ("BLUE.B quote", ["BLUE-B"], "market", "36.50"),
    ("AXON closing price", ["AXON"], "market", "42.25"),
])
async def test_exact_listing_needs_no_model(monkeypatch, question, symbols, mode, amount):
    with fixed_evidence():
        monkeypatch.setattr(settings, "openai_api_key", "")
        monkeypatch.setattr(settings, "anthropic_api_key", "")
        result = await research.explore_idea(question)
    assert result.mode == mode
    assert [card.ticker for card in result.companies] == symbols
    assert amount in result.explanation and result.sources


@pytest.mark.parametrize("question", [
    "What was AXON camera revenue in 2024?", "What was Square's revenue in 2024?",
    "Whatever happened to AXON shares today?", "What was FAKE revenue in 2024?",
    "AXON revenue in 2023 and 2024", "What was AXON.L revenue in 2024?",
    "What was the closing price of Blue Sky?", "AXON revenue and net income in 2024",
])
async def test_ambiguous_or_out_of_scope_questions_keep_validation(monkeypatch, question):
    with fixed_evidence():
        outline = AsyncMock(side_effect=research.UnsupportedIdea("normal route"))
        monkeypatch.setattr(research, "_outline", outline)
        monkeypatch.setattr(settings, "openai_api_key", "test")
        with pytest.raises(research.UnsupportedIdea, match="normal route"):
            await research.explore_idea(question)
        outline.assert_awaited_once()
