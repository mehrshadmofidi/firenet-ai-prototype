"""Ground-truth samples with validity intervals: the input contract of the metrics.

The network model is quasi-static: it is evaluated at decision epochs and
its state holds until the next epoch (``docs/simulation_model.md`` §1). A
:class:`StateSample` therefore pairs one ground-truth ``NetworkState`` with
the interval on which it holds, ``[state.time_s, valid_until_s)``, and
carries the model-derived quantities the metrics need (utilizations and
the service classification of every flow).

Interval weights are kept in **integer milliseconds**, so that time sums
are exact and quantile boundaries are not moved by floating-point error.
The last sample of an episode ends at the horizon. If it is taken *at* the
horizon its weight is zero (a *terminal* sample): it is recorded but does
not contribute to any time-weighted metric. If the horizon is not a
multiple of the sampling interval, the last interval is *partial*.

This module imports only ``firenet.core``. The experiments layer adapts
the network layer's snapshots into these samples.
"""

import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from firenet.core import NetworkState, SiteStatus, ValidationError
from firenet.core._checks import check_instance, check_real  # internal helper shared within firenet

MS_PER_SECOND: Final = 1_000
_MS_TOLERANCE: Final = 1e-6


class ServiceClass(StrEnum):
    """Service state of a flow during an interval (same values as the network model)."""

    SERVED = "served"
    BLOCKED = "blocked"  # covered by a non-failed station, positive demand, zero allocation
    DISCONNECTED = "disconnected"  # no non-failed station covers the flow


def to_ms(time_s: float, *, where: str) -> int:
    """Seconds to integer milliseconds, rejecting values that are not multiples of 1 ms."""
    check_real(where, "time_s", time_s, minimum=0.0)
    scaled = time_s * MS_PER_SECOND
    if not math.isfinite(scaled):
        raise ValidationError(f"{where}: timestamp overflow")
    ms = round(scaled)
    if (time_s > 0 and ms == 0) or abs(scaled - ms) > _MS_TOLERANCE:
        raise ValidationError(f"{where}: {time_s!r} s is not a multiple of 1 ms")
    return ms


def _frozen_ratios(owner: str, field: str, value: object) -> Mapping[str, float | None]:
    if not isinstance(value, Mapping):
        raise ValidationError(f"{owner}.{field}: expected a mapping")
    for key, ratio in value.items():
        if type(key) is not str:
            raise ValidationError(f"{owner}.{field}: keys must be strings")
        if ratio is not None:
            check_real(owner, f"{field}[{key}]", ratio, minimum=0.0, maximum=1.0)
    return MappingProxyType(dict(sorted(value.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class StateSample:
    """Ground truth that holds on ``[state.time_s, valid_until_s)``.

    - ``station_utilization``: carried throughput / effective capacity, in
      [0, 1]; ``None`` exactly when the station is FAILED.
    - ``edge_utilization``: reserved sessions / ``max_sessions``, in [0, 1];
      ``None`` exactly when the edge server is FAILED.
    - ``flow_service``: the :class:`ServiceClass` of every flow; SERVED
      exactly when the flow has a serving station.
    """

    state: NetworkState
    valid_until_s: float
    station_utilization: Mapping[str, float | None]
    edge_utilization: Mapping[str, float | None]
    flow_service: Mapping[str, ServiceClass]

    def __post_init__(self) -> None:
        owner = "StateSample"
        check_instance(owner, "state", self.state, NetworkState)
        start = to_ms(self.state.time_s, where=f"{owner}.state.time_s")
        end = to_ms(self.valid_until_s, where=f"{owner}.valid_until_s")
        if end < start:
            raise ValidationError(f"{owner}.valid_until_s: before the sample time")
        stations = {s.station_id: s.status for s in self.state.base_stations}
        servers = {e.server_id: e.status for e in self.state.edge_servers}
        station_util = _frozen_ratios(owner, "station_utilization", self.station_utilization)
        edge_util = _frozen_ratios(owner, "edge_utilization", self.edge_utilization)
        for field, util, status in (
            ("station_utilization", station_util, stations),
            ("edge_utilization", edge_util, servers),
        ):
            if util.keys() != status.keys():
                raise ValidationError(f"{owner}.{field}: keys must match the sites")
            for site_id, value in util.items():
                if (value is None) != (status[site_id] is SiteStatus.FAILED):
                    raise ValidationError(
                        f"{owner}.{field}[{site_id}]: must be None exactly when the site failed"
                    )
        if not isinstance(self.flow_service, Mapping):
            raise ValidationError(f"{owner}.flow_service: expected a mapping")
        flows = {f.flow_id: f for f in self.state.flows}
        if self.flow_service.keys() != flows.keys():
            raise ValidationError(f"{owner}.flow_service: keys must match the flows")
        for flow_id, service in self.flow_service.items():
            if type(service) is not ServiceClass:
                raise ValidationError(f"{owner}.flow_service[{flow_id}]: expected ServiceClass")
            if (service is ServiceClass.SERVED) != (flows[flow_id].serving_station_id is not None):
                raise ValidationError(
                    f"{owner}.flow_service[{flow_id}]: SERVED exactly when the flow is served"
                )
            if service is ServiceClass.BLOCKED and flows[flow_id].demand_mbps == 0:
                raise ValidationError(f"{owner}.flow_service[{flow_id}]: blocked without demand")
        object.__setattr__(self, "station_utilization", station_util)
        object.__setattr__(self, "edge_utilization", edge_util)
        object.__setattr__(
            self, "flow_service", MappingProxyType(dict(sorted(self.flow_service.items())))
        )

    @property
    def weight_ms(self) -> int:
        """Length of the validity interval in milliseconds (0 for a terminal sample)."""
        return to_ms(self.valid_until_s, where="StateSample") - to_ms(
            self.state.time_s, where="StateSample"
        )


def validity_ends(times_s: Sequence[float], horizon_s: float) -> tuple[float, ...]:
    """End of each sample's validity interval: the next sample time, or the horizon.

    ``times_s`` must start at 0, increase strictly and not exceed the horizon,
    so the intervals partition ``[0, horizon_s)``.
    """
    horizon_ms = to_ms(horizon_s, where="validity_ends.horizon_s")
    ticks = [to_ms(t, where="validity_ends.times_s") for t in times_s]
    if not ticks or ticks[0] != 0:
        raise ValidationError("validity_ends: the first sample must be at t = 0")
    if any(b <= a for a, b in itertools.pairwise(ticks)) or ticks[-1] > horizon_ms:
        raise ValidationError("validity_ends: times must increase strictly up to the horizon")
    ends = [*ticks[1:], horizon_ms]
    return tuple(end / MS_PER_SECOND for end in ends)


def check_episode(samples: Sequence[StateSample], horizon_s: float) -> None:
    """Check that ``samples`` partition ``[0, horizon_s)`` over one fixed topology."""
    if not samples:
        raise ValidationError("check_episode: no samples")
    expected_ends = validity_ends([s.state.time_s for s in samples], horizon_s)
    if tuple(to_ms(s.valid_until_s, where="end") for s in samples) != tuple(
        to_ms(t, where="expected") for t in expected_ends
    ):
        raise ValidationError("check_episode: validity intervals are not contiguous")

    def topology(sample: StateSample) -> tuple[object, ...]:
        state = sample.state
        return (
            tuple(
                (s.station_id, s.position, s.coverage_radius_m, s.capacity_mbps)
                for s in state.base_stations
            ),
            tuple(
                (e.server_id, e.position, e.max_sessions, e.processing_delay_ms)
                for e in state.edge_servers
            ),
            tuple(
                (f.flow_id, f.traffic_class, f.demand_mbps, f.source_position, f.latency_budget_ms)
                for f in state.flows
            ),
        )

    first = topology(samples[0])
    if any(topology(sample) != first for sample in samples[1:]):
        raise ValidationError("check_episode: sites, flows or demands change between samples")
