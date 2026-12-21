"""Network ground truth: the complete, exact state of the simulated network.

Only the simulator and the network environment may read these types.
Policies receive :class:`firenet.core.observation.Observation`, which is
deliberately a separate type hierarchy (see ``docs/core_domain.md``,
"Ground truth vs observation").

Units are encoded in field names: ``_s`` seconds, ``_ms`` milliseconds,
``_m`` metres, ``_mbps`` megabits per second (10^6 bit/s), ``_ratio`` a
dimensionless value in [0, 1].
"""

import math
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
from firenet.core.geometry import Position

# Relative tolerance for conservation checks on sums of floats.
CAPACITY_RELATIVE_TOLERANCE = 1e-9


@dataclass(frozen=True, slots=True, kw_only=True)
class BaseStation:
    """A radio site.

    ``coverage_radius_m`` and ``capacity_mbps`` are model parameters of the
    scenario. Their values must be justified in the scenario's assumptions;
    the core model assigns no defaults.
    """

    station_id: str
    position: Position
    coverage_radius_m: float
    capacity_mbps: float
    status: SiteStatus

    def __post_init__(self) -> None:
        owner = "BaseStation"
        check_identifier(owner, "station_id", self.station_id)
        check_instance(owner, "position", self.position, Position)
        check_real(
            owner, "coverage_radius_m", self.coverage_radius_m, minimum=0.0, exclusive_minimum=True
        )
        check_real(owner, "capacity_mbps", self.capacity_mbps, minimum=0.0, exclusive_minimum=True)
        check_instance(owner, "status", self.status, SiteStatus)


@dataclass(frozen=True, slots=True, kw_only=True)
class EdgeServer:
    """A compute site that flows can be offloaded to."""

    server_id: str
    position: Position
    max_sessions: int
    processing_delay_ms: float
    status: SiteStatus

    def __post_init__(self) -> None:
        owner = "EdgeServer"
        check_identifier(owner, "server_id", self.server_id)
        check_instance(owner, "position", self.position, Position)
        check_int(owner, "max_sessions", self.max_sessions, minimum=1)
        check_real(owner, "processing_delay_ms", self.processing_delay_ms, minimum=0.0)
        check_instance(owner, "status", self.status, SiteStatus)


@dataclass(frozen=True, slots=True, kw_only=True)
class TrafficFlow:
    """One end-to-end traffic flow and its true current performance.

    Invariants:

    - ``throughput_mbps <= demand_mbps``: delivery cannot exceed demand.
    - An unserved flow (``serving_station_id is None``) has zero throughput,
      no latency, full loss and no edge server.
    - A served flow has a measured ``latency_ms``.
    """

    flow_id: str
    traffic_class: TrafficClass
    priority: Priority
    source_position: Position
    demand_mbps: float
    latency_budget_ms: float
    serving_station_id: str | None
    edge_server_id: str | None
    throughput_mbps: float
    latency_ms: float | None
    loss_ratio: float

    def __post_init__(self) -> None:
        owner = "TrafficFlow"
        check_identifier(owner, "flow_id", self.flow_id)
        check_instance(owner, "traffic_class", self.traffic_class, TrafficClass)
        check_instance(owner, "priority", self.priority, Priority)
        check_instance(owner, "source_position", self.source_position, Position)
        check_real(owner, "demand_mbps", self.demand_mbps, minimum=0.0)
        check_real(
            owner, "latency_budget_ms", self.latency_budget_ms, minimum=0.0, exclusive_minimum=True
        )
        check_optional_identifier(owner, "serving_station_id", self.serving_station_id)
        check_optional_identifier(owner, "edge_server_id", self.edge_server_id)
        check_real(owner, "throughput_mbps", self.throughput_mbps, minimum=0.0)
        check_optional_real(owner, "latency_ms", self.latency_ms, minimum=0.0)
        check_real(owner, "loss_ratio", self.loss_ratio, minimum=0.0, maximum=1.0)

        if self.throughput_mbps > self.demand_mbps:
            raise fail(owner, "throughput_mbps", "exceeds demand_mbps")
        if self.serving_station_id is None:
            if self.edge_server_id is not None:
                raise fail(owner, "edge_server_id", "set on a flow with no serving station")
            if self.throughput_mbps != 0 or self.latency_ms is not None or self.loss_ratio != 1:
                raise fail(
                    owner,
                    "serving_station_id",
                    "unserved flow must have throughput 0, latency None and loss_ratio 1",
                )
        elif self.latency_ms is None:
            raise fail(owner, "latency_ms", "required for a served flow")

    @property
    def meets_latency_budget(self) -> bool:
        """True if the flow is served and its latency is within budget."""
        return self.latency_ms is not None and self.latency_ms <= self.latency_budget_ms


@dataclass(frozen=True, slots=True, kw_only=True)
class NetworkState:
    """Ground truth of the whole network at simulation time ``time_s``.

    Cross-object invariants:

    - Identifiers are unique within each collection.
    - Every flow references an existing, non-failed station and edge server.
    - The summed throughput at a station does not exceed its capacity.
    - The number of flows on an edge server does not exceed ``max_sessions``.
    """

    time_s: float
    base_stations: tuple[BaseStation, ...]
    edge_servers: tuple[EdgeServer, ...]
    flows: tuple[TrafficFlow, ...]

    def __post_init__(self) -> None:
        owner = "NetworkState"
        check_real(owner, "time_s", self.time_s, minimum=0.0)
        check_tuple_of(owner, "base_stations", self.base_stations, BaseStation)
        check_tuple_of(owner, "edge_servers", self.edge_servers, EdgeServer)
        check_tuple_of(owner, "flows", self.flows, TrafficFlow)
        check_unique(owner, "base_stations", (s.station_id for s in self.base_stations))
        check_unique(owner, "edge_servers", (e.server_id for e in self.edge_servers))
        check_unique(owner, "flows", (f.flow_id for f in self.flows))

        stations = {s.station_id: s for s in self.base_stations}
        servers = {e.server_id: e for e in self.edge_servers}
        throughput: dict[str, float] = dict.fromkeys(stations, 0.0)
        sessions: dict[str, int] = dict.fromkeys(servers, 0)
        for flow in self.flows:
            where = f"flows[{flow.flow_id}]"
            if flow.serving_station_id is not None:
                station = stations.get(flow.serving_station_id)
                if station is None:
                    raise fail(owner, where, f"unknown station {flow.serving_station_id!r}")
                if station.status is SiteStatus.FAILED:
                    raise fail(owner, where, f"served by failed station {station.station_id!r}")
                throughput[station.station_id] += flow.throughput_mbps
            if flow.edge_server_id is not None:
                server = servers.get(flow.edge_server_id)
                if server is None:
                    raise fail(owner, where, f"unknown edge server {flow.edge_server_id!r}")
                if server.status is SiteStatus.FAILED:
                    raise fail(owner, where, f"uses failed edge server {server.server_id!r}")
                sessions[server.server_id] += 1

        for station_id, total in throughput.items():
            capacity = stations[station_id].capacity_mbps
            if not math.isfinite(total) or total > capacity * (1 + CAPACITY_RELATIVE_TOLERANCE):
                raise fail(
                    owner,
                    f"base_stations[{station_id}]",
                    f"carried throughput {total} Mbps exceeds capacity {capacity} Mbps",
                )
        for server_id, count in sessions.items():
            if count > servers[server_id].max_sessions:
                raise fail(
                    owner,
                    f"edge_servers[{server_id}]",
                    f"{count} sessions exceed max_sessions {servers[server_id].max_sessions}",
                )

    def station_load_ratio(self, station_id: str) -> float:
        """Carried throughput divided by capacity, in [0, 1]."""
        station = next((s for s in self.base_stations if s.station_id == station_id), None)
        if station is None:
            raise KeyError(station_id)
        carried = sum(f.throughput_mbps for f in self.flows if f.serving_station_id == station_id)
        return min(carried / station.capacity_mbps, 1.0)
