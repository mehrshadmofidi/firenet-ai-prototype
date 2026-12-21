"""Synthetic scenarios for tests and demonstrations.

EVERY NUMBER IN THIS MODULE IS ILLUSTRATIVE. These scenarios exist to
exercise the software, not to represent a real network, region or fire.
Each value's role is stated in the scenario's ``assumptions``.
"""

from dataclasses import dataclass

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
from firenet.simulation.exogenous import ExogenousSchedule, SiteKind, SiteStatusChange


@dataclass(frozen=True, slots=True)
class ScenarioBundle:
    """A scenario together with its exogenous schedule."""

    scenario: EmergencyScenario
    schedule: ExogenousSchedule


def flow_spec(
    flow_id: str,
    traffic_class: TrafficClass,
    *,
    x_m: float,
    y_m: float,
    demand_mbps: float,
    latency_budget_ms: float,
    priority: Priority = Priority.STANDARD,
) -> TrafficFlow:
    """A flow *specification*: performance fields are placeholders.

    The environment recomputes service, throughput, latency and loss at
    t = 0, so the scenario only fixes class, base priority, position,
    demand and latency budget. The placeholders encode "not yet served".
    """
    return TrafficFlow(
        flow_id=flow_id,
        traffic_class=traffic_class,
        priority=priority,
        source_position=Position(x_m=x_m, y_m=y_m),
        demand_mbps=demand_mbps,
        latency_budget_ms=latency_budget_ms,
        serving_station_id=None,
        edge_server_id=None,
        throughput_mbps=0.0,
        latency_ms=None,
        loss_ratio=1.0,
    )


SYNTHETIC_WILDFIRE_ASSUMPTIONS: tuple[str, ...] = (
    "Synthetic, illustrative scenario for software tests and demonstrations; "
    "no value is calibrated against a real network, region or wildfire.",
    "Station capacities (150 Mbps) and coverage radii (2.5 km) are round "
    "illustrative numbers, not derived from a link budget or spectrum allocation.",
    "Flow demands are illustrative orders of magnitude. Civilian flows are "
    "aggregates of many devices; responder video uses 8 Mbps per stream.",
    "Latency budgets are illustrative and are not taken from 3GPP specifications.",
    "All flows start at the same base priority (STANDARD), so that any "
    "differentiation comes from policy actions.",
    "The fire's effect on infrastructure is scripted in the exogenous schedule "
    "(bs-north degraded at 360 s and failed at 600 s); there is no fire-spread model.",
    "The edge server's 3-session limit and 4 ms processing delay are illustrative.",
    "Population at risk (1240) mirrors the V1 prototype's illustrative figure.",
)


def synthetic_wildfire() -> ScenarioBundle:
    """Two cells and one edge site; the northern cell is lost to the fire.

    Topology (metres, local frame): ``bs-north`` at (3000, 4500) lies inside
    the incident zone; ``bs-south`` at (3000, 1500); ``edge-central`` at
    (3000, 3000). Some northern flows are within reach of ``bs-south`` and
    re-attach after the failure; others lose coverage.
    """
    stations = (
        BaseStation(
            station_id="bs-north",
            position=Position(x_m=3_000.0, y_m=4_500.0),
            coverage_radius_m=2_500.0,
            capacity_mbps=150.0,
            status=SiteStatus.OPERATIONAL,
        ),
        BaseStation(
            station_id="bs-south",
            position=Position(x_m=3_000.0, y_m=1_500.0),
            coverage_radius_m=2_500.0,
            capacity_mbps=150.0,
            status=SiteStatus.OPERATIONAL,
        ),
    )
    edge_servers = (
        EdgeServer(
            server_id="edge-central",
            position=Position(x_m=3_000.0, y_m=3_000.0),
            max_sessions=3,
            processing_delay_ms=4.0,
            status=SiteStatus.OPERATIONAL,
        ),
    )
    video, voice = TrafficClass.RESPONDER_VIDEO, TrafficClass.RESPONDER_VOICE
    flows = (
        flow_spec(
            "drone-video-1", video, x_m=2_800, y_m=3_900, demand_mbps=8, latency_budget_ms=150
        ),
        flow_spec(
            "drone-video-2", video, x_m=2_400, y_m=4_700, demand_mbps=8, latency_budget_ms=150
        ),
        flow_spec(
            "ff-voice-1", voice, x_m=2_700, y_m=3_800, demand_mbps=0.2, latency_budget_ms=100
        ),
        flow_spec(
            "ff-voice-2", voice, x_m=3_300, y_m=3_900, demand_mbps=0.2, latency_budget_ms=100
        ),
        flow_spec(
            "command-data-1",
            TrafficClass.RESPONDER_DATA,
            x_m=3_000,
            y_m=2_500,
            demand_mbps=2,
            latency_budget_ms=300,
        ),
        flow_spec(
            "sensors-1",
            TrafficClass.SENSOR_TELEMETRY,
            x_m=2_600,
            y_m=4_400,
            demand_mbps=1,
            latency_budget_ms=1_000,
        ),
        flow_spec(
            "alerts-1",
            TrafficClass.CIVILIAN_ALERT,
            x_m=2_500,
            y_m=3_700,
            demand_mbps=0.5,
            latency_budget_ms=1_000,
        ),
        flow_spec(
            "civilian-north",
            TrafficClass.CIVILIAN_BEST_EFFORT,
            x_m=3_200,
            y_m=4_000,
            demand_mbps=90,
            latency_budget_ms=300,
        ),
        flow_spec(
            "civilian-mid",
            TrafficClass.CIVILIAN_BEST_EFFORT,
            x_m=3_000,
            y_m=3_200,
            demand_mbps=60,
            latency_budget_ms=300,
        ),
        flow_spec(
            "civilian-south",
            TrafficClass.CIVILIAN_BEST_EFFORT,
            x_m=2_900,
            y_m=1_800,
            demand_mbps=120,
            latency_budget_ms=300,
        ),
    )
    scenario = EmergencyScenario(
        scenario_id="synthetic-wildfire-v1",
        description=(
            "Synthetic wildfire near a two-cell network: the fire degrades and then "
            "destroys the northern cell while responders and civilians compete for capacity."
        ),
        duration_s=1_200.0,
        area=Area(width_m=6_000.0, height_m=6_000.0),
        incident=IncidentZone(
            center=Position(x_m=2_500.0, y_m=4_600.0), radius_m=1_000.0, start_s=300.0
        ),
        population_at_risk=1_240,
        initial_state=NetworkState(
            time_s=0.0, base_stations=stations, edge_servers=edge_servers, flows=flows
        ),
        assumptions=SYNTHETIC_WILDFIRE_ASSUMPTIONS,
    )
    schedule = ExogenousSchedule(
        site_changes=(
            SiteStatusChange(
                time_s=360.0,
                site_kind=SiteKind.BASE_STATION,
                site_id="bs-north",
                status=SiteStatus.DEGRADED,
            ),
            SiteStatusChange(
                time_s=600.0,
                site_kind=SiteKind.BASE_STATION,
                site_id="bs-north",
                status=SiteStatus.FAILED,
            ),
        )
    )
    schedule.check_against(scenario)
    return ScenarioBundle(scenario=scenario, schedule=schedule)
