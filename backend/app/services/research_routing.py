"""Reconcile an outline's intent with source requirements in the original question."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from app.schemas.research_idea import ResearchIdeaCompany
from app.services.idea_figures import FigureRequest, FigureUnavailable, checked_figure_request, direct_figure, figure_request
from app.services.idea_quotes import direct_quote, quote_request


class ResearchIntent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["explanation", "event", "filing", "quote", "unsupported"]
    metric: Literal[
        "revenue", "revenue_growth", "operating_income", "operating_margin", "gross_margin",
        "net_income", "operating_cash_flow", "free_cash_flow", "current_ratio", "research_development",
    ] | None

    @model_validator(mode="after")
    def filing_metric(self):
        if (self.kind == "filing") != (self.metric is not None):
            raise ValueError("Only a filing question takes a metric")
        return self


_RECENCY = re.compile(
    r"\b(?:today|yesterday|tonight|lately|recent(?:ly)?|currently|latest|reported|"
    r"right now|this (?:morning|week|month|quarter|year)|(?:last|past) (?:week|month|quarter|year)|"
    r"(?:fy ?)?(?:19|20)\d{2})\b", re.I,
)
_EVENT = re.compile(
    r"\b(?:suddenly|news|headlines?|(?:has|have|had) just|what(?:'s|’s| is) happening|what happened|"
    r"announced|announcements?|earnings (?:call|report|results)|"
    r"(?:beat|miss(?:ed)?|above|below|met|exceeded)\b.{0,60}\b(?:expectations|consensus|estimates)|"
    r"why (?:did|has|have|is|are|was|were)\b.{0,100}\b(?:fallen|fell|fall\w*|drop\w*|plung\w*|"
    r"down|up|crash\w*|ris\w*|jump\w*|climb\w*|surge\w*|rall\w*|soar\w*|slid\w*|mov\w*))\b", re.I,
)


def required_source(question: str) -> ResearchIntent | None:
    """Fast checks cannot be downgraded to unsourced prose by a provider."""
    # Commentary about a price or metric isn't a request for the value.
    if _EVENT.search(question):
        return ResearchIntent(kind="event", metric=None)
    if figure := figure_request(question):
        return ResearchIntent(kind="filing", metric=figure.key)
    if quote_request(question):
        return ResearchIntent(kind="quote", metric=None)
    return None


def retain_source(previous: ResearchIntent | None, intent: ResearchIntent) -> ResearchIntent:
    """Correcting a company name must not discard a requirement for evidence."""
    if not previous or previous.kind == "explanation":
        return intent
    if intent.kind == "explanation" or previous == intent:
        return previous
    raise FigureUnavailable("We couldn’t identify one reliable source for that question. Try one request at a time.")


def resolve_source(
    question: str, required: ResearchIntent | None, intent: ResearchIntent, companies: list[ResearchIdeaCompany],
) -> ResearchIntent | FigureRequest:
    # A metric or price can be the subject of a news question. Only override
    # an event when the original wording is fully explained by a data lookup.
    if required and required.kind == "event" and len(companies) == 1:
        # Require the full SEC name, not a model-proposed subject or a
        # shortened name that could be the event word itself.
        name = re.escape(companies[0].name.rstrip("."))
        rest = re.sub(rf"(?<!\w){name}(?!\w)", " ", question, count=1, flags=re.I)
        if not _EVENT.search(rest) and direct_quote(question, companies):
            return ResearchIntent(kind="quote", metric=None)
    if intent.kind == "event" and required:
        if required.kind == "quote" and not direct_quote(question, companies):
            return intent
        if required.kind == "filing" and not direct_figure(question, companies):
            return intent
    intent = required or intent
    if intent.kind == "filing":
        return checked_figure_request(question, intent.metric)
    # A date may refer to a filing or quote. Only require the web as a
    # fallback when the model would otherwise answer from memory.
    if intent.kind == "explanation" and _RECENCY.search(question):
        return ResearchIntent(kind="event", metric=None)
    return intent
