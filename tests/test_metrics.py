"""Metric definitions against hand-calculated fixtures.

Fixture episode (horizon 30 s, one 10 Mbps station ``s``):

====  ======  =====================================  ===================================
k     t, w    flow A (video, d=4, budget 50 ms)      flow B (civilian, d=6, budget 100)
====  ======  =====================================  ===================================
0     0, 10   served, x=4, l=20, STANDARD            served, x=6, l=40
1     10, 20  served, x=4, l=60, HIGH (override)     blocked (x=0)
2     30, 0   terminal sample: station failed, A and B disconnected (zero weight)
====  ======  =====================================  ===================================

Flow C (sensor telemetry) has zero demand throughout and is excluded from
every flow metric. Expected values are derived in each test's docstring.
"""

import math
import unittest
from fractions import Fraction
from typing import Any

from firenet.core import (
    BaseStation,
    EventKind,
    NetworkState,
    Position,
    PrioritizeFlow,
    Priority,
    ReleaseFlowPriority,
    SimulationEvent,
    SiteStatus,
    TrafficClass,
    TrafficFlow,
    ValidationError,
)
from firenet.metrics import (
    METRICS,
    MetricValue,
    Scope,
    ServiceClass,
    StateSample,
    action_metrics,
    check_episode,
    episode_metrics,
    jain_index,
    validity_ends,
    weighted_quantile,
)
from firenet.metrics.episode import NO_ACTIVE_FLOWS, NO_OFFERED_VOLUME, NO_SERVED_TIME
from firenet.network.trace import action_payload, payload
from tests._paths import REPO_ROOT

S, F, D = ServiceClass.SERVED, ServiceClass.DISCONNECTED, ServiceClass.BLOCKED
VIDEO, CIVIL, SENSOR = (
    TrafficClass.RESPONDER_VIDEO,
    TrafficClass.CIVILIAN_BEST_EFFORT,
    TrafficClass.SENSOR_TELEMETRY,
)
SPEC = {"A": (VIDEO, 4.0, 50.0), "B": (CIVIL, 6.0, 100.0), "C": (SENSOR, 0.0, 1000.0)}
BASE = {"A": Priority.STANDARD, "B": Priority.STANDARD, "C": Priority.STANDARD}


def flow(
    fid: str, *, x: float, latency: float | None, priority: Priority = Priority.STANDARD
) -> TrafficFlow:
    traffic_class, demand, budget = SPEC[fid]
    served = latency is not None
    return TrafficFlow(
        flow_id=fid,
        traffic_class=traffic_class,
        priority=priority,
        source_position=Position(x_m=0.0, y_m=0.0),
        demand_mbps=demand,
        latency_budget_ms=budget,
        serving_station_id="s" if served else None,
        edge_server_id=None,
        throughput_mbps=x,
        latency_ms=latency,
        loss_ratio=(0.0 if demand == 0 else (demand - x) / demand) if served else 1.0,
    )


def sample(
    t: float,
    until: float,
    flows: list[TrafficFlow],
    service: dict[str, ServiceClass],
    *,
    status: SiteStatus = SiteStatus.OPERATIONAL,
) -> StateSample:
    station = BaseStation(
        station_id="s",
        position=Position(x_m=0.0, y_m=0.0),
        coverage_radius_m=100.0,
        capacity_mbps=10.0,
        status=status,
    )
    carried = sum(f.throughput_mbps for f in flows if f.serving_station_id == "s")
    return StateSample(
        state=NetworkState(time_s=t, base_stations=(station,), edge_servers=(), flows=tuple(flows)),
        valid_until_s=until,
        station_utilization={"s": None if status is SiteStatus.FAILED else carried / 10.0},
        edge_utilization={},
        flow_service=service,
    )


def fixture_samples(horizon: float = 30.0) -> list[StateSample]:
    return [
        sample(
            0.0,
            10.0,
            [flow("A", x=4, latency=20), flow("B", x=6, latency=40), flow("C", x=0, latency=5)],
            {"A": S, "B": S, "C": S},
        ),
        sample(
            10.0,
            30.0,
            [
                flow("A", x=4, latency=60, priority=Priority.HIGH),
                flow("B", x=0, latency=None),
                flow("C", x=0, latency=5),
            ],
            {"A": S, "B": D, "C": S},
        ),
        sample(
            30.0,
            horizon,
            [
                flow("A", x=0, latency=None),
                flow("B", x=0, latency=None),
                flow("C", x=0, latency=None),
            ],
            {"A": F, "B": F, "C": F},
            status=SiteStatus.FAILED,
        ),
    ]


def as_table(values: tuple[MetricValue, ...]) -> dict[tuple[str, str, str], MetricValue]:
    return {v.key: v for v in values}


class QuantileAndFairnessTest(unittest.TestCase):
    def test_weighted_quantile_hand_cases(self) -> None:
        pairs = [(100.0, 10), (10.0, 90)]
        self.assertEqual(weighted_quantile(pairs, Fraction(50, 100)), 10.0)
        self.assertEqual(weighted_quantile(pairs, Fraction(90, 100)), 10.0)  # exact boundary
        self.assertEqual(weighted_quantile(pairs, Fraction(91, 100)), 100.0)
        self.assertEqual(weighted_quantile(pairs, Fraction(1)), 100.0)
        self.assertEqual(weighted_quantile([(5.0, 0), (7.0, 3)], Fraction(1, 100)), 7.0)
        self.assertIsNone(weighted_quantile([(5.0, 0)], Fraction(1, 2)))
        self.assertIsNone(weighted_quantile([], Fraction(1, 2)))

    def test_weighted_quantile_rejects_bad_input(self) -> None:
        for level in (Fraction(0), Fraction(11, 10)):
            with self.assertRaises(ValidationError):
                weighted_quantile([(1.0, 1)], level)
        for pairs in ([(1.0, -1)], [(math.nan, 1)], [(1.0, 1.5)]):
            with self.assertRaises(ValidationError):
                weighted_quantile(pairs, Fraction(1, 2))  # type: ignore[arg-type]

    def test_jain_index(self) -> None:
        self.assertEqual(jain_index([1.0, 1.0]), 1.0)
        self.assertEqual(jain_index([1.0, 0.0]), 0.5)
        self.assertAlmostEqual(jain_index([1.0, 2.0, 3.0]) or 0.0, 36 / 42)
        self.assertIsNone(jain_index([]))
        self.assertIsNone(jain_index([0.0, 0.0]))
        with self.assertRaises(ValidationError):
            jain_index([-1.0])


class IntervalTest(unittest.TestCase):
    def test_terminal_and_partial_intervals(self) -> None:
        self.assertEqual(validity_ends([0.0, 30.0, 60.0], 60.0), (30.0, 60.0, 60.0))  # terminal
        self.assertEqual(validity_ends([0.0, 30.0, 60.0], 75.0), (30.0, 60.0, 75.0))  # partial
        self.assertEqual(validity_ends([0.0], 0.001), (0.001,))

    def test_invalid_sample_times(self) -> None:
        for times, horizon in (
            ([], 1.0),
            ([1.0], 2.0),
            ([0.0, 0.0], 1.0),
            ([0.0, 2.0], 1.0),
            ([0.0, 0.0005], 1.0),
        ):
            with self.subTest(times=times), self.assertRaises(ValidationError):
                validity_ends(times, horizon)

    def test_episode_must_be_contiguous_with_fixed_topology(self) -> None:
        samples = fixture_samples()
        check_episode(samples, 30.0)
        with self.assertRaises(ValidationError):
            check_episode(samples[1:], 30.0)  # does not start at 0
        with self.assertRaises(ValidationError):
            check_episode(samples, 40.0)
        with self.assertRaises(ValidationError):
            check_episode([], 1.0)
        renamed = sample(10.0, 30.0, [flow("A", x=0, latency=None)], {"A": F})
        with self.assertRaises(ValidationError):
            check_episode([samples[0], renamed, samples[2]], 30.0)


class StateSampleTest(unittest.TestCase):
    def test_invariants(self) -> None:
        good = fixture_samples()[0]
        state = good.state
        cases: list[dict[str, Any]] = [
            {"valid_until_s": -1.0},
            {"valid_until_s": 10.0005},
            {"station_utilization": {"s": None}},  # None although operational
            {"station_utilization": {"x": 0.1}},
            {"station_utilization": {"s": 1.5}},
            {"flow_service": {"A": S, "B": S}},
            {"flow_service": {"A": D, "B": S, "C": S}},  # served flow marked blocked
            {"flow_service": {"A": S, "B": S, "C": "served"}},
            {"edge_utilization": [("e", 0.1)]},
        ]
        base = {
            "state": state,
            "valid_until_s": 10.0,
            "station_utilization": good.station_utilization,
            "edge_utilization": {},
            "flow_service": good.flow_service,
        }
        for overrides in cases:
            with self.subTest(overrides=overrides), self.assertRaises(ValidationError):
                StateSample(**{**base, **overrides})
        self.assertEqual(good.weight_ms, 10_000)

    def test_blocked_requires_demand(self) -> None:
        with self.assertRaises(ValidationError):
            sample(0.0, 1.0, [flow("C", x=0, latency=None)], {"C": D})


class EpisodeFixtureTest(unittest.TestCase):
    def setUp(self) -> None:
        self.m = as_table(episode_metrics(fixture_samples(), (), base_priorities=BASE))

    def value(self, scope_id: str, metric: str) -> float | int | None:
        return self.m[("traffic_class", scope_id, metric)].value

    def test_volumes_and_delivery(self) -> None:
        """offered = 4 + 6 = 10 Mbps; carried volume = 10 s x 10 Mbps + 20 s x 4 Mbps = 180 Mbit.

        throughput = 180 Mbit / 30 s = 6 Mbps; delivery = 180 / 300 = 0.6; loss = 0.4.
        """
        self.assertEqual(self.value("all", "active_flows"), 2)
        self.assertEqual(self.value("all", "zero_demand_flows"), 1)
        self.assertEqual(self.value("all", "offered_load_mbps"), 10.0)
        self.assertEqual(self.value("all", "throughput_mbps"), 6.0)
        self.assertEqual(self.value("all", "delivery_ratio"), 0.6)
        self.assertAlmostEqual(self.value("all", "loss_ratio") or 0.0, 0.4)

    def test_service_states(self) -> None:
        """Active flow-time 2 x 30 = 60 s: served 30 + 10, blocked 20, disconnected 0.

        The terminal sample (both flows disconnected) has zero weight.
        """
        self.assertEqual(self.value("all", "service_availability"), 40 / 60)
        self.assertEqual(self.value("all", "starvation_ratio"), 20 / 60)
        self.assertEqual(self.value("all", "disconnection_ratio"), 0.0)
        self.assertEqual(self.value("all", "connectivity_availability"), 1.0)
        self.assertEqual(self.value("all", "starved_flows"), 1)
        self.assertEqual(self.value("all", "served_flow_time_s"), 40.0)

    def test_latency_is_conditional_and_time_weighted(self) -> None:
        """mean = (10 x 20 + 20 x 60 + 10 x 40) / 40 = 45 ms.

        Weighted values 20 (10 s), 40 (10 s), 60 (20 s): P50 reaches 20 of 40 s
        at 40 ms; P95 and P99 are 60 ms. Flow C (no demand) is excluded.
        """
        self.assertEqual(self.value("all", "mean_latency_ms"), 45.0)
        self.assertEqual(self.value("all", "p50_latency_ms"), 40.0)
        self.assertEqual(self.value("all", "p95_latency_ms"), 60.0)
        self.assertEqual(self.value("all", "p99_latency_ms"), 60.0)

    def test_sla_fairness_and_priority(self) -> None:
        """SLA: A over budget for 20 s, B blocked for 20 s -> 40 / 60.

        Exceedance among served flow-time: 20 / 40. Jain over per-flow delivery
        r_A = 1, r_B = 60 / 180 = 1/3: (4/3)^2 / (2 x 10/9) = 0.8. A holds HIGH
        (base STANDARD) for 20 of 60 active flow-seconds.
        """
        self.assertEqual(self.value("all", "sla_violation_ratio"), 40 / 60)
        self.assertEqual(self.value("all", "latency_budget_exceedance_ratio"), 0.5)
        self.assertAlmostEqual(self.value("all", "jain_fairness_index") or 0.0, 0.8)
        self.assertEqual(self.value("all", "priority_override_ratio"), 20 / 60)

    def test_per_class_and_missing_values(self) -> None:
        self.assertAlmostEqual(self.value("responder_video", "mean_latency_ms") or 0.0, 1400 / 30)
        self.assertEqual(self.value("civilian_best_effort", "starvation_ratio"), 2 / 3)
        self.assertEqual(self.value("civilian_best_effort", "mean_latency_ms"), 40.0)
        sensor = {
            k[2]: v for k, v in self.m.items() if k[:2] == ("traffic_class", "sensor_telemetry")
        }
        self.assertEqual(sensor["active_flows"].value, 0)
        self.assertEqual(sensor["offered_load_mbps"].value, 0.0)  # a true zero, not a missing value
        for metric, reason in (
            ("delivery_ratio", NO_OFFERED_VOLUME),
            ("service_availability", NO_ACTIVE_FLOWS),
            ("mean_latency_ms", NO_SERVED_TIME),
            ("p95_latency_ms", NO_SERVED_TIME),
            ("jain_fairness_index", NO_ACTIVE_FLOWS),
        ):
            self.assertIsNone(sensor[metric].value)
            self.assertEqual(sensor[metric].missing_reason, reason)
        absent = {k[1] for k in self.m if k[0] == "traffic_class"}
        self.assertEqual(
            absent, {"all", "responder_video", "civilian_best_effort", "sensor_telemetry"}
        )

    def test_station_metrics(self) -> None:
        """Utilization 1.0 for 10 s, then 0.4 for 20 s: 18 / 30 = 0.6.

        The failed terminal sample weighs 0.
        """
        self.assertAlmostEqual(self.m[("station", "s", "mean_utilization")].value or 0.0, 0.6)
        self.assertEqual(self.m[("station", "s", "failed_time_ratio")].value, 0.0)

    def test_partial_final_interval_counts(self) -> None:
        """With the horizon at 35 s the last (disconnected) sample holds for 5 s."""
        m = as_table(episode_metrics(fixture_samples(35.0), (), base_priorities=BASE))
        self.assertEqual(m[("traffic_class", "all", "disconnection_ratio")].value, 10 / 70)
        self.assertEqual(m[("traffic_class", "all", "service_availability")].value, 40 / 70)
        self.assertEqual(m[("traffic_class", "all", "mean_latency_ms")].value, 45.0)  # unchanged
        self.assertEqual(m[("station", "s", "failed_time_ratio")].value, 5 / 35)
        self.assertAlmostEqual(m[("station", "s", "mean_utilization")].value or 0.0, 0.6)

    def test_survivorship_is_visible(self) -> None:
        """B's conditional latency (40 ms) covers only its served time.

        Availability and the SLA ratio expose its 20 s of starvation.
        """
        civil = {k[2]: v.value for k, v in self.m.items() if k[1] == "civilian_best_effort"}
        self.assertEqual(civil["mean_latency_ms"], 40.0)
        self.assertEqual(civil["service_availability"], 1 / 3)
        self.assertEqual(civil["sla_violation_ratio"], 2 / 3)

    def test_input_validation(self) -> None:
        samples = fixture_samples()
        with self.assertRaises(ValidationError):
            episode_metrics([], (), base_priorities=BASE)
        with self.assertRaises(ValidationError):
            episode_metrics(samples, (), base_priorities={"A": Priority.STANDARD})
        zero = [sample(0.0, 0.0, [flow("A", x=0, latency=None)], {"A": F})]
        with self.assertRaises(ValidationError):
            episode_metrics(zero, (), base_priorities={"A": Priority.STANDARD})


def event(seq: int, kind: EventKind, entity: str | None, **fields: object) -> SimulationEvent:
    return SimulationEvent(
        sequence=seq, time_s=float(seq), kind=kind, entity_id=entity, payload=payload(**fields)
    )


class ActionMetricsTest(unittest.TestCase):
    def test_counts(self) -> None:
        prioritize = action_payload(
            PrioritizeFlow(flow_id="A", priority=Priority.HIGH, duration_s=5.0)
        )
        release = action_payload(ReleaseFlowPriority(flow_id="A"))
        events = [
            event(0, EventKind.OBSERVATION_EMITTED, None, epoch=0, observation={}),
            event(1, EventKind.ACTION_REQUESTED, "A", epoch=0, action=prioritize),
            event(
                2,
                EventKind.ACTION_APPLIED,
                "A",
                epoch=0,
                origin="policy",
                action=prioritize,
                changed=True,
                expires_at_s=6.0,
            ),
            event(3, EventKind.ACTION_REQUESTED, "A", epoch=0, action=release),
            event(4, EventKind.ACTION_REJECTED, "A", epoch=0, action=release, reason="x"),
            event(
                5,
                EventKind.ACTION_APPLIED,
                "A",
                epoch=1,
                origin="expiry",
                action=release,
                changed=True,
                expires_at_s=None,
            ),
        ]
        m = {(v.scope, v.scope_id, v.metric): v.value for v in action_metrics(events)}
        self.assertEqual(m[(Scope.EPISODE, "all", "decisions")], 1)
        self.assertEqual(m[(Scope.EPISODE, "all", "actions_requested")], 2)
        self.assertEqual(m[(Scope.EPISODE, "all", "actions_applied")], 1)
        self.assertEqual(m[(Scope.EPISODE, "all", "actions_rejected")], 1)
        self.assertEqual(m[(Scope.EPISODE, "all", "holds_expired")], 1)
        self.assertEqual(m[(Scope.EPISODE, "all", "rejection_rate")], 0.5)
        self.assertEqual(m[(Scope.ACTION_TYPE, "ReleaseFlowPriority", "actions_rejected")], 1)
        self.assertEqual(m[(Scope.ACTION_TYPE, "AssignEdgeServer", "actions_requested")], 0)
        none = {v.metric: v for v in action_metrics([])}
        self.assertIsNone(none["rejection_rate"].value)

    def test_rejects_unknown_payloads(self) -> None:
        release = action_payload(ReleaseFlowPriority(flow_id="A"))
        bad = [
            event(
                0,
                EventKind.ACTION_APPLIED,
                "A",
                epoch=0,
                origin="magic",
                action=release,
                changed=True,
                expires_at_s=None,
            ),
            SimulationEvent(
                sequence=0,
                time_s=0.0,
                kind=EventKind.ACTION_REQUESTED,
                entity_id="A",
                payload={"payload_version": 2, "action": release},
            ),
            event(0, EventKind.ACTION_REQUESTED, "A", epoch=0),
            event(
                0,
                EventKind.ACTION_REQUESTED,
                "A",
                epoch=0,
                action={**release, "type": "LaunchRocket"},
            ),
        ]
        for index, item in enumerate(bad):
            with self.subTest(case=index), self.assertRaises(ValidationError):
                action_metrics([item])


class RegistryTest(unittest.TestCase):
    def test_metric_value_contract(self) -> None:
        with self.assertRaises(ValidationError):
            MetricValue(Scope.EPISODE, "all", "decisions", None)
        with self.assertRaises(ValidationError):
            MetricValue(Scope.EPISODE, "all", "decisions", 1, "reason")
        with self.assertRaises(ValidationError):
            MetricValue(Scope.EPISODE, "all", "rejection_rate", math.nan)
        with self.assertRaises(ValidationError):
            MetricValue(Scope.EPISODE, "all", "made_up", 1)
        with self.assertRaises(ValidationError):
            MetricValue(Scope.EPISODE, "all", "decisions", True)

    def test_every_metric_is_emitted_and_documented(self) -> None:
        emitted = {
            (v.scope, v.metric)
            for v in episode_metrics(fixture_samples(), (), base_priorities=BASE)
        }
        self.assertEqual(
            emitted - {(Scope.EDGE_SERVER, m) for m in ("mean_utilization", "failed_time_ratio")},
            set(METRICS)
            - {(Scope.EDGE_SERVER, m) for m in ("mean_utilization", "failed_time_ratio")},
        )
        document = (REPO_ROOT / "docs" / "metrics.md").read_text(encoding="utf-8")
        for scope, name in METRICS:
            with self.subTest(metric=name):
                self.assertIn(f"`{name}`", document)
                self.assertIn(f"`{scope.value}`", document)


if __name__ == "__main__":
    unittest.main()
