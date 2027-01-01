"""A deteriorating result can merit review before an explicit stop is met."""
import json

import pytest

from app.services.ai_monitor import _parse_classification_response


def assess(must, stop, event, scope="direct", stage="completed"):
    raw = dict(basis="context", direction="supports", stage=stage, scope=scope,
               condition_ids=[], observation_ids=[], analysis="The result was fine.")
    return _parse_classification_response(json.dumps(raw), conditions=("I own it.", must, stop), event=event)


@pytest.mark.parametrize("event,expected", [
    ("Domestic operating margin was 16% in Q4 2026, down from 19% in Q3 2026.", True),
    ("Domestic operating margin was 16% at June 30, down from 19% at March 31.", True),
    ("Domestic operating margin was 17% in Q4 2026, down from 19% in Q3 2026.", False),
    ("Domestic operating margin was 20% in Q4 2026, up from 18% in Q3 2026.", False),
    ("Domestic operating margin was 16%, down from 19% expected by analysts.", False),
    ("Domestic operating margin is forecast to be 16% this quarter, down from 19% last quarter.", False),
    ("Domestic operating margin was 16% in Q1 2026, down from 19% in Q3 2026.", False),
    ("Domestic operating margin held steady but churn was 16% in Q4, down from 19% in Q3.", False),
    ("Domestic operating margin was 16% in Q4, down from 19% for the industry in Q3.", False),
    ("Domestic operating margin was 16% in Q4, down from $19 million in Q3.", False),
    ("Overseas operating margin was 16% in Q4, down from 19% in Q3.", False),
    ("Domestic operating margin held steady. Domestic sales were 16% in Q4, down from 19% in Q3.", False),
    ("Domestic operating margin held steady and sales were 16% in Q4, down from 19% in Q3.", False),
    ("Domestic operating margin was 16% in Q4, down from 19% for another division in Q3.", False),
    ("Domestic operating margin was 16% in Q4, down from 19% in Q3 as forecast by analysts.", False),
    ("Domestic operating margin was 16% last year, down from 19% the prior quarter.", False),
    ("Domestic operating margin was 14% in Q4, down from 19% in Q3.", False),
    ("Domestic operating margin improved, with customer churn at 16% in Q4, down from 19% in Q3.", False),
    ("Domestic operating margin grew 16% in Q4, down from 19% in Q3.", False),
    ("Domestic operating margin growth was 16% in Q4, down from 19% in Q3.", False),
    ("Domestic operating margin was 16% in Q4, down from 19% in Q3. Domestic operating margin rebounded to 22% in Q1.", False),
])
def test_only_the_same_reported_metric_moving_materially_toward_its_limit(event, expected):
    result = assess("Domestic operating margin should stay above 15%.",
                    "I exit if quarterly domestic operating margin falls below 15%.", event)
    assert (result.severity, result.direction) == (("warning", "threatens") if expected else ("info", "supports"))
    if expected:
        assert event in result.analysis and result.calculation is None


@pytest.mark.parametrize("scope,stage,expected", [
    ("direct", "completed", True), ("peer_results", "completed", False), ("direct", "pending", False),
])
def test_user_ceiling_and_prior_period(scope, stage, expected):
    result = assess("Gross leverage should remain under 5 times.", "I'm out if gross leverage is above 5.",
                    "Gross leverage ended the quarter at 4.8 times, up from 4 times the prior quarter.",
                    scope, stage)
    assert (result.severity == "warning") == expected


@pytest.mark.parametrize("must,stop", [("Domestic ", ""), ("", "Domestic ")])
def test_segment_restrictions_survive_when_only_one_condition_names_them(must, stop):
    result = assess(f"{must}operating margin must be at least 15%.",
                    f"I sell if quarterly {stop}operating margin falls below 15%.",
                    "Overseas operating margin was 16% in Q4, down from 19% in Q3.")
    assert result.severity == "info"


@pytest.mark.parametrize("old,expected", [("6% increase", True), ("4% decline", False)])
def test_relative_discount_is_signed_against_the_named_base(old, expected):
    result = assess("Realised contract prices must stay close to the index.",
                    "I sell if contract prices are 6% or more below the index in a quarter.",
                    f"Contract prices averaged 3% below the index in Q3, following a {old} in Q2.")
    assert (result.severity == "warning") == expected


def test_personal_exit_needs_review_even_if_model_claims_a_completed_breach():
    raw = dict(basis="breach", direction="threatens", stage="completed", scope="direct",
               condition_ids=["break1"], observation_ids=["fact1"], trigger="decisive",
               analysis="You no longer like the service.")
    result = _parse_classification_response(
        json.dumps(raw), conditions=("I own it.", "It should feel special.", "I exit if it feels ordinary to me."),
        event="Returning customers criticised the service as ordinary.",
    )
    assert result.severity == "warning" and "You no longer" not in result.analysis


@pytest.mark.parametrize("event,expected", [
    ("Regional gross margin fell from 27% last quarter to 21% in the latest quarter.", True),
    ("Regional gross margin fell from 27% in Q2 2026 to 21% in Q3 2026.", True),
    ("Regional gross margin fell from 27% in Q1 2026 to 21% in Q3 2026.", False),
    ("Regional gross margin fell from 27% last year to 21% in the latest quarter.", False),
    ("Regional gross margin rose from 27% last quarter to 21% this quarter.", False),
    ("Regional gross margin fell from 27% last quarter to 21% next quarter.", False),
    ("Regional gross margin fell from 27% last quarter to 19% this quarter.", False),
    ("Regional gross margin fell from 24% last quarter to 23% this quarter.", False),
    ("Regional gross margin fell from 27% last quarter to 21% of the forecast.", False),
    ("Regional gross margin fell from 27% last quarter to 21% for another division this quarter.", False),
    ("Domestic gross margin fell from 27% last quarter to 21% this quarter.", False),
])
def test_chronological_comparison_and_implicit_exit(event, expected):
    result = assess("Regional gross margin must stay at or above 20%.",
                    "Below 20% for one quarter means I sell.", event)
    assert (result.severity == "warning") == expected


@pytest.mark.parametrize("stop", [
    "Below 20% for one quarter and revenue drops.", "Below 20% for two quarters and I sell.",
    "I exit if operating margin falls below 20%.", "Below 20% for one quarter unless costs recover.",
])
def test_implicit_exit_cannot_drop_an_extra_condition(stop):
    result = assess("Regional gross margin must stay at or above 20%.", stop,
                    "Regional gross margin was 21% this quarter, down from 27% last quarter.")
    assert result.severity == "info"


@pytest.mark.parametrize("measure,comparison,expected", [
    ("Paid retention", "the preceding cohort", True),
    ("Paid retention", "a different cohort", False),
    ("Paid retention", "the preceding year", False),
    ("Paid retention", "the preceding retail cohort", False),
    ("Paid retention", "the preceding cohort predicted by analysts", False),
    ("Refund rate", "the preceding cohort", False),
    ("Unpaid retention", "the preceding cohort", False),
    ("Paid retention held steady, with refunds", "the preceding cohort", False),
])
def test_bare_limit_requires_same_measure_and_successive_groups(measure, comparison, expected):
    result = assess("I track the percentage of each monthly cohort of premium members still paying.",
                    "Below 60% for one cohort and I exit.",
                    f"{measure} among premium members fell to 62% for the latest monthly cohort, "
                    f"down from 71% for {comparison}.")
    assert (result.severity == "warning") == expected


@pytest.mark.parametrize("must,stop,event", [
    ("Quarterly gross margin growth must stay at or above 20%.", "Below 20% means I sell.",
     "Gross margin fell from 27% last quarter to 21% this quarter."),
    ("Annual gross margin must stay at or above 20%.", "Below 20% means I sell.",
     "Gross margin fell from 27% last quarter to 21% this quarter."),
    ("Gross margin must stay at or above 20% for two consecutive quarters.", "Below 20% means I sell.",
     "Gross margin fell from 27% last quarter to 21% this quarter."),
    ("I watch the percentage of each monthly cohort still paying.", "Below 60% for five cohorts and I exit.",
     "Paid retention fell to 62% for the latest monthly cohort, down from 71% for the preceding cohort."),
    ("I watch the percentage of each monthly cohort still paying.", "Below 60% for one cohort and I exit.",
     "Paid retention rose to 62% for the latest monthly cohort, down from 71% for the preceding cohort."),
    ("I watch the percentage of each monthly cohort still paying.", "Below 60% for one cohort and I exit.",
     "Paid retention held steady, with refund rate at 62% for the latest monthly cohort, down from 71% for the preceding cohort."),
])
def test_no_implicit_pressure_for_conflicting_scope_or_time(must, stop, event):
    assert assess(must, stop, event).severity == "info"
