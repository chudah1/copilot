"""Public receipt metadata must not silently change a result's units."""
from types import SimpleNamespace

import pytest

from app.schemas.calculation import CalculationReceipt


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
