"""Public receipt metadata must not silently change a result's units."""
from types import SimpleNamespace

import pytest

from app.schemas.calculation import CalculationReceipt
from app.services.currencies import CURRENCIES


def _receipt(**fields):
    return dict(version=1, condition="Check the calculated rate.", threshold="$12 per ton",
                operator="<", unit="$", kind="level", results=["10"],
                inputs=[dict(metric="Total", quantity="$40", quote="Total cost was $40.", period=""),
                        dict(metric="Volume", quantity="4", quote="Volume was 4 tons.", period="")],
                plan=dict(steps=[dict(operation="divide", inputs=["r1", "r2"])], outputs=["s1"])) | fields


def test_typed_result_labels_round_trip_without_changing_older_receipts():
    for fields in ({}, {"unit_label": "per ton"}, {"unit": "number", "unit_label": "months"},
                   {"unit": "number", "unit_label": "short tons"}, {"basis": 1000}):
        raw = _receipt(**fields)
        assert CalculationReceipt.model_validate(raw).model_dump(mode="json") == raw
    assert CalculationReceipt.model_validate(_receipt(unit_label=None)).model_dump() == _receipt()


@pytest.mark.parametrize("fields", [
    {"unit_label": "months"}, {"unit_label": "per"}, {"unit_label": "per $100"},
    {"unit_label": "per <b>ton</b>"}, {"unit_label": "per " + "a" * 45},
    {"unit_label": "per ton", "unit": "points"}, {"unit_label": "per ton", "unit": "%"},
    {"unit_label": "per ton", "unit": "number"}, {"unit_label": "per ton", "basis": 1000},
])
def test_conflicting_or_untrusted_unit_label_hides_only_the_receipt(fields):
    event = SimpleNamespace(severity="thesis_breaking", raw_data={"calculation": _receipt(**fields)})
    assert CalculationReceipt.from_event(event) is None


def test_source_currency_is_preserved_on_price_and_quote_basis():
    for currency in CURRENCIES:
        for fields in ({"unit_label": "per ticket"}, {"basis": 1000}):
            raw = _receipt(unit=currency, **fields)
            assert CalculationReceipt.model_validate(raw).model_dump() == raw
    for invalid in ("", "NOT", "aud", "€/$", "USD 50"):
        event = SimpleNamespace(severity="thesis_breaking", raw_data={"calculation": _receipt(unit=invalid)})
        assert CalculationReceipt.from_event(event) is None


@pytest.mark.parametrize("scale,label", [
    (100, "defects per hundred"), (1000, "per thousand"), (10000, "defects per ten thousand"),
    (100000, "defects per hundred thousand"), (1000000, "defects per million"),
])
def test_scaled_counts_require_a_matching_written_unit(scale, label):
    raw = _receipt(unit="number", unit_label=label, scale=scale, threshold=f"12 {label}")
    assert CalculationReceipt.model_validate(raw).model_dump() == raw
    for fields in ({"unit_label": None}, {"unit_label": "per day"}, {"unit": "CHF"},
                   {"unit_label": f"per {label}"}, {"unit_label": f"hyper {label.split('per ')[-1]}"},
                   {"kind": "increase"}, {"scale": 7}, {"scale": str(scale)}, {"basis": 100},
                   {"scale": 100 if scale != 100 else 1000},
                   {"plan": dict(steps=[dict(operation="add", inputs=["r1", "r2"])], outputs=["s1"])}):
        event = SimpleNamespace(severity="thesis_breaking", raw_data={"calculation": raw | fields})
        assert CalculationReceipt.from_event(event) is None
