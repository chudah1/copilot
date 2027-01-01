"""Exercise quoted model replies through the same parser used by both providers."""
import json

import pytest

from app.services.ai_monitor import _parse_classification_response


@pytest.mark.parametrize("second,refs,expected", [
    ("18", ["r1", "r2"], "thesis_breaking"),
    ("19", ["r1", "r2"], "warning"),
    ("18", ["r1", "r1"], "warning"),
    ("18", ["r1", "s1"], "warning"),
])
def test_only_confirmed_rolling_breach_has_a_receipt(second, refs, expected):
    stop = "I exit if domestic orders total less than $50 million over two consecutive quarters."
    event = f"Domestic orders were $31 million in Q2 2026. Domestic orders were ${second} million in Q3 2026."
    readings = [read("domestic orders", "$31 million", "Q2 2026"),
                read("domestic orders", f"${second} million", "Q3 2026", 2)]
    payload = dict(basis="breach", scope="direct", stage="completed", direction="threatens",
                   trigger="decisive", condition_ids=["break1"], observation_ids=["fact1", "fact2"],
                   analysis="Orders missed the threshold.", measurement=dict(
                       condition_id="break1", metric="domestic orders", threshold="$50 million", operator="<",
                       kind="level", cadence="quarter", count=2, calculation="sum", readings=readings),
                   plan=dict(steps=[dict(operation="rolling_sum", inputs=refs)], outputs=["s1"]))
    result = _parse_classification_response(json.dumps(payload), conditions=("Orders matter.", None, stop),
                                            event=event)
    assert result.severity == expected
    if expected == "thesis_breaking":
        assert result.calculation["results"] == ["49000000"]
        assert result.calculation["inputs"][1]["quote"] in event
    else:
        assert result.calculation is None


def read(metric, value, period, fact=1, status="actual"):
    return dict(fact_id=f"fact{fact}", metric=metric, quantity=value, period=period, status=status)


@pytest.mark.parametrize("recovery,reverse,breach", [("90", False, True), ("130", False, False),
                                                     ("90", True, False)])
def test_composed_percentage_from_three_citations(recovery, reverse, breach):
    stop = "I exit if annual losses after recoveries as a share of average loans exceed 3%."
    facts = f"Losses were $850 million in 2026. Recoveries were ${recovery} million in 2026. Average loans were $24 billion in 2026."
    readings = [read("losses", "$850 million", "2026"),
                read("recoveries", f"${recovery} million", "2026", 2),
                read("average loans", "$24 billion", "2026", 3)]
    payload = dict(basis="breach", scope="direct", stage="completed", direction="threatens",
                   trigger="decisive", condition_ids=["break1"], observation_ids=["fact1", "fact2", "fact3"],
                   analysis="Losses crossed the limit.", measurement=dict(
                       condition_id="break1", metric="losses after recoveries as a share of average loans",
                       threshold="3%", operator=">", kind="level", cadence="year", count=1,
                       calculation="ratio", readings=readings),
                   plan=dict(steps=[dict(operation="subtract", inputs=["r1", "r2"]),
                                    dict(operation="percentage", inputs=["r3", "s1"] if reverse else ["s1", "r3"])],
                             outputs=["s2"]))
    result = _parse_classification_response(json.dumps(payload), conditions=("Credit quality.", None, stop),
                                            event=facts)
    assert bool(result.calculation) == breach
    assert (result.severity == "thesis_breaking") == breach


def assess(stop, event, readings, *, metric, threshold, operator="<", kind="level", cadence="year",
           count=1, calculation=None, must=None, source="break1", trigger="decisive"):
    test = dict(condition_id=source, metric=metric, threshold=threshold, operator=operator,
                kind=kind, cadence=cadence, count=count, readings=readings)
    if calculation:
        test["calculation"] = calculation
    payload = dict(basis="breach", scope="direct", stage="completed", direction="threatens",
                   condition_ids=(["must1"] if must else []) + ["break1"],
                   observation_ids=list(dict.fromkeys(r["fact_id"] for r in readings)),
                   trigger=trigger, analysis="The exit condition was met.", measurement=test)
    return _parse_classification_response(json.dumps(payload), conditions=("A durable advantage.", must, stop),
                                          event=event).severity


@pytest.mark.parametrize("current,prior,urgent", [
    ("95", "100", True), ("95.01", "100", False), ("106", "100", False),
    ("10", "0", False), ("-200", "-100", False), ("£80", "$100", False),
])
def test_derive_change_from_dated_levels(current, prior, urgent):
    result = assess("I sell if shipments fall at least 5% year over year.",
                    f"Shipments were {current} in 2027 versus {prior} in 2026.",
                    [read("shipments", prior, "2026"), read("shipments", current, "2027")],
                    metric="shipments", threshold="5%", operator=">=", kind="decrease")
    assert (result == "thesis_breaking") == urgent


@pytest.mark.parametrize("limit,urgent", [("9%", True), ("3 percentage points", False)])
def test_percentage_change_is_not_percentage_points(limit, urgent):
    result = assess(f"I exit if utilisation falls more than {limit} in a year.",
                    "Utilisation was 18% in 2027 and 20% in 2026.",
                    [read("utilisation", "18%", "2027"), read("", "20%", "2026")],
                    metric="utilisation", threshold=limit, operator=">", kind="decrease", calculation="change")
    assert (result == "thesis_breaking") == urgent


@pytest.mark.parametrize("profit,revenue,year,urgent", [
    ("$9", "$100", "2026", True), ("$10", "$100", "2026", False),
    ("$5", "$0", "2026", False), ("$9", "$100", "2025", False),
])
def test_ratio_requires_comparable_operands(profit, revenue, year, urgent):
    result = assess("I exit if profit as a share of sales is below 10% for the year.",
                    f"Profit was {profit} in 2026. Sales were {revenue} in {year}.",
                    [read("sales", revenue, year, 2), read("profit", profit, "2026")],
                    metric="profit as a share of sales", threshold="10%", calculation="ratio")
    assert (result == "thesis_breaking") == urgent


@pytest.mark.parametrize("first,second,amount,urgent", [
    ("Q1", "Q2", "400", True), ("Q3", "Q4", "500", False),
    ("Q2", "Q3", "400", False), ("Q2", "Q2", "400", False), ("Q1", "Q3", "400", False),
])
def test_complete_calendar_half_only(first, second, amount, urgent):
    result = assess("Half-year production below 1,000 units ends my case.",
                    f"Production was 500 units in {first} and {amount} in {second}.",
                    [read("production", "500 units", first), read("", amount, second)],
                    metric="production", threshold="1,000 units", calculation="sum", cadence="other")
    assert (result == "thesis_breaking") == urgent


@pytest.mark.parametrize("measure", ["period-end balance", "average price", "margin"])
def test_never_add_non_additive_measures(measure):
    assert assess(f"Half-year {measure} below 1,000 ends my case.",
                  f"The {measure} was 400 in Q1 and 500 in Q2.",
                  [read(measure, "400", "Q1"), read("", "500", "Q2")],
                  metric=measure, threshold="1,000", calculation="sum", cadence="other") == "warning"


@pytest.mark.parametrize("heading,raw,expected", [
    ("in thousands of dollars", "27,500", True), ("in thousands of dollars", "30,000", False),
    ("in millions of dollars", "27,500", False), ("in thousands of euros", "27,500", False),
    ("in thousands of dollars", "$35 million", False), ("in local units", "27,500", False),
])
def test_scale_belongs_to_this_source(heading, raw, expected):
    result = assess("Annual sales below $30m are my exit point.",
                    f"The table, {heading}, lists sales of {raw} for the fiscal year.",
                    [read("sales", raw, "fiscal year")], metric="sales", threshold="$30m")
    assert (result == "thesis_breaking") == expected


@pytest.mark.parametrize("last,expected", [("99", True), ("100", False), ("105", False)])
def test_scaled_quarter_end_balances_require_two_actual_misses(last, expected):
    result = assess("Two consecutive quarters with assets below $100 million end my case.",
                    f"In millions of dollars, assets were 98 at March 31 and {last} at June 30.",
                    [read("assets", "98", "March 31"), read("", last, "June 30")],
                    metric="assets", threshold="$100 million", cadence="quarter", count=2)
    assert (result == "thesis_breaking") == expected


@pytest.mark.parametrize("amount,expected", [
    ("900 MWh", True), ("1,000 MWh", False), ("900 MW", False), ("2 GWh", False),
])
def test_convert_only_compatible_physical_dimensions(amount, expected):
    result = assess("Annual generation below 1 GWh ends my case.",
                    f"Generation was {amount} for the full year.",
                    [read("generation", amount, "full year")], metric="generation", threshold="1 GWh")
    assert (result == "thesis_breaking") == expected


def test_reporting_dates_are_not_prediction_words_or_the_period_of_the_document():
    assert assess("Annual revenue below £80m is my exit.",
                  "Revenue was £75m for the year ended May 31.",
                  [read("revenue", "£75m", "year ended May 31")],
                  metric="revenue", threshold="£80m") == "thesis_breaking"
    assert assess("Quarterly originations below $30m end my case.",
                  "The annual supplement reported originations of $20m at September 30.",
                  [read("originations", "$20m", "September 30")],
                  metric="originations", threshold="$30m", cadence="quarter") == "thesis_breaking"
    assert assess("Annual revenue below £80m is my exit.",
                  "Revenue may fall to £75m for the year ended May 31.",
                  [read("revenue", "£75m", "year ended May 31")],
                  metric="revenue", threshold="£80m") == "warning"


def test_units_can_be_elided_but_not_invented_in_a_second_quarter():
    def classify(unit):
        return assess("Half-year production below 1,000 metric tons ends my case.",
                      "Production was 450 metric tons in Q1 and 460 in Q2.",
                      [read("production", "450 metric tons", "Q1"), read("", "460 " + unit, "Q2")],
                      metric="production", threshold="1,000 metric tons", cadence="other")
    assert classify("metric tons") == "thesis_breaking"
    assert classify("pounds") == "warning"


@pytest.mark.parametrize("reference,amount,expected", [
    ("original plan", "890", True), ("original plan", "900", False),
    ("revised plan", "890", False), ("latest estimate", "890", False),
])
def test_only_the_requested_baseline_counts(reference, amount, expected):
    result = assess("I exit if receipts finish more than 10% short of the original plan.",
                    f"Final receipts were £{amount}. The {reference} called for £1,000 of receipts.",
                    [read("receipts", "£1,000", "", 2, "forecast"), read("receipts", f"£{amount}", "")],
                    metric="receipts", threshold="10%", operator=">", kind="decrease",
                    calculation="benchmark", cadence="other")
    assert (result == "thesis_breaking") == expected


@pytest.mark.parametrize("actual,expected", [("were", True), ("are projected to be", False)])
def test_benchmark_is_not_itself_an_actual_result(actual, expected):
    result = assess("I exit if final sales after 12 months are more than 15% below the initial budget.",
                    f"Full-year sales {actual} $80. The initial budget was $100 in sales.",
                    [read("sales", "$80", "Full-year"), read("sales", "$100", "", 2, "forecast")],
                    metric="sales", threshold="15%", operator=">", kind="decrease", cadence="other")
    assert (result == "thesis_breaking") == expected


@pytest.mark.parametrize("actual,expected", [("95", True), ("101", False)])
def test_relative_periods_use_source_order_not_model_order(actual, expected):
    result = assess("If sales are below the prior quarter I exit.",
                    f"Sales were {actual} this quarter versus 100 last quarter.",
                    [read("sales", "100", "last quarter"), read("sales", actual, "this quarter")],
                    metric="sales", threshold="the prior quarter", cadence="quarter")
    assert (result == "thesis_breaking") == expected


@pytest.mark.parametrize("result,reference", [
    ("first quarter sales", "original sales forecast"),
    ("full-year sales", "original expense forecast"),
    ("full-year sales", "original sales forecast revised down"),
])
def test_wrong_horizon_or_forecast_subject_cannot_trigger_a_stop(result, reference):
    answer = assess("I exit if sales after 12 months fall more than 10% short of the original forecast.",
                    f"Reported {result} were $80. The {reference} was $100.",
                    [read("sales", "$80", ""), read(reference, "$100", "", 2, "forecast")],
                    metric="sales", threshold="10%", operator=">", kind="decrease",
                    calculation="benchmark", cadence="other")
    assert answer == "warning"


@pytest.mark.parametrize("stop,urgent", [
    ("I would sell on a miss in either completed half.", True),
    ("I will review the next miss.", False),
    ("I would sell on a miss in warranty revenue.", False),
    ("I would sell on a warranty revenue miss in either half.", False),
    ("I would not sell on a miss in either half.", False),
])
def test_an_exit_can_refer_to_the_test_in_a_different_field(stop, urgent):
    result = assess(stop, "Output was 300 in Q1 and 200 in Q2.",
                    [read("output", "300", "Q1"), read("", "200", "Q2")],
                    must="Half-year output must be at least 600.", source="must1", operator=">=",
                    metric="output", threshold="600", cadence="other", calculation="sum")
    assert (result == "thesis_breaking") == urgent


@pytest.mark.parametrize("segment,urgent", [("Domestic", True), ("International", False)])
def test_metric_can_span_period_words_but_not_change_scope(segment, urgent):
    result = assess("Two quarters with domestic margin below 15% and I exit.",
                    f"In {segment}, the final Q2 margin was 13%, up 100 basis points from Q1’s 12%.",
                    [read("domestic margin", "13%", "Q2"), read("", "12%", "Q1")],
                    metric="domestic margin", threshold="15%", count=2, cadence="quarter")
    assert (result == "thesis_breaking") == urgent


@pytest.mark.parametrize("movement,month,urgent", [
    ("fell", "June", True), ("rose", "June", False), ("fell", "September", False),
])
def test_negative_growth_needs_two_actual_declines(movement, month, urgent):
    result = assess("Two consecutive quarters of negative organic growth end my case.",
                    f"Organic sales {movement} 2% from last {month}, following a 3% decline in the March quarter.",
                    [read("organic sales", "2%", f"{month} quarter"), read("", "3%", "March quarter")],
                    metric="organic growth", threshold="negative", count=2, cadence="quarter")
    assert (result == "thesis_breaking") == urgent


def test_truncating_quantities_does_not_drop_the_unit():
    assert assess("Generation below 2 MWh ends my case.", "Generation was 1 GWh in 2027.",
                  [read("generation", "1", "2027")], metric="generation", threshold="2 MWh") == "warning"
    assert assess("I exit if generation falls more than 5% in a year.",
                  "Generation was 1 GWh in 2027 versus 900 MWh in 2026.",
                  [read("generation", "1 GWh", "2027"), read("", "900 MWh", "2026")],
                  threshold="5%", metric="generation", kind="decrease", operator=">") == "warning"


def test_matching_operands_do_not_validate_an_unrelated_condition():
    assert assess("I sell if shipments fall at least 5% year over year.",
                  "Profit was 90 in 2027 versus 100 in 2026.",
                  [read("profit", "90", "2027"), read("profit", "100", "2026")],
                  metric="shipments", threshold="5%", operator=">=", kind="decrease") == "warning"


@pytest.mark.parametrize("forecast", ["The original forecast was £1,000 of expenses.",
                                      "The original forecast for 2025 was £1,000 of sales."])
def test_unrelated_forecast_cannot_supply_the_denominator(forecast):
    assert assess("I exit if sales fall more than 10% short of the original forecast.",
                  "Final sales were £800 in 2027. " + forecast,
                  [read("sales", "£800", "2027"), read("original forecast", "£1,000", "", 2, "forecast")],
                  metric="sales", threshold="10%", operator=">", kind="decrease", cadence="other") == "warning"


def test_do_not_compare_mismatched_quarters_with_the_same_year():
    assert assess("I exit if profit as a share of sales is below 10%.",
                  "Q1 profit was $9 in 2026. Q4 sales were $100 in 2026.",
                  [read("profit", "$9", "2026"), read("sales", "$100", "2026", 2)],
                  metric="profit as a share of sales", threshold="10%", calculation="ratio") == "warning"


def test_an_unknown_formula_alone_does_not_prove_a_breach():
    assert assess("I exit if annual turnover falls below 4x.",
                  "Sales were $200 in 2026. Assets were $80 in 2026.",
                  [read("sales", "$200", "2026"), read("assets", "$80", "2026", 2)],
                  metric="turnover", threshold="4x", calculation="ratio") == "warning"


@pytest.mark.parametrize("baseline,urgent", [("initial", True), ("updated", False)])
def test_source_can_establish_a_baseline_even_if_labelled_as_other(baseline, urgent):
    outcome = assess("If orders finish more than 10% short of the initial forecast I sell.",
                     f"Final orders were £160. The {baseline} forecast was £200.",
                     [read("orders", "£160", ""), read(f"{baseline} forecast", "£200", "", 2, "other")],
                     metric="orders", threshold="10%", kind="decrease", operator=">",
                     calculation="ratio", cadence="other")
    assert (outcome == "thesis_breaking") == urgent


@pytest.mark.parametrize("label,urgent", [
    ("annual average for exports", True), ("annual average for imports", False),
])
def test_a_metric_phrase_can_wrap_around_the_threshold(label, urgent):
    outcome = assess("An annual average below 6% for exports would make me exit.",
                     "Exports averaged 5% for the year.",
                     [read("exports averaged", "5%", "for the year")],
                     metric=label, threshold="6%")
    assert (outcome == "thesis_breaking") == urgent
