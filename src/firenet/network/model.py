"""Analytic, quasi-static network model (Phase 1C).

Given the scenario's static topology, the current site statuses, each
flow's effective priority and edge assignment, :func:`evaluate_network`
computes the ground-truth :class:`~firenet.core.NetworkState`. It is a
pure function: equal inputs give equal outputs, and it draws no random
numbers. Every formula is documented in ``docs/simulation_model.md``.

Summary:

1. **Attachment.** A flow attaches to the nearest non-failed station whose
   coverage disc contains its source (ties: lowest station id).
2. **Capacity.** Effective capacity is ``C`` (operational),
   ``C * degraded_capacity_factor`` (degraded) or 0 (failed).
3. **Allocation.** Strict priority between levels, max-min fair
   (water-filling) within a level. Throughput never exceeds demand, and a
   station's total never exceeds its effective capacity.
4. **Latency** (one-way, ms) = radio access delay + station sojourn time
   + application path delay. Sojourn time uses the M/M/1 preemptive-resume
   priority formula ``T_k = (1/mu) / ((1 - sigma_hi) * (1 - sigma_k))``,
   capped at the buffer delay limit when the class saturates.
5. **Loss (fluid overflow approximation).** ``loss = (demand - throughput)
   / demand``: traffic beyond the allocated rate is counted as lost.
   Stochastic buffer overflow below saturation is ignored.
6. A flow with positive demand that receives zero throughput is recorded
   as **unserved** (blocked), as is a flow outside every coverage disc
   (disconnected). :class:`FlowService` records which case applies.
"""

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from firenet.core import (
    BaseStation,
    EdgeServer,
    NetworkState,
    Priority,
    SiteStatus,
    TrafficFlow,
    ValidationError,
)
from firenet.core._checks import check_real  # internal helper shared within firenet

# Signal propagation speed in optical fibre: roughly c / 1.5, because the
# group index of silica fibre is about 1.47. A physical constant, not a
# tunable research parameter.
FIBRE_PROPAGATION_SPEED_M_PER_S: Final = 2.0e8
# A priority class whose cumulative utilization is within this distance of
# 1 is treated as saturated; the M/M/1 formula diverges there.
SATURATION_EPSILON: Final = 1e-9


@dataclass(frozen=True, slots=True, kw_only=True)
class NetworkModelParameters:
    """Model parameters. There are no defaults: every value is a modelling choice.

    - ``mean_packet_size_bits``: mean packet size L; the service rate is
      ``mu = C / L`` packets per second.
    - ``radio_access_delay_ms``: fixed one-way radio access delay
      (scheduling, HARQ, processing), identical for all stations.
    - ``buffer_delay_limit_ms``: the most queueing delay a buffer can hold
      (buffer size divided by drain rate); bounds sojourn time when a class
      saturates.
    - ``remote_server_delay_ms``: one-way delay from the station to a
      remote (non-edge) application server, including its processing.
    - ``degraded_capacity_factor``: share of nominal capacity (station) or
      processing speed (edge) that remains when a site is DEGRADED, in (0, 1].
    """

    mean_packet_size_bits: float
    radio_access_delay_ms: float
    buffer_delay_limit_ms: float
    remote_server_delay_ms: float
    degraded_capacity_factor: float

    def __post_init__(self) -> None:
        owner = "NetworkModelParameters"
        check_real(
            owner,
            "mean_packet_size_bits",
            self.mean_packet_size_bits,
            minimum=0.0,
            exclusive_minimum=True,
        )
        check_real(owner, "radio_access_delay_ms", self.radio_access_delay_ms, minimum=0.0)
        check_real(
            owner,
            "buffer_delay_limit_ms",
            self.buffer_delay_limit_ms,
            minimum=0.0,
            exclusive_minimum=True,
        )
        check_real(owner, "remote_server_delay_ms", self.remote_server_delay_ms, minimum=0.0)
        check_real(
            owner,
            "degraded_capacity_factor",
            self.degraded_capacity_factor,
            minimum=0.0,
            maximum=1.0,
            exclusive_minimum=True,
        )


class FlowService(StrEnum):
    """Why a flow is or is not served, as decided by the model.

    - ``served``: attached to a station and either allocated capacity or
      without demand.
    - ``blocked``: inside the coverage disc of a non-failed station, with
      positive demand, but allocated zero capacity (starved by priority or
      by zero remaining capacity).
    - ``disconnected``: no non-failed station covers the flow's source.
    """

    SERVED = "served"
    BLOCKED = "blocked"
    DISCONNECTED = "disconnected"


@dataclass(frozen=True, slots=True)
class NetworkSnapshot:
    """Ground truth at one instant plus model-derived utilizations.

    ``station_utilization`` is carried throughput divided by *effective*
    capacity (``None`` for a failed station, whose capacity is 0).
    ``edge_utilization`` is reserved sessions divided by ``max_sessions``
    (``None`` for a failed edge server). ``flow_service`` classifies every
    flow (see :class:`FlowService`). All three are ground truth; policies
    only see noisy, possibly missing, delayed measurements and never these
    values.
    """

    state: NetworkState
    station_utilization: Mapping[str, float | None]
    edge_utilization: Mapping[str, float | None]
    flow_service: Mapping[str, FlowService]


def effective_capacity_mbps(
    station: BaseStation, status: SiteStatus, params: NetworkModelParameters
) -> float:
    if status is SiteStatus.FAILED:
        return 0.0
    if status is SiteStatus.DEGRADED:
        capacity = station.capacity_mbps * params.degraded_capacity_factor
        if capacity == 0:
            raise ValidationError("effective_capacity_mbps: degraded capacity underflow")
        return capacity
    return station.capacity_mbps


def max_min_fair_share(demands: Sequence[float], capacity: float) -> list[float]:
    """Water-filling: allocate ``capacity`` max-min fairly among ``demands``.

    Each allocation is ``min(demand, water level)``; the total is
    ``min(sum(demands), capacity)`` up to float rounding. Returns
    allocations in the input order.
    """
    check_real("max_min_fair_share", "capacity", capacity, minimum=0.0)
    for demand in demands:
        check_real("max_min_fair_share", "demand", demand, minimum=0.0)
    allocations = [0.0] * len(demands)
    remaining = max(capacity, 0.0)
    order = sorted(range(len(demands)), key=lambda i: (demands[i], i))
    for position, index in enumerate(order):
        share = remaining / (len(order) - position)
        if demands[index] >= share:
            for unsatisfied in order[position:]:
                allocations[unsatisfied] = share
            break
        granted = demands[index]
        allocations[index] = granted
        remaining = max(remaining - granted, 0.0)
    return allocations


def allocate_station(
    flows: Sequence[tuple[str, Priority, float]], capacity_mbps: float
) -> dict[str, float]:
    """Strict priority between levels, max-min fair within a level.

    ``flows`` are ``(flow_id, effective_priority, demand_mbps)``. Higher
    levels are served first; a level that cannot be fully served shares the
    remainder max-min fairly, and every lower level receives zero.
    """
    check_real("allocate_station", "capacity_mbps", capacity_mbps, minimum=0.0)
    if len({f[0] for f in flows}) != len(flows):
        raise ValidationError("allocate_station: duplicate flow id")
    allocation: dict[str, float] = {}
    remaining = capacity_mbps
    for level in sorted({priority for _, priority, _ in flows}, reverse=True):
        members = sorted((f for f in flows if f[1] == level), key=lambda f: f[0])
        shares = max_min_fair_share([demand for _, _, demand in members], remaining)
        for (flow_id, _, _), share in zip(members, shares, strict=True):
            allocation[flow_id] = share
        # A constrained level consumes all capacity, even if summing
        # rounded shares would leave a tiny positive residue.
        if any(share < f[2] for f, share in zip(members, shares, strict=True)):
            remaining = 0.0
        else:
            remaining = max(remaining - math.fsum(shares), 0.0)
    return allocation


def station_sojourn_ms(
    *,
    capacity_mbps: float,
    sigma_higher: float,
    sigma_including: float,
    params: NetworkModelParameters,
) -> float:
    """Mean time in the station queue plus service, for one priority class.

    M/M/1 with preemptive-resume priority and a common service rate ``mu``:
    ``T_k = (1/mu) / ((1 - sigma_higher) * (1 - sigma_including))``, where
    ``sigma_higher`` is the utilization of strictly higher classes and
    ``sigma_including`` of classes at or above ``k``. The result is capped at
    ``buffer_delay_limit_ms``, and a saturated class returns the cap.
    """
    check_real("station_sojourn_ms", "capacity_mbps", capacity_mbps)
    check_real("station_sojourn_ms", "sigma_higher", sigma_higher, minimum=0.0, maximum=1.0)
    check_real(
        "station_sojourn_ms", "sigma_including", sigma_including, minimum=sigma_higher, maximum=1.0
    )
    if capacity_mbps <= 0:
        raise ValidationError("station_sojourn_ms.capacity_mbps: must be > 0 for a served flow")
    if 1.0 - sigma_including <= SATURATION_EPSILON:
        return params.buffer_delay_limit_ms
    service_ms = params.mean_packet_size_bits / capacity_mbps / 1000.0
    sojourn_ms = service_ms / ((1.0 - sigma_higher) * (1.0 - sigma_including))
    return min(sojourn_ms, params.buffer_delay_limit_ms)


def application_path_ms(
    station: BaseStation,
    edge: EdgeServer | None,
    edge_status: SiteStatus | None,
    params: NetworkModelParameters,
) -> float:
    """One-way delay from the station to the application, including processing."""
    if edge is None:
        return params.remote_server_delay_ms
    processing = edge.processing_delay_ms
    if edge_status is SiteStatus.DEGRADED:
        processing /= params.degraded_capacity_factor
    propagation = 1_000.0 * station.position.distance_to(edge.position)
    return processing + propagation / FIBRE_PROPAGATION_SPEED_M_PER_S


def _attach(
    flow: TrafficFlow, stations: Sequence[BaseStation], status: Mapping[str, SiteStatus]
) -> BaseStation | None:
    candidates = [
        (station.position.distance_to(flow.source_position), station.station_id, station)
        for station in stations
        if status[station.station_id] is not SiteStatus.FAILED
        and station.position.distance_to(flow.source_position) <= station.coverage_radius_m
    ]
    return min(candidates, key=lambda c: (c[0], c[1]))[2] if candidates else None


def evaluate_network(
    template: NetworkState,
    *,
    time_s: float,
    station_status: Mapping[str, SiteStatus],
    edge_status: Mapping[str, SiteStatus],
    priorities: Mapping[str, Priority],
    edge_assignments: Mapping[str, str],
    params: NetworkModelParameters,
) -> NetworkSnapshot:
    """Compute ground truth at ``time_s``.

    ``template`` supplies static attributes only (site positions,
    capacities, radii, edge limits and delays; flow class, position, demand
    and latency budget). Its statuses, priorities and performance fields
    are ignored in favour of the explicit arguments.
    ``edge_assignments`` are reservations; they must not name a failed
    edge server, and they apply only while the flow is served.
    """
    stations = {s.station_id: s for s in template.base_stations}
    servers = {e.server_id: e for e in template.edge_servers}
    flow_ids = {f.flow_id for f in template.flows}
    if (
        station_status.keys() != stations.keys()
        or edge_status.keys() != servers.keys()
        or priorities.keys() != flow_ids
    ):
        raise ValidationError("evaluate_network: status and priority keys must match topology")
    reserved = Counter(edge_assignments.values())
    for flow_id, reserved_on in edge_assignments.items():
        if flow_id not in flow_ids or reserved_on not in servers:
            raise ValidationError("evaluate_network: unknown flow or edge reservation")
        if reserved[reserved_on] > servers[reserved_on].max_sessions:
            raise ValidationError("evaluate_network: edge session limit exceeded")
        if edge_status[reserved_on] is SiteStatus.FAILED:
            raise ValidationError(
                f"evaluate_network: {flow_id!r} reserved on failed {reserved_on!r}"
            )

    attachment = {
        f.flow_id: _attach(f, template.base_stations, station_status) for f in template.flows
    }
    capacity = {
        sid: effective_capacity_mbps(s, station_status[sid], params) for sid, s in stations.items()
    }
    allocation: dict[str, float] = {}
    for station_id in sorted(stations):
        members = [
            (f.flow_id, priorities[f.flow_id], f.demand_mbps)
            for f in template.flows
            if (attached := attachment[f.flow_id]) is not None and attached.station_id == station_id
        ]
        allocation.update(allocate_station(members, capacity[station_id]))

    # A flow with demand but no throughput is blocked, so treat it as unserved.
    served = {
        f.flow_id: attachment[f.flow_id]
        for f in template.flows
        if attachment[f.flow_id] is not None
        and not (f.demand_mbps > 0 and allocation[f.flow_id] == 0)
    }

    flows: list[TrafficFlow] = []
    for flow in template.flows:
        priority = priorities[flow.flow_id]
        station = served.get(flow.flow_id)
        if station is None:
            flows.append(_unserved(flow, priority))
            continue
        c_eff = capacity[station.station_id]
        same_station = [
            (priorities[g.flow_id], allocation[g.flow_id])
            for g in template.flows
            if (s := served.get(g.flow_id)) is not None and s.station_id == station.station_id
        ]
        sigma_higher = min(sum(x for p, x in same_station if p > priority) / c_eff, 1.0)
        sigma_including = min(sum(x for p, x in same_station if p >= priority) / c_eff, 1.0)
        server_id = edge_assignments.get(flow.flow_id)
        edge = servers[server_id] if server_id is not None else None
        latency = (
            params.radio_access_delay_ms
            + station_sojourn_ms(
                capacity_mbps=c_eff,
                sigma_higher=sigma_higher,
                sigma_including=sigma_including,
                params=params,
            )
            + application_path_ms(
                station, edge, edge_status[server_id] if server_id is not None else None, params
            )
        )
        throughput = allocation[flow.flow_id]
        loss = 0.0 if flow.demand_mbps == 0 else (flow.demand_mbps - throughput) / flow.demand_mbps
        flows.append(
            TrafficFlow(
                flow_id=flow.flow_id,
                traffic_class=flow.traffic_class,
                priority=priority,
                source_position=flow.source_position,
                demand_mbps=flow.demand_mbps,
                latency_budget_ms=flow.latency_budget_ms,
                serving_station_id=station.station_id,
                edge_server_id=server_id,
                throughput_mbps=throughput,
                latency_ms=latency,
                loss_ratio=min(max(loss, 0.0), 1.0),
            )
        )

    state = NetworkState(
        time_s=time_s,
        base_stations=tuple(
            _with_status(s, station_status[s.station_id]) for s in template.base_stations
        ),
        edge_servers=tuple(
            _with_status(e, edge_status[e.server_id]) for e in template.edge_servers
        ),
        flows=tuple(flows),
    )
    carried = {sid: 0.0 for sid in stations}
    for flow in state.flows:
        if flow.serving_station_id is not None:
            carried[flow.serving_station_id] += flow.throughput_mbps
    station_utilization: dict[str, float | None] = {
        sid: None if capacity[sid] == 0 else min(carried[sid] / capacity[sid], 1.0)
        for sid in sorted(stations)
    }
    edge_utilization: dict[str, float | None] = {
        sid: None
        if edge_status[sid] is SiteStatus.FAILED
        else min(reserved[sid] / servers[sid].max_sessions, 1.0)
        for sid in sorted(servers)
    }
    flow_service = {
        f.flow_id: FlowService.SERVED
        if f.flow_id in served
        else FlowService.DISCONNECTED
        if attachment[f.flow_id] is None
        else FlowService.BLOCKED
        for f in template.flows
    }
    return NetworkSnapshot(
        state=state,
        station_utilization=MappingProxyType(station_utilization),
        edge_utilization=MappingProxyType(edge_utilization),
        flow_service=MappingProxyType(dict(sorted(flow_service.items()))),
    )


def _unserved(flow: TrafficFlow, priority: Priority) -> TrafficFlow:
    return TrafficFlow(
        flow_id=flow.flow_id,
        traffic_class=flow.traffic_class,
        priority=priority,
        source_position=flow.source_position,
        demand_mbps=flow.demand_mbps,
        latency_budget_ms=flow.latency_budget_ms,
        serving_station_id=None,
        edge_server_id=None,
        throughput_mbps=0.0,
        latency_ms=None,
        loss_ratio=1.0,
    )


def _with_status[S: (BaseStation, EdgeServer)](site: S, status: SiteStatus) -> S:
    return replace(site, status=status)
