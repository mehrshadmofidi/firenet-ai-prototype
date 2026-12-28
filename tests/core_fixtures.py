"""Valid example objects for core-model tests.

ALL NUMBERS HERE ARE ILLUSTRATIVE TEST FIXTURES. They exercise validation
and serialization; they are not calibrated research parameters and must
not be reused as scenario defaults.
"""

from firenet.core import (
    Area,
    BaseStation,
    EdgeServer,
    EmergencyScenario,
    IncidentZone,
    NetworkState,
    Observation,
    ObservedEdgeServer,
    ObservedFlow,
    ObservedStation,
    Position,
    Priority,
    SiteStatus,
    TrafficClass,
    TrafficFlow,
)


def station(**overrides: object) -> BaseStation:
    values: dict[str, object] = {
        "station_id": "bs-1",
        "position": Position(x_m=1_000.0, y_m=1_000.0),
        "coverage_radius_m": 2_000.0,
        "capacity_mbps": 100.0,
        "status": SiteStatus.OPERATIONAL,
    }
    values.update(overrides)
    return BaseStation(**values)  # type: ignore[arg-type]


def edge_server(**overrides: object) -> EdgeServer:
    values: dict[str, object] = {
        "server_id": "edge-1",
        "position": Position(x_m=1_500.0, y_m=1_500.0),
        "max_sessions": 2,
        "processing_delay_ms": 3.0,
        "status": SiteStatus.OPERATIONAL,
    }
    values.update(overrides)
    return EdgeServer(**values)  # type: ignore[arg-type]


def served_flow(**overrides: object) -> TrafficFlow:
    values: dict[str, object] = {
        "flow_id": "drone-video-1",
        "traffic_class": TrafficClass.RESPONDER_VIDEO,
        "priority": Priority.HIGH,
        "source_position": Position(x_m=1_200.0, y_m=900.0),
        "demand_mbps": 8.0,
        "latency_budget_ms": 100.0,
        "serving_station_id": "bs-1",
        "edge_server_id": "edge-1",
        "throughput_mbps": 6.0,
        "latency_ms": 42.0,
        "loss_ratio": 0.01,
    }
    values.update(overrides)
    return TrafficFlow(**values)  # type: ignore[arg-type]


def unserved_flow(**overrides: object) -> TrafficFlow:
    values: dict[str, object] = {
        "flow_id": "alert-1",
        "traffic_class": TrafficClass.CIVILIAN_ALERT,
        "priority": Priority.MISSION_CRITICAL,
        "source_position": Position(x_m=4_000.0, y_m=4_000.0),
        "demand_mbps": 0.1,
        "latency_budget_ms": 1_000.0,
        "serving_station_id": None,
        "edge_server_id": None,
        "throughput_mbps": 0.0,
        "latency_ms": None,
        "loss_ratio": 1.0,
    }
    values.update(overrides)
    return TrafficFlow(**values)  # type: ignore[arg-type]


def network_state(**overrides: object) -> NetworkState:
    values: dict[str, object] = {
        "time_s": 0.0,
        "base_stations": (station(), station(station_id="bs-2", status=SiteStatus.FAILED)),
        "edge_servers": (edge_server(),),
        "flows": (served_flow(), unserved_flow()),
    }
    values.update(overrides)
    return NetworkState(**values)  # type: ignore[arg-type]


def scenario(**overrides: object) -> EmergencyScenario:
    values: dict[str, object] = {
        "scenario_id": "test-wildfire",
        "description": "Unit-test fixture, not a calibrated scenario.",
        "duration_s": 3_600.0,
        "area": Area(width_m=5_000.0, height_m=5_000.0),
        "incident": IncidentZone(
            center=Position(x_m=2_500.0, y_m=2_500.0), radius_m=800.0, start_s=60.0
        ),
        "population_at_risk": 1_240,
        "initial_state": network_state(),
        "assumptions": ("All values are illustrative test fixtures.",),
    }
    values.update(overrides)
    return EmergencyScenario(**values)  # type: ignore[arg-type]


def observed_flow(**overrides: object) -> ObservedFlow:
    values: dict[str, object] = {
        "flow_id": "drone-video-1",
        "traffic_class": TrafficClass.RESPONDER_VIDEO,
        "priority": Priority.HIGH,
        "latency_budget_ms": 100.0,
        "serving_station_id": "bs-1",
        "edge_server_id": "edge-1",
        "latency_ms": 45.0,
        "throughput_mbps": None,
        "loss_ratio": None,
        "approximate_position": Position(x_m=1_150.0, y_m=950.0),
    }
    values.update(overrides)
    return ObservedFlow(**values)  # type: ignore[arg-type]


def observation(**overrides: object) -> Observation:
    values: dict[str, object] = {
        "time_s": 120.0,
        "measured_at_s": 115.0,
        "incident": IncidentZone(
            center=Position(x_m=2_500.0, y_m=2_500.0), radius_m=800.0, start_s=60.0
        ),
        "estimated_population_at_risk": 1_100,
        "stations": (
            ObservedStation(
                station_id="bs-1",
                position=Position(x_m=1_000.0, y_m=1_000.0),
                status=SiteStatus.OPERATIONAL,
                load_ratio=0.06,
            ),
        ),
        "edge_servers": (
            ObservedEdgeServer(
                server_id="edge-1",
                position=Position(x_m=1_500.0, y_m=1_500.0),
                status=SiteStatus.OPERATIONAL,
                utilization_ratio=None,
            ),
        ),
        "flows": (observed_flow(),),
    }
    values.update(overrides)
    return Observation(**values)  # type: ignore[arg-type]
