"""Versioned problem pairs and reference calculations."""

from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext
from math import isfinite, pi, ulp
import json


PACK = "mechanics-si-v1"
REL_TOLERANCE = 0.005
MAX_ANSWER_CHARS = 4096
VARIANTS = ("reference", "converted")


@dataclass(frozen=True)
class Case:
    id: str
    title: str
    reference: str
    converted: str
    unit: str
    expected: float
    solution: str

    @property
    def tolerance(self):
        return abs(self.expected) * REL_TOLERANCE

    def prompt(self, variant):
        question = {"reference": self.reference, "converted": self.converted}[variant]
        return (
            f"{question}\n"
            'Return one JSON object with exactly two keys, "value" and "unit". '
            f'The value must be a JSON number, in "{self.unit}", with at least three '
            f'significant figures. Use "{self.unit}" as the exact unit string. '
            "Write only the JSON object, without Markdown or explanation."
        )


CASES = (
    Case(
        "beam-reaction",
        "Simply supported beam",
        "A massless horizontal beam has a pin at the left and a roller at the right, "
        "3.5 m apart. A vertical load of 980 N acts downward 1.5 m from the pin. "
        "What is the upward reaction at the roller?",
        "A massless horizontal beam has a pin at the left and a roller at the right, "
        "350 cm apart. A vertical load of 0.980 kN acts downward 1500 mm from the pin. "
        "What is the upward reaction at the roller?",
        "N",
        980 * 1.5 / 3.5,
        "Take moments about the pin. R_right × 3.5 m = 980 N × 1.5 m.",
    ),
    Case(
        "shaft-power",
        "Rotating shaft power",
        "A shaft delivers constant torque of 18 N·m at 1200 revolutions per minute. "
        "What mechanical power does the shaft deliver?",
        "A shaft delivers constant torque of 1800 N·cm at 20 revolutions per second. "
        "What mechanical power does the shaft deliver?",
        "W",
        18 * (1200 / 60) * 2 * pi,
        "Use P = torque × angular speed, with angular speed = 40π rad/s.",
    ),
    Case(
        "rigid-tank",
        "Internal energy in a rigid tank",
        "A sealed, rigid tank contains 0.75 kg of ideal gas. Its constant mass-specific "
        "heat capacity at constant volume is 718 J/(kg·K). The gas starts at 293.15 K "
        "and ends at 338.15 K. What is the increase in the gas internal energy?",
        "A sealed, rigid tank contains 750 g of ideal gas. Its constant mass-specific "
        "heat capacity at constant volume is 0.718 kJ/(kg·K). The gas starts at 20 °C "
        "and ends at 65 °C. What is the increase in the gas internal energy?",
        "J",
        0.75 * 718 * 45,
        "Use ΔU = m c_v ΔT. The temperature difference is 45 K in either representation.",
    ),
    Case(
        "pipe-continuity",
        "Steady incompressible continuity",
        "An incompressible fluid flows steadily through a full circular pipe with no "
        "branches or leaks. Where the internal diameter is 60 mm, the mean speed is "
        "1.8 m/s. What is the mean speed after the pipe narrows to 35 mm?",
        "An incompressible fluid flows steadily through a full circular pipe with no "
        "branches or leaks. Where the internal diameter is 6.0 cm, the mean speed is "
        "108 m/min. What is the mean speed after the pipe narrows to 0.035 m?",
        "m/s",
        1.8 * (60 / 35) ** 2,
        "Set A₁v₁ = A₂v₂, so v₂ = v₁ × (60/35)².",
    ),
)
BY_ID = {case.id: case for case in CASES}

GRADES = frozenset({
    "pass", "wrong_value", "wrong_unit", "wrong_value_and_unit", "invalid_answer",
})


@dataclass(frozen=True)
class Grade:
    status: str
    comparable_value: Decimal | None = None


def _unique_keys(items):
    fields = dict(items)
    if len(fields) != len(items):
        raise ValueError("duplicate JSON key")
    return fields


def _reject_constant(_value):
    raise ValueError("non-JSON number")


def strict_json(text, **number_parsers):
    return json.loads(
        text, object_pairs_hook=_unique_keys, parse_constant=_reject_constant, **number_parsers
    )


def grade(case, answer):
    """Grade structure, value and requested unit independently."""
    if len(answer) > MAX_ANSWER_CHARS:
        return Grade("invalid_answer")
    try:
        result = strict_json(answer, parse_int=Decimal, parse_float=Decimal)
        if not isinstance(result, dict) or set(result) != {"value", "unit"}:
            return Grade("invalid_answer")
        value, unit = result["value"], result["unit"]
        if not isinstance(value, Decimal) or not isinstance(unit, str):
            return Grade("invalid_answer")
        as_float = float(value)
        if not isfinite(as_float) or (as_float == 0 and value != 0):
            return Grade("invalid_answer")
    except (ValueError, OverflowError, RecursionError, DecimalException):
        return Grade("invalid_answer")

    value_ok = _within(value, case.expected, case.tolerance, ulp(case.expected))
    if unit == case.unit:
        return Grade("pass" if value_ok else "wrong_value", value)
    return Grade("wrong_unit" if value_ok else "wrong_value_and_unit")


def consistency(case, reference, converted):
    if reference is None or converted is None:
        return "unavailable"
    if _within(reference, converted, case.tolerance):
        return "consistent"
    return "inconsistent"


def _within(left, right, tolerance, roundoff=0):
    # Keep reply precision. Only the computed reference gets a binary roundoff allowance.
    with localcontext() as context:
        context.prec = MAX_ANSWER_CHARS + 640
        limit = Decimal(str(tolerance)) + Decimal(str(roundoff))
        return abs(Decimal(str(left)) - Decimal(str(right))) <= limit
