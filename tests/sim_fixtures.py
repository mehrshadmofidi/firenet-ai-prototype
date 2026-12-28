"""Small hand-built topologies and parameters for simulation tests.

ALL NUMBERS ARE ILLUSTRATIVE TEST FIXTURES chosen to make hand calculation
easy. They are not research parameters.
"""

import importlib.util
import unittest
from collections.abc import Mapping, Sequence

from firenet.core import (
    Area,
    BaseStation,
    EdgeServer,
    EmergencyScenario,
    IncidentZone,
    NetworkState,
    Position,
    Priority,
    SiteStatus,
    TrafficClass,
    TrafficFlow,
)
from firenet.network import (
    EnvironmentConfig,
    NetworkModelParameters,
    NetworkSnapshot,
    ObservationModelParameters,
    evaluate_network,
)
from firenet.simulation import ExogenousSchedule, flow_spec

requires_simpy = unittest.skipUnless(
    importlib.util.find_spec("simpy") is not None, "SimPy is not installed"
)


def model_params(**overrides: float) -> NetworkModelParameters:
    values: dict[str, float] = {
        "mean_packet_size_bits": 12_000.0,
        "radio_access_delay_ms": 10.0,
        "buffer_delay_limit_ms": 200.0,
        "remote_server_delay_ms": 30.0,
        "degraded_capacity_factor": 0.5,
    }
    values.update(overrides)
    return NetworkModelParameters(**values)


def obs_params(**overrides: float) -> ObservationModelParameters:
    """No delay, no noise except the (mandatory) position noise, nothing missing."""
    values: dict[str, float] = {
        "measurement_delay_s": 0.0,
        "incident_detection_delay_s": 0.0,
        "latency_noise_sigma": 0.0,
        "throughput_noise_sigma": 0.0,
        "ratio_noise_sd": 0.0,
        "position_noise_m": 1.0,
        "population_noise_sigma": 0.0,
        "missing_probability": 0.0,
    }
    values.update(overrides)
    return ObservationModelParameters(**values)


def env_config(interval_s: float = 10.0, **observation: float) -> EnvironmentConfig:
    return EnvironmentConfig(
        decision_interval_s=interval_s,
        network=model_params(),
        observation=obs_params(**observation),
    )


def station(
    station_id: str,
    x_m: float,
    y_m: float,
    *,
    radius_m: float = 1_000.0,
    capacity_mbps: float = 100.0,
    status: SiteStatus = SiteStatus.OPERATIONAL,
) -> BaseStation:
    return BaseStation(
        station_id=station_id,
        position=Position(x_m=x_m, y_m=y_m),
        coverage_radius_m=radius_m,
        capacity_mbps=capacity_mbps,
        status=status,
    )


def edge(
    server_id: str,
    x_m: float,
    y_m: float,
    *,
    max_sessions: int = 2,
    delay_ms: float = 2.0,
    status: SiteStatus = SiteStatus.OPERATIONAL,
) -> EdgeServer:
    return EdgeServer(
        server_id=server_id,
        position=Position(x_m=x_m, y_m=y_m),
        max_sessions=max_sessions,
        processing_delay_ms=delay_ms,
        status=status,
    )


def flow(
    flow_id: str,
    x_m: float,
    y_m: float,
    demand_mbps: float,
    traffic_class: TrafficClass = TrafficClass.RESPONDER_VIDEO,
    priority: Priority = Priority.STANDARD,
) -> TrafficFlow:
    return flow_spec(
        flow_id,
        traffic_class,
        x_m=x_m,
        y_m=y_m,
        demand_mbps=demand_mbps,
        latency_budget_ms=100.0,
        priority=priority,
    )


def template(
    stations: Sequence[BaseStation],
    flows: Sequence[TrafficFlow],
    edges: Sequence[EdgeServer] = (),
) -> NetworkState:
    return NetworkState(
        time_s=0.0, base_stations=tuple(stations), edge_servers=tuple(edges), flows=tuple(flows)
    )


def two_cell_template() -> NetworkState:
    """``bs-a`` at (0, 0) and ``bs-b`` at (1500, 0), both radius 1000 m, 100 Mbps.

    ``near-a`` (100, 0) is covered only by bs-a; ``overlap`` (800, 0) by
    both (nearer bs-b); ``edge-x`` at (750, 0).
    """
    return template(
        [station("bs-a", 0, 0), station("bs-b", 1_500, 0)],
        [flow("near-a", 100, 0, 10.0), flow("overlap", 800, 0, 10.0)],
        [edge("edge-x", 750, 0)],
    )


def evaluate(
    state: NetworkState,
    *,
    time_s: float = 0.0,
    station_status: Mapping[str, SiteStatus] | None = None,
    edge_status: Mapping[str, SiteStatus] | None = None,
    priorities: Mapping[str, Priority] | None = None,
    assignments: Mapping[str, str] | None = None,
    params: NetworkModelParameters | None = None,
) -> NetworkSnapshot:
    return evaluate_network(
        state,
        time_s=time_s,
        station_status=station_status or {s.station_id: s.status for s in state.base_stations},
        edge_status=edge_status or {e.server_id: e.status for e in state.edge_servers},
        priorities=priorities or {f.flow_id: f.priority for f in state.flows},
        edge_assignments=assignments or {},
        params=params or model_params(),
    )


def scenario_for(
    state: NetworkState,
    *,
    duration_s: float = 100.0,
    incident_start_s: float = 20.0,
    population: int = 1_000,
) -> EmergencyScenario:
    return EmergencyScenario(
        scenario_id="test-sim",
        description="Simulation test fixture.",
        duration_s=duration_s,
        area=Area(width_m=5_000.0, height_m=5_000.0),
        incident=IncidentZone(
            center=Position(x_m=100.0, y_m=100.0), radius_m=500.0, start_s=incident_start_s
        ),
        population_at_risk=population,
        initial_state=state,
        assumptions=("Illustrative test fixture.",),
    )


NO_CHANGES = ExogenousSchedule(site_changes=())
