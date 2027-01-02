"""Public projection of a verified calculation, never the source's raw payload."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.models.monitoring_event import MonitoringEvent
from app.services.calculation_engine import Plan, validate_shape
from app.services.currencies import CURRENCIES

COUNT_SCALES = {
    100: "hundred",
    1_000: "thousand",
    10_000: "ten thousand",
    100_000: "hundred thousand",
    1_000_000: "million",
}

Result = Annotated[str, Field(pattern=r"^-?\d+(?:\.\d+)?(?:E[+-]?\d+)?$")]


class CalculationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    quote: str = Field(min_length=1, max_length=4000)
    quantity: str = Field(min_length=1, max_length=120)
    metric: str = Field(max_length=200)
    period: str = Field(max_length=4000)


class CalculationReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    version: Literal[1]
    condition: str = Field(min_length=1)
    threshold: str = Field(min_length=1)
    operator: Literal["<", "<=", ">", ">=", "=="]
    unit: str
    basis: int | None = Field(default=None, gt=0, le=10**12, exclude_if=lambda value: value is None)
    scale: int | None = Field(default=None, exclude_if=lambda value: value is None)
    unit_label: str | None = Field(default=None, max_length=48, pattern=r"^[A-Za-z]+(?:[ -][A-Za-z]+)*$",
                                   exclude_if=lambda value: value is None)
    kind: Literal["level", "increase", "decrease"]
    results: list[Result] = Field(min_length=1, max_length=32)
    inputs: list[CalculationInput] = Field(min_length=1, max_length=32)
    plan: Plan

    @model_validator(mode="after")
    def _check_references(self):
        # Stored receipts may have independently verified shared terms. Check
        # render safety here; this projection never authorizes execution.
        validate_shape(self.plan, len(self.inputs), independent=True)
        if len(self.plan.outputs) != len(self.results):
            raise ValueError("Missing calculation result")
        if self.unit not in CURRENCIES and self.unit not in {"number", "%", "points"}:
            raise ValueError("Invalid result unit")
        if self.basis is not None or self.scale is not None:
            if (self.kind != "level" or self.plan.outputs != [f"s{len(self.plan.steps)}"]
                    or self.plan.steps[-1].operation != "divide"):
                raise ValueError("Invalid scaled result")
        if self.basis is not None and self.unit not in CURRENCIES:
            raise ValueError("Invalid result basis")
        if self.scale is not None:
            _, _, denominator = f" {self.unit_label or ''}".lower().partition(" per ")
            if self.unit != "number" or denominator != COUNT_SCALES.get(self.scale):
                raise ValueError("Invalid count scale")
        elif self.unit_label is not None:
            denominator = self.unit_label.lower().startswith("per ")
            if (self.basis is not None or self.unit in {"%", "points"} or self.unit_label.lower() == "per"
                    or denominator != (self.unit in CURRENCIES)):
                raise ValueError("Invalid result unit label")
        return self

    @classmethod
    def from_event(cls, event: MonitoringEvent) -> "CalculationReceipt | None":
        if event.severity != "thesis_breaking" or not isinstance(event.raw_data, dict):
            return None
        raw = event.raw_data.get("calculation")
        if not isinstance(raw, dict):
            return None
        try:
            return cls.model_validate(raw)
        except ValidationError:
            # A malformed historical receipt must not hide the rest of the event.
            return None
