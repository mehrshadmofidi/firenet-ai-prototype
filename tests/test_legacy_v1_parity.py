"""Parity of the V2 compatibility function with the original V1 source.

The reference is not a transcription: the V1 decision block is extracted
from the preserved ``app.py`` (pinned by hash in
``test_legacy_preservation.py``) and executed directly.
"""

import itertools
import random
import textwrap
import unittest
from collections.abc import Callable

from firenet.policies import (
    LegacyCondition,
    LegacyV1Inputs,
    evaluate_legacy_v1,
    legacy_v1_api_plan,
)
from tests._paths import REPO_ROOT

_START = "    actions = []\n"
_END = "    api_plan = list(dict.fromkeys(api_plan))\n"


def _v1_reference() -> Callable[[float, float, float, float], list[str]]:
    source = (REPO_ROOT / "app.py").read_text(encoding="utf-8")
    start = source.index(_START)
    end = source.index(_END, start) + len(_END)
    block = textwrap.dedent(source[start:end])
    code = compile(block, "app.py[V1 decision block]", "exec")

    def run(latency: float, congestion: float, coverage: float, civilians: float) -> list[str]:
        namespace: dict[str, object] = {
            "latency": latency,
            "congestion": congestion,
            "coverage": coverage,
            "civilians": civilians,
        }
        exec(code, {"__builtins__": {"list": list, "dict": dict}}, namespace)
        plan = namespace["api_plan"]
        assert isinstance(plan, list)
        return plan

    return run


V1 = _v1_reference()
# Every V1 threshold with its neighbours, plus V1 slider bounds.
LATENCIES = (5, 19, 20, 20.0001, 21, 160)
CONGESTIONS = (0, 59, 60, 60.5, 61, 100)
COVERAGES = (0, 69, 69.999, 70, 71, 100)
CIVILIANS = (0, 499, 500, 501, 3_000)


class LegacyParityTest(unittest.TestCase):
    def test_extracted_block_is_the_expected_v1_code(self) -> None:
        self.assertEqual(
            V1(21, 61, 69, 501),
            [
                "Quality on Demand",
                "Connectivity Insights",
                "Device Location",
                "Edge Site Selection",
            ],
        )

    def test_boundary_grid_matches_v1(self) -> None:
        for args in itertools.product(LATENCIES, CONGESTIONS, COVERAGES, CIVILIANS):
            with self.subTest(inputs=args):
                self.assertEqual(legacy_v1_api_plan(*args), V1(*args))

    def test_random_slider_values_match_v1(self) -> None:
        rng = random.Random(2026)
        for _ in range(5_000):
            args = (
                rng.randint(5, 160),
                rng.randint(0, 100),
                rng.randint(0, 100),
                rng.randint(0, 3_000),
            )
            self.assertEqual(legacy_v1_api_plan(*args), V1(*args), args)

    def test_strict_inequalities(self) -> None:
        self.assertEqual(legacy_v1_api_plan(20, 60, 70, 500), [])
        self.assertEqual(V1(20, 60, 70, 500), [])

    def test_partial_evaluation_never_guesses(self) -> None:
        plan = evaluate_legacy_v1(
            LegacyV1Inputs(
                latency_ms=25.0, congestion_percent=None, coverage_percent=None, civilians=600
            )
        )
        self.assertEqual([str(a) for a in plan.apis], ["Quality on Demand", "Device Location"])
        self.assertEqual(
            plan.unevaluated, (LegacyCondition.CONGESTION, LegacyCondition.WEAK_COVERAGE)
        )
        self.assertFalse(plan.complete)

    def test_complete_partial_plan_equals_exact_plan(self) -> None:
        for args in itertools.product(LATENCIES, CONGESTIONS, COVERAGES, CIVILIANS):
            plan = evaluate_legacy_v1(
                LegacyV1Inputs(
                    latency_ms=args[0],
                    congestion_percent=args[1],
                    coverage_percent=args[2],
                    civilians=args[3],
                )
            )
            self.assertTrue(plan.complete)
            self.assertEqual([str(a) for a in plan.apis], V1(*args))

    def test_inputs_reject_non_numbers(self) -> None:
        bad_values: tuple[object, ...] = (True, "20", float("nan"))
        for bad in bad_values:
            with self.subTest(value=bad), self.assertRaises(ValueError):
                LegacyV1Inputs(
                    latency_ms=bad,  # type: ignore[arg-type]
                    congestion_percent=None,
                    coverage_percent=None,
                    civilians=None,
                )


if __name__ == "__main__":
    unittest.main()
