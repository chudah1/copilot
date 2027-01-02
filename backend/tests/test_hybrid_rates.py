"""Only corroborated price comparisons may cancel a common time basis."""
import pytest

from app.services import semantic_units
from app.services.figure_catalog import figures
from app.services.quantity_math import evaluate
from tests.test_semantic_units import plan


def rates(second, *, threshold="12%", audit=True):
    rule = {"break1": f"Sell above {threshold}."}
    facts = {"fact1": "We rent 14 desks at £15 per desk per week, previously £10.", "fact2": second}
    catalog = figures(facts, "f") | figures(rule, "c")
    bind = semantic_units.audit_quantities if audit else semantic_units.inferred_quantities
    return bind(catalog, facts | rule, set(catalog) - {"c1"}, "c1")


def test_common_duration_does_not_erase_item_dimensions():
    report = "We rent 30 lockers at £9 per locker per week, up from £7 per locker per week."
    with pytest.raises(ValueError):
        rates(report, audit=False)
    units = rates(report)
    assert [units[f"f{i}"].unit for i in range(1, 7)] == [
        "desk", "£/desk", "£/desk", "locker", "£/locker", "£/locker"]
    with pytest.raises(ValueError, match="Incompatible quantity units"):
        evaluate(plan("multiply r1 r4", "multiply r2 r3", "add s1 s2"),
                 [units[r] for r in ("f1", "f4", "f2", "f5")])


def test_slash_notation_and_a_direct_contrast_share_the_same_week():
    units = rates("We rent 30 lockers at £9/locker/week previously £7.")
    assert units["f6"].unit == "£/locker" and units["f6"].value == 7


@pytest.mark.parametrize("report", [
    "We paid for 30 hours at £9 per hour per week, previously £7.",
    "We rent 30 lockers but price 12 more at £9 per locker per week, previously £7.",
    "We rent 30 lockers at £9 per locker, previously £7.",
])
def test_only_a_locally_matched_physical_count_can_anchor_a_rate(report):
    with pytest.raises(ValueError):
        rates(report)


@pytest.mark.parametrize("tail", [
    "previously £7 per locker per day", "previously £7 per desk per week",
    "previously £7 for all lockers", "plus a fee of £7", "previously $7",
    "previously £7 per locker per week per shift",
])
def test_prior_price_needs_the_same_local_basis(tail):
    with pytest.raises(ValueError):
        rates(f"We rent 30 lockers at £9 per locker per week, {tail}.")


def test_duration_must_not_disappear_for_an_absolute_limit():
    with pytest.raises(ValueError):
        rates("We rent 30 lockers at £9 per locker per week, previously £7.", threshold="£100")
