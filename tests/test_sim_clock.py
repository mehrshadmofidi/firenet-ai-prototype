"""Deterministic SimPy clock and exogenous schedule validation."""

import unittest
from collections.abc import Callable

from firenet.core import SiteStatus, ValidationError
from firenet.simulation import (
    ExogenousSchedule,
    SiteKind,
    SiteStatusChange,
    TimelineItem,
    run_timeline,
    synthetic_wildfire,
    to_ticks,
)
from tests import sim_fixtures as sf


class TicksTest(unittest.TestCase):
    def test_conversion(self) -> None:
        self.assertEqual(to_ticks(0.1 + 0.2, owner="t", field="x"), 300)  # float drift absorbed
        self.assertEqual(to_ticks(1_200, owner="t", field="x"), 1_200_000)

    def test_rejects_non_multiples_and_bad_values(self) -> None:
        for bad in (0.0005, -1.0, float("inf"), float("nan"), True, "1"):
            with self.subTest(value=bad), self.assertRaises(ValidationError):
                to_ticks(bad, owner="t", field="x")  # type: ignore[arg-type]


@sf.requires_simpy
class TimelineTest(unittest.TestCase):
    def test_total_order_and_exact_times(self) -> None:
        log: list[tuple[str, float]] = []

        def record(label: str) -> Callable[[float], None]:
            return lambda t: log.append((label, t))

        items = [
            TimelineItem(300, 1, 0, record("epoch@0.3")),
            TimelineItem(300, 0, 1, record("change-b@0.3")),
            TimelineItem(300, 0, 0, record("change-a@0.3")),
            TimelineItem(0, 0, 0, record("start")),
            TimelineItem(1_000, 2, 0, record("end")),
        ]
        self.assertEqual(run_timeline(items), 1_000)
        self.assertEqual(
            log,
            [
                ("start", 0.0),
                ("change-a@0.3", 0.3),
                ("change-b@0.3", 0.3),
                ("epoch@0.3", 0.3),
                ("end", 1.0),
            ],
        )

    def test_rejects_negative_ticks(self) -> None:
        with self.assertRaises(ValidationError):
            run_timeline([TimelineItem(-1, 0, 0, lambda t: None)])


class ScheduleTest(unittest.TestCase):
    def test_synthetic_scenario_is_valid_and_documented(self) -> None:
        bundle = synthetic_wildfire()
        self.assertGreaterEqual(len(bundle.scenario.assumptions), 5)
        self.assertTrue(any("illustrative" in a.lower() for a in bundle.scenario.assumptions))

    def test_rejects_unknown_sites_and_late_changes(self) -> None:
        scenario = sf.scenario_for(sf.two_cell_template(), duration_s=100.0)

        def change(**kw: object) -> SiteStatusChange:
            values: dict[str, object] = dict(
                time_s=10.0,
                site_kind=SiteKind.BASE_STATION,
                site_id="bs-a",
                status=SiteStatus.FAILED,
            )
            values.update(kw)
            return SiteStatusChange(**values)  # type: ignore[arg-type]

        ExogenousSchedule(site_changes=(change(),)).check_against(scenario)
        for bad in (
            change(site_id="edge-x"),
            change(site_kind=SiteKind.EDGE_SERVER),
            change(time_s=100.5),
        ):
            with self.subTest(change=bad), self.assertRaises(ValidationError):
                ExogenousSchedule(site_changes=(bad,)).check_against(scenario)
        with self.assertRaises(ValidationError):
            change(status="failed")
        with self.assertRaises(ValidationError):
            ExogenousSchedule(site_changes=[change()])  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
