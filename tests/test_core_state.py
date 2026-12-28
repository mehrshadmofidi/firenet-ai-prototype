"""Ground-truth model: field validation, invariants and boundaries."""

import dataclasses
import math
import unittest

from firenet.core import (
    Area,
    IncidentZone,
    NetworkState,
    Position,
    SiteStatus,
    ValidationError,
)
from tests import core_fixtures as fx


class GeometryTest(unittest.TestCase):
    def test_position_accepts_ints_and_negative_coordinates(self) -> None:
        self.assertEqual(Position(x_m=-3, y_m=4).distance_to(Position(x_m=0, y_m=0)), 5.0)

    def test_position_rejects_non_finite_and_non_numeric(self) -> None:
        for bad in (math.nan, math.inf, -math.inf, True, "1.0", None):
            with self.subTest(value=bad), self.assertRaises(ValidationError):
                Position(x_m=bad, y_m=0.0)  # type: ignore[arg-type]

    def test_area_requires_positive_size_and_includes_boundary(self) -> None:
        with self.assertRaises(ValidationError):
            Area(width_m=0.0, height_m=1.0)
        area = Area(width_m=10.0, height_m=5.0)
        self.assertTrue(area.contains(Position(x_m=10.0, y_m=5.0)))
        self.assertTrue(area.contains(Position(x_m=0.0, y_m=0.0)))
        self.assertFalse(area.contains(Position(x_m=10.000001, y_m=5.0)))

    def test_incident_zone_bounds(self) -> None:
        center = Position(x_m=0.0, y_m=0.0)
        with self.assertRaises(ValidationError):
            IncidentZone(center=center, radius_m=0.0, start_s=0.0)
        with self.assertRaises(ValidationError):
            IncidentZone(center=center, radius_m=1.0, start_s=-0.1)
        zone = IncidentZone(center=center, radius_m=5.0, start_s=0.0)
        self.assertTrue(zone.contains(Position(x_m=3.0, y_m=4.0)))  # exactly on the edge
        self.assertFalse(zone.contains(Position(x_m=3.0, y_m=4.01)))


class SiteTest(unittest.TestCase):
    def test_identifier_rules(self) -> None:
        for good in ("a", "BS-01", "edge_1.north", "x" * 64):
            with self.subTest(identifier=good):
                fx.station(station_id=good)
        for bad in ("", " bs", "-bs", "_bs", "bs 1", "bs/1", "x" * 65, "bś", 7, None):
            with self.subTest(identifier=bad), self.assertRaises(ValidationError):
                fx.station(station_id=bad)

    def test_station_requires_positive_capacity_and_radius(self) -> None:
        for field in ("capacity_mbps", "coverage_radius_m"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                fx.station(**{field: 0.0})

    def test_status_must_be_the_enum_not_its_string(self) -> None:
        with self.assertRaises(ValidationError):
            fx.station(status="operational")

    def test_edge_server_bounds(self) -> None:
        fx.edge_server(processing_delay_ms=0.0, max_sessions=1)  # boundaries accepted
        for overrides in ({"max_sessions": 0}, {"max_sessions": True}, {"max_sessions": 1.0}):
            with self.subTest(**overrides), self.assertRaises(ValidationError):
                fx.edge_server(**overrides)
        with self.assertRaises(ValidationError):
            fx.edge_server(processing_delay_ms=-0.001)


class TrafficFlowTest(unittest.TestCase):
    def test_valid_served_and_unserved(self) -> None:
        self.assertTrue(fx.served_flow().meets_latency_budget)
        self.assertFalse(fx.unserved_flow().meets_latency_budget)

    def test_latency_budget_boundary(self) -> None:
        self.assertTrue(fx.served_flow(latency_ms=100.0).meets_latency_budget)
        self.assertFalse(fx.served_flow(latency_ms=100.001).meets_latency_budget)

    def test_throughput_may_equal_but_not_exceed_demand(self) -> None:
        fx.served_flow(throughput_mbps=8.0)
        fx.served_flow(demand_mbps=0.0, throughput_mbps=0.0)
        with self.assertRaises(ValidationError):
            fx.served_flow(throughput_mbps=8.001)

    def test_loss_ratio_bounds(self) -> None:
        fx.served_flow(loss_ratio=0.0)
        fx.served_flow(loss_ratio=1.0)
        for bad in (-0.01, 1.01):
            with self.subTest(loss_ratio=bad), self.assertRaises(ValidationError):
                fx.served_flow(loss_ratio=bad)

    def test_rejects_non_positive_latency_budget(self) -> None:
        with self.assertRaises(ValidationError):
            fx.served_flow(latency_budget_ms=0.0)

    def test_served_flow_needs_latency(self) -> None:
        with self.assertRaisesRegex(ValidationError, "latency_ms"):
            fx.served_flow(latency_ms=None)

    def test_unserved_flow_consistency(self) -> None:
        for overrides in (
            {"throughput_mbps": 0.05},
            {"latency_ms": 10.0},
            {"loss_ratio": 0.5},
            {"edge_server_id": "edge-1"},
        ):
            with self.subTest(**overrides), self.assertRaises(ValidationError):
                fx.unserved_flow(**overrides)


class NetworkStateTest(unittest.TestCase):
    def test_valid_state_and_load_ratio(self) -> None:
        state = fx.network_state()
        self.assertAlmostEqual(state.station_load_ratio("bs-1"), 0.06)
        self.assertEqual(state.station_load_ratio("bs-2"), 0.0)
        with self.assertRaises(KeyError):
            state.station_load_ratio("missing")

    def test_is_immutable(self) -> None:
        state = fx.network_state()
        with self.assertRaises(dataclasses.FrozenInstanceError):
            state.time_s = 1.0  # type: ignore[misc]

    def test_collections_must_be_tuples(self) -> None:
        with self.assertRaisesRegex(ValidationError, "expected a tuple"):
            fx.network_state(flows=[fx.served_flow()])

    def test_rejects_negative_time(self) -> None:
        with self.assertRaises(ValidationError):
            fx.network_state(time_s=-1.0)

    def test_rejects_duplicate_identifiers(self) -> None:
        with self.assertRaisesRegex(ValidationError, "duplicate"):
            fx.network_state(flows=(fx.served_flow(), fx.served_flow()))

    def test_rejects_unknown_references(self) -> None:
        with self.assertRaisesRegex(ValidationError, "unknown station"):
            fx.network_state(flows=(fx.served_flow(serving_station_id="bs-9"),))
        with self.assertRaisesRegex(ValidationError, "unknown edge server"):
            fx.network_state(flows=(fx.served_flow(edge_server_id="edge-9"),))

    def test_failed_sites_cannot_serve(self) -> None:
        with self.assertRaisesRegex(ValidationError, "failed station"):
            fx.network_state(flows=(fx.served_flow(serving_station_id="bs-2"),))
        failed_edge = fx.edge_server(status=SiteStatus.FAILED)
        with self.assertRaisesRegex(ValidationError, "failed edge server"):
            fx.network_state(edge_servers=(failed_edge,), flows=(fx.served_flow(),))

    def test_degraded_station_may_serve(self) -> None:
        fx.network_state(base_stations=(fx.station(status=SiteStatus.DEGRADED),))

    def test_station_capacity_is_conserved(self) -> None:
        def flows(throughput: float) -> tuple[object, ...]:
            return tuple(
                fx.served_flow(
                    flow_id=f"f{i}",
                    demand_mbps=throughput,
                    throughput_mbps=throughput,
                    edge_server_id=None,
                )
                for i in range(4)
            )

        state = fx.network_state(flows=flows(25.0))  # exactly 100 of 100 Mbps
        self.assertEqual(state.station_load_ratio("bs-1"), 1.0)
        with self.assertRaisesRegex(ValidationError, "exceeds capacity"):
            fx.network_state(flows=flows(25.01))

    def test_edge_session_limit(self) -> None:
        two = tuple(fx.served_flow(flow_id=f"f{i}", throughput_mbps=1.0) for i in range(2))
        fx.network_state(flows=two)
        three = tuple(fx.served_flow(flow_id=f"f{i}", throughput_mbps=1.0) for i in range(3))
        with self.assertRaisesRegex(ValidationError, "max_sessions"):
            fx.network_state(flows=three)

    def test_empty_network_is_valid(self) -> None:
        NetworkState(time_s=0.0, base_stations=(), edge_servers=(), flows=())


if __name__ == "__main__":
    unittest.main()
