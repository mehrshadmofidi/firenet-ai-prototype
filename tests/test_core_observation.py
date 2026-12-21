"""Policy-observable state, and guards against ground-truth leakage."""

import dataclasses
import typing
import unittest

import firenet.core as core
from firenet.core import Observation, ValidationError
from tests import core_fixtures as fx
from tests._paths import PACKAGE_DIR
from tests.test_layering import _imported_modules

GROUND_TRUTH_TYPES = frozenset(
    {core.NetworkState, core.BaseStation, core.EdgeServer, core.TrafficFlow, core.EmergencyScenario}
)

# Fields that exist only in ground truth and must never appear in what a
# policy can see.
GROUND_TRUTH_ONLY_FIELDS = frozenset(
    {
        "demand_mbps",
        "capacity_mbps",
        "coverage_radius_m",
        "processing_delay_ms",
        "max_sessions",
        "source_position",
        "population_at_risk",
    }
)


def _reachable_dataclasses(root: type) -> set[type]:
    """All dataclass types reachable through the field annotations of ``root``."""
    seen: set[type] = set()
    pending: list[object] = [root]
    while pending:
        hint = pending.pop()
        if isinstance(hint, type) and dataclasses.is_dataclass(hint):
            if hint in seen:
                continue
            seen.add(hint)
            pending.extend(typing.get_type_hints(hint).values())
        else:
            pending.extend(typing.get_args(hint))
    return seen


class ObservationTest(unittest.TestCase):
    def test_valid_observation_and_age(self) -> None:
        observation = fx.observation()
        self.assertEqual(observation.age_s, 5.0)
        self.assertEqual(observation.flow_ids, frozenset({"drone-video-1"}))

    def test_fresh_observation_boundary(self) -> None:
        self.assertEqual(fx.observation(measured_at_s=120.0).age_s, 0.0)

    def test_measurements_cannot_come_from_the_future(self) -> None:
        with self.assertRaisesRegex(ValidationError, "measured_at_s"):
            fx.observation(measured_at_s=120.1)

    def test_unknowns_are_none_not_zero(self) -> None:
        observation = fx.observation(
            incident=None,
            estimated_population_at_risk=None,
            flows=(fx.observed_flow(latency_ms=None, approximate_position=None),),
        )
        self.assertIsNone(observation.incident)

    def test_ratio_bounds(self) -> None:
        for bad in (-0.1, 1.1):
            with self.subTest(loss_ratio=bad), self.assertRaises(ValidationError):
                fx.observed_flow(loss_ratio=bad)

    def test_flows_reference_only_observed_sites(self) -> None:
        with self.assertRaisesRegex(ValidationError, "unobserved station"):
            fx.observation(flows=(fx.observed_flow(serving_station_id="bs-2"),))
        with self.assertRaisesRegex(ValidationError, "unobserved edge server"):
            fx.observation(flows=(fx.observed_flow(edge_server_id="edge-9"),))

    def test_rejects_duplicates(self) -> None:
        with self.assertRaisesRegex(ValidationError, "duplicate"):
            fx.observation(flows=(fx.observed_flow(), fx.observed_flow()))


class LeakageGuardTest(unittest.TestCase):
    def test_no_ground_truth_type_is_reachable_from_observation(self) -> None:
        reachable = _reachable_dataclasses(Observation)
        self.assertEqual(reachable & GROUND_TRUTH_TYPES, set())
        self.assertIn(core.ObservedFlow, reachable)  # the walk really descends

    def test_no_ground_truth_only_field_is_observable(self) -> None:
        reachable = _reachable_dataclasses(Observation)
        for action in core.ACTION_TYPES:
            reachable.update(_reachable_dataclasses(action))
        self.assertFalse(reachable & GROUND_TRUTH_TYPES)
        for cls in reachable:
            names = {f.name for f in dataclasses.fields(cls)}
            with self.subTest(type=cls.__name__):
                self.assertEqual(names & GROUND_TRUTH_ONLY_FIELDS, set())

    def test_policy_facing_modules_do_not_import_ground_truth(self) -> None:
        forbidden = {"firenet.core.state", "firenet.core.scenario"}
        forbidden.update(f"firenet.core.{cls.__name__}" for cls in GROUND_TRUTH_TYPES)
        paths = [PACKAGE_DIR / "core" / name for name in ("observation.py", "actions.py")]
        for path in [*paths, *(PACKAGE_DIR / "policies").rglob("*.py")]:
            with self.subTest(module=path.name):
                self.assertEqual(_imported_modules(path) & forbidden, set())


if __name__ == "__main__":
    unittest.main()
