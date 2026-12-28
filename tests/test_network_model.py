"""Analytic network model: allocation, latency, loss, attachment and failures."""

import math
import random
import unittest

from firenet.core import Priority, SiteStatus, TrafficClass, TrafficFlow, ValidationError
from firenet.network import (
    allocate_station,
    max_min_fair_share,
    station_sojourn_ms,
)
from firenet.network.model import FIBRE_PROPAGATION_SPEED_M_PER_S, effective_capacity_mbps
from tests import sim_fixtures as sf


def latency(flow: TrafficFlow) -> float:
    """Latency of a flow the test expects to be served."""
    assert flow.latency_ms is not None, f"{flow.flow_id} is unserved"
    return flow.latency_ms


class MaxMinFairShareTest(unittest.TestCase):
    def test_hand_computed_cases(self) -> None:
        cases = [
            (([10.0, 10.0], 30.0), [10.0, 10.0]),  # under load: everyone satisfied
            (([10.0, 10.0, 10.0], 15.0), [5.0, 5.0, 5.0]),  # equal split
            (([2.0, 10.0, 10.0], 12.0), [2.0, 5.0, 5.0]),  # small flow satisfied first
            (([0.0, 5.0], 0.0), [0.0, 0.0]),  # zero capacity
            (([], 10.0), []),
        ]
        for (demands, capacity), expected in cases:
            with self.subTest(demands=demands, capacity=capacity):
                self.assertEqual(max_min_fair_share(demands, capacity), expected)

    def test_randomized_properties(self) -> None:
        rng = random.Random(1)
        for _ in range(500):
            demands = [rng.choice([0.0, rng.random() * 50]) for _ in range(rng.randrange(1, 8))]
            capacity = rng.random() * 120
            shares = max_min_fair_share(demands, capacity)
            self.assertTrue(all(0 <= s <= d for s, d in zip(shares, demands, strict=True)))
            self.assertLessEqual(sum(shares), capacity * (1 + 1e-12))
            self.assertAlmostEqual(sum(shares), min(sum(demands), capacity), places=9)
            # Max-min: a flow cut below its demand gets at least every other share.
            for s, d in zip(shares, demands, strict=True):
                if s < d - 1e-12:
                    self.assertGreaterEqual(s + 1e-9, max(shares))


class AllocationTest(unittest.TestCase):
    def test_strict_priority_competition(self) -> None:
        allocation = allocate_station(
            [
                ("hi", Priority.HIGH, 80.0),
                ("std-1", Priority.STANDARD, 40.0),
                ("std-2", Priority.STANDARD, 40.0),
                ("bg", Priority.BACKGROUND, 5.0),
            ],
            100.0,
        )
        self.assertEqual(allocation, {"hi": 80.0, "std-1": 10.0, "std-2": 10.0, "bg": 0.0})

    def test_higher_level_cut_starves_lower_levels(self) -> None:
        allocation = allocate_station(
            [
                ("a", Priority.MISSION_CRITICAL, 60.0),
                ("b", Priority.MISSION_CRITICAL, 60.0),
                ("c", Priority.STANDARD, 1.0),
            ],
            100.0,
        )
        self.assertEqual(allocation, {"a": 50.0, "b": 50.0, "c": 0.0})


class SojournTest(unittest.TestCase):
    def test_hand_computed_preemptive_priority_formula(self) -> None:
        # Service time L / C = 12000 bit / 100 Mbit/s = 0.12 ms.
        sojourn = station_sojourn_ms(
            capacity_mbps=100.0, sigma_higher=0.2, sigma_including=0.5, params=sf.model_params()
        )
        self.assertAlmostEqual(sojourn, 0.12 / (0.8 * 0.5))

    def test_saturation_and_cap(self) -> None:
        params = sf.model_params()
        for sigma in (1.0, 1.0 - 1e-12, 0.999999):
            with self.subTest(sigma=sigma):
                value = station_sojourn_ms(
                    capacity_mbps=100.0, sigma_higher=0.0, sigma_including=sigma, params=params
                )
                self.assertEqual(value, 200.0)
                self.assertTrue(math.isfinite(value))

    def test_rejects_zero_capacity(self) -> None:
        with self.assertRaises(ValidationError):
            station_sojourn_ms(
                capacity_mbps=0.0, sigma_higher=0.0, sigma_including=0.0, params=sf.model_params()
            )


class EvaluateNetworkTest(unittest.TestCase):
    def test_attachment_latency_and_utilization(self) -> None:
        snapshot = sf.evaluate(sf.two_cell_template())
        flows = {f.flow_id: f for f in snapshot.state.flows}
        self.assertEqual(flows["near-a"].serving_station_id, "bs-a")
        self.assertEqual(flows["overlap"].serving_station_id, "bs-b")  # nearer cell wins
        # 10 access + 0.12 / (1 * 0.9) sojourn + 30 remote
        self.assertAlmostEqual(latency(flows["near-a"]), 10 + 0.12 / 0.9 + 30)
        self.assertEqual(flows["near-a"].loss_ratio, 0.0)
        self.assertEqual(dict(snapshot.station_utilization), {"bs-a": 0.1, "bs-b": 0.1})

    def test_template_performance_fields_are_ignored(self) -> None:
        state = sf.two_cell_template()
        snapshot = sf.evaluate(state, time_s=5.0)
        self.assertEqual(snapshot.state.time_s, 5.0)
        self.assertTrue(all(f.serving_station_id is not None for f in snapshot.state.flows))

    def test_priority_competition_on_one_station(self) -> None:
        state = sf.template(
            [sf.station("bs", 0, 0)], [sf.flow("a", 10, 0, 80.0), sf.flow("b", 20, 0, 80.0)]
        )
        equal = {f.flow_id: f for f in sf.evaluate(state).state.flows}
        self.assertEqual((equal["a"].throughput_mbps, equal["b"].throughput_mbps), (50.0, 50.0))
        self.assertAlmostEqual(equal["a"].loss_ratio, 30 / 80)
        prioritized = {
            f.flow_id: f
            for f in sf.evaluate(
                state, priorities={"a": Priority.MISSION_CRITICAL, "b": Priority.STANDARD}
            ).state.flows
        }
        self.assertEqual(prioritized["a"].throughput_mbps, 80.0)
        self.assertEqual(prioritized["b"].throughput_mbps, 20.0)
        self.assertLess(latency(prioritized["a"]), latency(equal["a"]))
        self.assertEqual(prioritized["b"].latency_ms, 10 + 200 + 30)  # saturated class

    def test_starved_flow_is_recorded_unserved(self) -> None:
        state = sf.template(
            [sf.station("bs", 0, 0)], [sf.flow("big", 10, 0, 150.0), sf.flow("small", 20, 0, 1.0)]
        )
        flows = {
            f.flow_id: f
            for f in sf.evaluate(
                state, priorities={"big": Priority.HIGH, "small": Priority.BACKGROUND}
            ).state.flows
        }
        self.assertEqual(flows["big"].throughput_mbps, 100.0)
        self.assertIsNone(flows["small"].serving_station_id)
        self.assertEqual((flows["small"].loss_ratio, flows["small"].latency_ms), (1.0, None))

    def test_zero_demand_flow_is_served_without_loss(self) -> None:
        state = sf.template([sf.station("bs", 0, 0)], [sf.flow("idle", 10, 0, 0.0)])
        idle = sf.evaluate(state).state.flows[0]
        self.assertEqual((idle.serving_station_id, idle.loss_ratio), ("bs", 0.0))

    def test_failed_station_reattaches_or_drops(self) -> None:
        snapshot = sf.evaluate(
            sf.two_cell_template(),
            station_status={"bs-a": SiteStatus.OPERATIONAL, "bs-b": SiteStatus.FAILED},
        )
        flows = {f.flow_id: f for f in snapshot.state.flows}
        self.assertEqual(flows["overlap"].serving_station_id, "bs-a")  # re-attached
        self.assertIsNone(snapshot.station_utilization["bs-b"])
        all_failed = sf.evaluate(
            sf.two_cell_template(),
            station_status={"bs-a": SiteStatus.FAILED, "bs-b": SiteStatus.FAILED},
        )
        for f in all_failed.state.flows:
            self.assertEqual(
                (f.serving_station_id, f.throughput_mbps, f.latency_ms), (None, 0, None)
            )
        self.assertEqual(dict(all_failed.station_utilization), {"bs-a": None, "bs-b": None})

    def test_out_of_coverage_is_unserved(self) -> None:
        state = sf.template([sf.station("bs", 0, 0)], [sf.flow("far", 1_000.01, 0, 1.0)])
        self.assertIsNone(sf.evaluate(state).state.flows[0].serving_station_id)
        edge_case = sf.template([sf.station("bs", 0, 0)], [sf.flow("rim", 1_000.0, 0, 1.0)])
        self.assertEqual(sf.evaluate(edge_case).state.flows[0].serving_station_id, "bs")

    def test_degraded_station_has_reduced_capacity(self) -> None:
        state = sf.template([sf.station("bs", 0, 0)], [sf.flow("f", 10, 0, 80.0)])
        flow = sf.evaluate(state, station_status={"bs": SiteStatus.DEGRADED}).state.flows[0]
        self.assertEqual(flow.throughput_mbps, 50.0)
        self.assertEqual(
            effective_capacity_mbps(state.base_stations[0], SiteStatus.DEGRADED, sf.model_params()),
            50.0,
        )

    def test_edge_path_replaces_remote_delay(self) -> None:
        state = sf.two_cell_template()
        remote = sf.evaluate(state).state.flows[0]
        edged = sf.evaluate(state, assignments={"near-a": "edge-x"}).state.flows[0]
        propagation_ms = 1_000.0 * 750.0 / FIBRE_PROPAGATION_SPEED_M_PER_S
        self.assertAlmostEqual(latency(edged) - latency(remote), 2.0 + propagation_ms - 30.0)
        self.assertEqual(edged.edge_server_id, "edge-x")
        degraded = sf.evaluate(
            state,
            assignments={"near-a": "edge-x"},
            edge_status={"edge-x": SiteStatus.DEGRADED},
        ).state.flows[0]
        self.assertAlmostEqual(latency(degraded) - latency(edged), 2.0)  # 2 ms -> 4 ms

    def test_reservation_on_failed_edge_is_a_bug(self) -> None:
        with self.assertRaises(ValidationError):
            sf.evaluate(
                sf.two_cell_template(),
                assignments={"near-a": "edge-x"},
                edge_status={"edge-x": SiteStatus.FAILED},
            )

    def test_edge_reservation_kept_but_hidden_while_unserved(self) -> None:
        snapshot = sf.evaluate(
            sf.two_cell_template(),
            station_status={"bs-a": SiteStatus.FAILED, "bs-b": SiteStatus.OPERATIONAL},
            assignments={"near-a": "edge-x"},
        )
        near = next(f for f in snapshot.state.flows if f.flow_id == "near-a")
        self.assertIsNone(near.edge_server_id)
        self.assertEqual(snapshot.edge_utilization["edge-x"], 0.5)  # reservation still counts

    def test_randomized_conservation_and_finiteness(self) -> None:
        rng = random.Random(7)
        statuses = list(SiteStatus)
        for case in range(300):
            stations = [
                sf.station(
                    f"s{i}",
                    rng.uniform(0, 2_000),
                    rng.uniform(0, 2_000),
                    radius_m=rng.uniform(200, 1_500),
                    capacity_mbps=rng.uniform(1, 200),
                )
                for i in range(rng.randrange(1, 4))
            ]
            flows = [
                sf.flow(
                    f"f{i}",
                    rng.uniform(0, 2_000),
                    rng.uniform(0, 2_000),
                    rng.choice([0.0, rng.uniform(0, 120)]),
                    TrafficClass.CIVILIAN_BEST_EFFORT,
                )
                for i in range(rng.randrange(1, 9))
            ]
            state = sf.template(stations, flows)
            status = {s.station_id: rng.choice(statuses) for s in stations}
            priorities = {f.flow_id: rng.choice(list(Priority)) for f in flows}
            params = sf.model_params(degraded_capacity_factor=rng.uniform(0.1, 1.0))
            snapshot = sf.evaluate(
                state, station_status=status, priorities=priorities, params=params
            )  # NetworkState construction re-checks every core invariant
            with self.subTest(case=case):
                for s in stations:
                    carried = sum(
                        f.throughput_mbps
                        for f in snapshot.state.flows
                        if f.serving_station_id == s.station_id
                    )
                    cap = effective_capacity_mbps(s, status[s.station_id], params)
                    self.assertLessEqual(carried, cap * (1 + 1e-9) + 1e-12)
                for f in snapshot.state.flows:
                    self.assertTrue(math.isfinite(f.throughput_mbps))
                    if f.latency_ms is not None:
                        self.assertTrue(math.isfinite(f.latency_ms))
                        self.assertLessEqual(f.latency_ms, 10 + 200 + 30)
                    if f.demand_mbps > 0:
                        expected = (f.demand_mbps - f.throughput_mbps) / f.demand_mbps
                        self.assertAlmostEqual(f.loss_ratio, expected)


if __name__ == "__main__":
    unittest.main()
