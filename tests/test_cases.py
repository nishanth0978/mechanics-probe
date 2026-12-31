import json
from decimal import Decimal
from math import pi
from unittest import TestCase

from mechanics_probe.cases import BY_ID, CASES, PACK, consistency, grade


class EngineeringCases(TestCase):
    def test_reference_values_match_manual_work(self):
        # Rounded hand results, calculated independently of the pack code.
        manual = {
            "beam-reaction": ("N", 420.0),
            "shaft-power": ("W", 2261.94671058),
            "rigid-tank": ("J", 24232.5),
            "pipe-continuity": ("m/s", 5.2897959184),
        }
        self.assertEqual(PACK, "mechanics-si-v1")
        self.assertEqual(len(BY_ID), len(CASES))
        self.assertEqual(set(manual), set(BY_ID))
        for case in CASES:
            with self.subTest(case=case.id):
                unit, value = manual[case.id]
                self.assertEqual(case.unit, unit)
                self.assertAlmostEqual(case.expected, value, places=7)

    def test_converted_inputs_preserve_the_physical_quantities(self):
        # Use the converted prompts and a different form of each equation.
        self.assertAlmostEqual(BY_ID["beam-reaction"].expected, (1500 / 3500) * 0.980 * 1000)
        self.assertAlmostEqual(BY_ID["shaft-power"].expected, 20 * (1800 / 100) * (2 * pi))
        self.assertAlmostEqual(BY_ID["rigid-tank"].expected, (0.718 * (65 - 20)) * 750)
        area_up, area_down = pi * (0.06 / 2) ** 2, pi * (0.035 / 2) ** 2
        self.assertAlmostEqual(BY_ID["pipe-continuity"].expected, area_up * (108 / 60) / area_down)

    def test_four_scoring_outcomes_and_symmetric_tolerance(self):
        case = BY_ID["beam-reaction"]
        for value, unit, status in (
            (417.9, "N", "pass"), (422.1, "N", "pass"),
            (417.89, "N", "wrong_value"), (422.11, "N", "wrong_value"),
            (420, "kN", "wrong_unit"), (0.42, "kN", "wrong_value_and_unit"),
        ):
            with self.subTest(value=value, unit=unit):
                result = grade(case, json.dumps({"value": value, "unit": unit}))
                self.assertEqual(result.status, status)
                self.assertEqual(result.comparable_value, Decimal(str(value)) if unit == "N" else None)

    def test_invalid_numbers_and_noncompliant_json(self):
        case = BY_ID["beam-reaction"]
        for text in (
            '{}', '[]', '{"value":420,"unit":"N","note":1}', '{"value":420}',
            '{"value":420,"value":2,"unit":"N"}', '{"value":true,"unit":"N"}',
            '{"value":"420","unit":"N"}', '{"value":NaN,"unit":"N"}',
            '{"value":1e500,"unit":"N"}', '{"value":420,"unit":1}', ' ' * 5000,
            'answer: {"value":420,"unit":"N"}', '```json\n{"value":420,"unit":"N"}\n```',
        ):
            with self.subTest(text=text[:80]):
                self.assertEqual(grade(case, text).status, "invalid_answer")

    def test_truth_and_consistency_are_independent(self):
        case = BY_ID["beam-reaction"]
        self.assertEqual(consistency(case, 250, 250.5), "consistent")
        self.assertEqual(consistency(case, 418, 422), "inconsistent")
        self.assertEqual(consistency(case, 420, None), "unavailable")

    def test_pair_tolerance_does_not_expand_with_numeric_magnitude(self):
        case = BY_ID["beam-reaction"]
        first = grade(case, '{"value":100000000000000000000.0,"unit":"N"}')
        second = grade(case, '{"value":100000000000000000003.0,"unit":"N"}')
        self.assertEqual((first.status, second.status), ("wrong_value", "wrong_value"))
        self.assertEqual(consistency(case, first.comparable_value, second.comparable_value),
                         "inconsistent")
        self.assertEqual(consistency(case, 1e100, 1.0000000000000002e100), "inconsistent")
        self.assertEqual(consistency(case, 420, 422.1), "consistent")
