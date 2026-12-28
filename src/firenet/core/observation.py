"""What a policy is allowed to see.

These types are a separate hierarchy from the ground truth in
:mod:`firenet.core.state`, and this module must never import it (a test
enforces both). The network environment builds an ``Observation`` from the
ground truth through an observation model (Phase 1C), which can delay,
add noise to, or drop values.

Withheld from policies by construction:

- true demand (``TrafficFlow.demand_mbps``)
- station capacity and coverage radius
- edge-server processing delay and session limit
- exact device positions (only ``approximate_position``)
- the true population at risk (only ``estimated_population_at_risk``)

``None`` means "not available to the policy", never zero.
"""

from dataclasses import dataclass

from firenet.core._checks import (
    check_identifier,
    check_instance,
    check_int,
    check_optional_identifier,
    check_optional_real,
    check_real,
    check_tuple_of,
    check_unique,
    fail,
)
from firenet.core.enums import Priority, SiteStatus, TrafficClass
from firenet.core.geometry import IncidentZone, Position


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservedStation:
    station_id: str
    position: Position
    status: SiteStatus
    load_ratio: float | None

    def __post_init__(self) -> None:
        owner = "ObservedStation"
        check_identifier(owner, "station_id", self.station_id)
        check_instance(owner, "position", self.position, Position)
        check_instance(owner, "status", self.status, SiteStatus)
        check_optional_real(owner, "load_ratio", self.load_ratio, minimum=0.0, maximum=1.0)


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservedEdgeServer:
    server_id: str
    position: Position
    status: SiteStatus
    utilization_ratio: float | None

    def __post_init__(self) -> None:
        owner = "ObservedEdgeServer"
        check_identifier(owner, "server_id", self.server_id)
        check_instance(owner, "position", self.position, Position)
        check_instance(owner, "status", self.status, SiteStatus)
        check_optional_real(
            owner, "utilization_ratio", self.utilization_ratio, minimum=0.0, maximum=1.0
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservedFlow:
    flow_id: str
    traffic_class: TrafficClass
    priority: Priority
    latency_budget_ms: float
    serving_station_id: str | None
    edge_server_id: str | None
    latency_ms: float | None
    throughput_mbps: float | None
    loss_ratio: float | None
    approximate_position: Position | None

    def __post_init__(self) -> None:
        owner = "ObservedFlow"
        check_identifier(owner, "flow_id", self.flow_id)
        check_instance(owner, "traffic_class", self.traffic_class, TrafficClass)
        check_instance(owner, "priority", self.priority, Priority)
        check_real(
            owner, "latency_budget_ms", self.latency_budget_ms, minimum=0.0, exclusive_minimum=True
        )
        check_optional_identifier(owner, "serving_station_id", self.serving_station_id)
        check_optional_identifier(owner, "edge_server_id", self.edge_server_id)
        check_optional_real(owner, "latency_ms", self.latency_ms, minimum=0.0)
        check_optional_real(owner, "throughput_mbps", self.throughput_mbps, minimum=0.0)
        check_optional_real(owner, "loss_ratio", self.loss_ratio, minimum=0.0, maximum=1.0)
        if self.approximate_position is not None:
            check_instance(owner, "approximate_position", self.approximate_position, Position)


@dataclass(frozen=True, slots=True, kw_only=True)
class Observation:
    """A policy's view of the network at decision time ``time_s``.

    ``measured_at_s`` is when the underlying measurements were taken, so
    ``age_s`` models stale information. ``incident`` is ``None`` until the
    incident has been detected.
    """

    time_s: float
    measured_at_s: float
    incident: IncidentZone | None
    estimated_population_at_risk: int | None
    stations: tuple[ObservedStation, ...]
    edge_servers: tuple[ObservedEdgeServer, ...]
    flows: tuple[ObservedFlow, ...]

    def __post_init__(self) -> None:
        owner = "Observation"
        check_real(owner, "time_s", self.time_s, minimum=0.0)
        check_real(owner, "measured_at_s", self.measured_at_s, minimum=0.0)
        if self.measured_at_s > self.time_s:
            raise fail(owner, "measured_at_s", "is later than time_s")
        if self.incident is not None:
            check_instance(owner, "incident", self.incident, IncidentZone)
            if self.incident.start_s > self.measured_at_s:
                raise fail(owner, "incident.start_s", "is later than measured_at_s")
        if self.estimated_population_at_risk is not None:
            check_int(
                owner, "estimated_population_at_risk", self.estimated_population_at_risk, minimum=0
            )
        check_tuple_of(owner, "stations", self.stations, ObservedStation)
        check_tuple_of(owner, "edge_servers", self.edge_servers, ObservedEdgeServer)
        check_tuple_of(owner, "flows", self.flows, ObservedFlow)
        check_unique(owner, "stations", (s.station_id for s in self.stations))
        check_unique(owner, "edge_servers", (e.server_id for e in self.edge_servers))
        check_unique(owner, "flows", (f.flow_id for f in self.flows))

        station_ids = self.station_ids
        server_ids = self.edge_server_ids
        for flow in self.flows:
            if flow.serving_station_id is not None and flow.serving_station_id not in station_ids:
                raise fail(owner, f"flows[{flow.flow_id}]", "references an unobserved station")
            if flow.edge_server_id is not None and flow.edge_server_id not in server_ids:
                raise fail(owner, f"flows[{flow.flow_id}]", "references an unobserved edge server")

    @property
    def age_s(self) -> float:
        """How old the measurements are at decision time, in seconds."""
        return self.time_s - self.measured_at_s

    @property
    def station_ids(self) -> frozenset[str]:
        return frozenset(s.station_id for s in self.stations)

    @property
    def edge_server_ids(self) -> frozenset[str]:
        return frozenset(e.server_id for e in self.edge_servers)

    @property
    def flow_ids(self) -> frozenset[str]:
        return frozenset(f.flow_id for f in self.flows)
