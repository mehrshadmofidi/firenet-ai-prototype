"""Metric registry: name, scope, unit and one-line definition of every metric.

The full formulas, denominators and edge cases are in ``docs/metrics.md``.
A test checks that every metric the aggregator emits is registered here
and documented there.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from firenet.core import ValidationError

METRICS_VERSION: Final = 1


class Scope(StrEnum):
    TRAFFIC_CLASS = "traffic_class"  # scope_id: "all" or a TrafficClass value
    STATION = "station"  # scope_id: station id
    EDGE_SERVER = "edge_server"  # scope_id: server id
    EPISODE = "episode"  # scope_id: "all"
    ACTION_TYPE = "action_type"  # scope_id: action class name


ALL: Final = "all"


@dataclass(frozen=True, slots=True)
class MetricDefinition:
    name: str
    scope: Scope
    unit: str
    definition: str


def _defs(*items: tuple[str, Scope, str, str]) -> Mapping[tuple[Scope, str], MetricDefinition]:
    table = {
        (scope, name): MetricDefinition(name, scope, unit, text)
        for name, scope, unit, text in items
    }
    return MappingProxyType(table)


_T, _S, _E, _P, _A = (
    Scope.TRAFFIC_CLASS,
    Scope.STATION,
    Scope.EDGE_SERVER,
    Scope.EPISODE,
    Scope.ACTION_TYPE,
)

METRICS: Final = _defs(
    ("active_flows", _T, "flows", "flows with positive demand"),
    ("zero_demand_flows", _T, "flows", "flows with zero demand (excluded from flow metrics)"),
    ("offered_load_mbps", _T, "Mbps", "time-average total demand of the scope"),
    ("throughput_mbps", _T, "Mbps", "time-average total carried throughput"),
    ("delivery_ratio", _T, "1", "carried volume / offered volume (fluid)"),
    ("loss_ratio", _T, "1", "1 - delivery_ratio (fluid overflow approximation)"),
    ("service_availability", _T, "1", "share of active flow-time that is served"),
    ("connectivity_availability", _T, "1", "share of active flow-time not disconnected"),
    ("starvation_ratio", _T, "1", "share of active flow-time that is blocked"),
    ("disconnection_ratio", _T, "1", "share of active flow-time that is disconnected"),
    ("starved_flows", _T, "flows", "active flows blocked during any interval"),
    ("served_flow_time_s", _T, "s", "served active flow-time: the latency denominator"),
    ("mean_latency_ms", _T, "ms", "mean modeled latency over served active flow-time"),
    ("p50_latency_ms", _T, "ms", "time-weighted empirical median of modeled latency"),
    ("p95_latency_ms", _T, "ms", "time-weighted empirical P95 of modeled latency"),
    ("p99_latency_ms", _T, "ms", "time-weighted empirical P99 of modeled latency"),
    ("sla_violation_ratio", _T, "1", "share of active flow-time unserved or over budget"),
    (
        "latency_budget_exceedance_ratio",
        _T,
        "1",
        "share of served active flow-time with latency over budget",
    ),
    ("jain_fairness_index", _T, "1", "Jain's index of per-flow delivery ratios"),
    (
        "priority_override_ratio",
        _T,
        "1",
        "share of active flow-time with effective priority != base priority",
    ),
    ("mean_utilization", _S, "1", "time-weighted mean utilization while not failed"),
    ("failed_time_ratio", _S, "1", "share of the horizon the station is failed"),
    ("mean_utilization", _E, "1", "time-weighted mean session utilization while not failed"),
    ("failed_time_ratio", _E, "1", "share of the horizon the edge server is failed"),
    ("decisions", _P, "count", "policy decisions (observations delivered)"),
    ("actions_requested", _P, "count", "actions returned by the policy"),
    ("actions_applied", _P, "count", "policy actions accepted by the executor"),
    ("actions_rejected", _P, "count", "policy actions rejected"),
    ("holds_expired", _P, "count", "priority holds that expired"),
    ("rejection_rate", _P, "1", "actions_rejected / actions_requested"),
    ("actions_requested", _A, "count", "actions of this type returned by the policy"),
    ("actions_applied", _A, "count", "actions of this type accepted"),
    ("actions_rejected", _A, "count", "actions of this type rejected"),
)


@dataclass(frozen=True, slots=True)
class MetricValue:
    """One metric of one episode. ``value`` is ``None`` only with a ``missing_reason``."""

    scope: Scope
    scope_id: str
    metric: str
    value: float | int | None
    missing_reason: str | None = None

    def __post_init__(self) -> None:
        if (self.scope, self.metric) not in METRICS:
            raise ValidationError(f"MetricValue: unregistered metric {self.scope}/{self.metric}")
        if self.value is None:
            if not self.missing_reason:
                raise ValidationError(f"MetricValue {self.metric}: missing value needs a reason")
        else:
            if self.missing_reason is not None:
                raise ValidationError(f"MetricValue {self.metric}: reason given for a value")
            if type(self.value) not in (int, float) or not math.isfinite(self.value):
                raise ValidationError(f"MetricValue {self.metric}: value must be a finite number")

    @property
    def unit(self) -> str:
        return METRICS[(self.scope, self.metric)].unit

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.scope.value, self.scope_id, self.metric)
