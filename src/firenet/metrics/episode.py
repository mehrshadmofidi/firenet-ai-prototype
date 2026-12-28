"""Per-episode metrics from ground-truth samples and the event trace.

Notation (full definitions in ``docs/metrics.md``): samples ``k`` hold on
intervals of ``w_k`` milliseconds; ``T = sum_k w_k`` is the horizon. For a
scope (all flows, or one traffic class), ``F`` is its set of *active*
flows (``demand > 0``). Flow ``f`` has demand ``d_f``, carried throughput
``x_fk``, modeled latency ``l_fk`` (served only) and service class
``s_fk`` in each interval.

Missing values are never replaced by zero: a metric whose denominator is
zero is reported as ``None`` with a reason. Conditional latency metrics
are always reported together with availability, starvation, delivery and
SLA metrics, whose denominators include unserved flow-time.
"""

import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from fractions import Fraction
from typing import Final

from firenet.core import (
    ACTION_TYPES,
    EventKind,
    Priority,
    SimulationEvent,
    TrafficClass,
    TrafficFlow,
    ValidationError,
)
from firenet.metrics.definitions import ALL, MetricValue, Scope
from firenet.metrics.samples import ServiceClass, StateSample, check_episode

SUPPORTED_PAYLOAD_VERSION: Final = 1
LATENCY_QUANTILES: Final = (
    ("p50_latency_ms", Fraction(50, 100)),
    ("p95_latency_ms", Fraction(95, 100)),
    ("p99_latency_ms", Fraction(99, 100)),
)

NO_ACTIVE_FLOWS: Final = "no active (positive-demand) flows in scope"
NO_SERVED_TIME: Final = "no served active flow-time in scope; latency is undefined"
NO_OFFERED_VOLUME: Final = "no offered volume in scope"
ZERO_DELIVERY: Final = "every active flow delivered nothing; the index is 0/0"
SITE_ALWAYS_FAILED: Final = "site failed for the whole horizon"
NO_REQUESTS: Final = "no actions requested"


def weighted_quantile(pairs: Iterable[tuple[float, int]], level: Fraction) -> float | None:
    """Lower weighted empirical quantile: ``min{v : W(v) >= level * W_total}``.

    ``pairs`` are ``(value, weight_ms)``. ``W(v)`` is the total weight of
    values ``<= v``. Zero-weight pairs are ignored. Comparisons are exact
    (integer weights, rational level); no interpolation. Returns ``None`` if
    the total weight is zero.
    """
    if not isinstance(level, Fraction) or not 0 < level <= 1:
        raise ValidationError("weighted_quantile: level must be in (0, 1]")
    items = list(pairs)
    for value, weight in items:
        if (
            type(weight) is not int
            or weight < 0
            or type(value) not in (int, float)
            or not math.isfinite(value)
        ):
            raise ValidationError("weighted_quantile: weights must be ints >= 0, values finite")
    positive = sorted((value, weight) for value, weight in items if weight > 0)
    total = sum(weight for _, weight in positive)
    if total == 0:
        return None
    target = level * total
    cumulative = 0
    for value, weight in positive:
        cumulative += weight
        if cumulative >= target:
            return value
    raise AssertionError("unreachable: cumulative weight reaches the total")  # pragma: no cover


def jain_index(values: Sequence[float]) -> float | None:
    """Jain's fairness index ``(sum x)^2 / (n * sum x^2)``; ``None`` if ``n = 0`` or all zero."""
    if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in values):
        raise ValidationError("jain_index: values must be finite and >= 0")
    scale = max(values, default=0.0)
    if scale == 0:
        return None
    # Jain's index is scale invariant. Avoid squaring tiny delivery fractions directly.
    scaled = [v / scale for v in values]
    squares = math.fsum(v * v for v in scaled)
    return min(math.fsum(scaled) ** 2 / (len(values) * squares), 1.0)


def _share(numerator: int, denominator: int) -> float | None:
    """Exact integer ratio as a float, or ``None`` for a zero denominator."""
    return numerator / denominator if denominator else None


def _value(
    scope: Scope, scope_id: str, metric: str, value: float | int | None, reason: str
) -> MetricValue:
    if value is None:
        return MetricValue(scope, scope_id, metric, None, reason)
    return MetricValue(scope, scope_id, metric, value)


def _flow_metrics(
    scope_id: str,
    flow_ids: Sequence[str],
    samples: Sequence[StateSample],
    total_ms: int,
    base_priorities: Mapping[str, Priority],
) -> list[MetricValue]:
    flows0 = {f.flow_id: f for f in samples[0].state.flows}
    active = [fid for fid in flow_ids if flows0[fid].demand_mbps > 0]
    zero_demand = len(flow_ids) - len(active)

    served_ms = blocked_ms = disconnected_ms = override_ms = violation_ms = 0
    exceed_ms = 0
    latency_pairs: list[tuple[float, int]] = []
    latency_terms: list[float] = []
    carried: dict[str, list[float]] = {fid: [] for fid in flow_ids}
    starved: set[str] = set()
    for sample in samples:
        w = sample.weight_ms
        if w == 0:
            continue
        by_id: dict[str, TrafficFlow] = {f.flow_id: f for f in sample.state.flows}
        for fid in flow_ids:
            carried[fid].append(w * by_id[fid].throughput_mbps)
        for fid in active:
            flow, service = by_id[fid], sample.flow_service[fid]
            if flow.priority != base_priorities[fid]:
                override_ms += w
            if service is ServiceClass.SERVED:
                latency = flow.latency_ms
                if latency is None:  # pragma: no cover - StateSample guarantees it
                    raise ValidationError("served flow without latency")
                served_ms += w
                latency_pairs.append((latency, w))
                latency_terms.append(w * latency)
                if latency > flow.latency_budget_ms:
                    exceed_ms += w
                    violation_ms += w
            else:
                violation_ms += w
                if service is ServiceClass.BLOCKED:
                    blocked_ms += w
                    starved.add(fid)
                else:
                    disconnected_ms += w

    offered = math.fsum(flows0[fid].demand_mbps * total_ms for fid in flow_ids)
    delivered = math.fsum(x for fid in flow_ids for x in carried[fid])
    active_ms = len(active) * total_ms

    delivery = min(delivered / offered, 1.0) if offered > 0 else None
    per_flow_delivery = [
        math.fsum(carried[fid]) / (flows0[fid].demand_mbps * total_ms) for fid in active
    ]
    t = Scope.TRAFFIC_CLASS
    rows = [
        MetricValue(t, scope_id, "active_flows", len(active)),
        MetricValue(t, scope_id, "zero_demand_flows", zero_demand),
        MetricValue(t, scope_id, "offered_load_mbps", offered / total_ms),
        MetricValue(t, scope_id, "throughput_mbps", delivered / total_ms),
        _value(t, scope_id, "delivery_ratio", delivery, NO_OFFERED_VOLUME),
        _value(
            t,
            scope_id,
            "loss_ratio",
            None if delivery is None else max(1.0 - delivery, 0.0),
            NO_OFFERED_VOLUME,
        ),
    ]
    for metric, numerator in (
        ("service_availability", served_ms),
        ("connectivity_availability", served_ms + blocked_ms),
        ("starvation_ratio", blocked_ms),
        ("disconnection_ratio", disconnected_ms),
    ):
        rows.append(_value(t, scope_id, metric, _share(numerator, active_ms), NO_ACTIVE_FLOWS))
    rows += [
        MetricValue(t, scope_id, "starved_flows", len(starved)),
        MetricValue(t, scope_id, "served_flow_time_s", served_ms / 1_000),
        _value(
            t,
            scope_id,
            "mean_latency_ms",
            math.fsum(latency_terms) / served_ms if served_ms else None,
            NO_SERVED_TIME,
        ),
    ]
    for metric, level in LATENCY_QUANTILES:
        rows.append(
            _value(t, scope_id, metric, weighted_quantile(latency_pairs, level), NO_SERVED_TIME)
        )
    rows += [
        _value(
            t, scope_id, "sla_violation_ratio", _share(violation_ms, active_ms), NO_ACTIVE_FLOWS
        ),
        _value(
            t,
            scope_id,
            "latency_budget_exceedance_ratio",
            _share(exceed_ms, served_ms),
            NO_SERVED_TIME,
        ),
        _value(
            t,
            scope_id,
            "jain_fairness_index",
            jain_index(per_flow_delivery),
            NO_ACTIVE_FLOWS if not active else ZERO_DELIVERY,
        ),
        _value(
            t,
            scope_id,
            "priority_override_ratio",
            _share(override_ms, active_ms),
            NO_ACTIVE_FLOWS,
        ),
    ]
    return rows


def _site_metrics(
    scope: Scope,
    site_ids: Sequence[str],
    samples: Sequence[StateSample],
    total_ms: int,
) -> list[MetricValue]:
    rows: list[MetricValue] = []
    for site_id in site_ids:
        up_ms = 0
        terms: list[float] = []
        for sample in samples:
            utilization = (
                sample.station_utilization if scope is Scope.STATION else sample.edge_utilization
            )[site_id]
            if utilization is not None and sample.weight_ms:
                up_ms += sample.weight_ms
                terms.append(sample.weight_ms * utilization)
        rows.append(
            _value(
                scope,
                site_id,
                "mean_utilization",
                math.fsum(terms) / up_ms if up_ms else None,
                SITE_ALWAYS_FAILED,
            )
        )
        rows.append(MetricValue(scope, site_id, "failed_time_ratio", (total_ms - up_ms) / total_ms))
    return rows


def _payload_field(event: SimulationEvent, *path: str) -> object:
    version = event.payload.get("payload_version")
    if type(version) is not int or version != SUPPORTED_PAYLOAD_VERSION:
        raise ValidationError(f"{event.kind}: unsupported payload_version")
    value: object = event.payload
    for key in path:
        if not isinstance(value, Mapping) or key not in value:
            raise ValidationError(f"{event.kind}: payload has no {'.'.join(path)}")
        value = value[key]
    return value


def action_metrics(events: Sequence[SimulationEvent]) -> list[MetricValue]:
    """Decision and action counts from a payload-version-1 trace."""
    type_names = [cls.__name__ for cls in ACTION_TYPES]
    counts: Counter[tuple[str, str]] = Counter()
    decisions = expired = 0
    for event in events:
        if event.kind is EventKind.OBSERVATION_EMITTED:
            _payload_field(event, "observation")
            decisions += 1
        elif event.kind is EventKind.ACTION_REQUESTED:
            counts["requested", str(_payload_field(event, "action", "type"))] += 1
        elif event.kind is EventKind.ACTION_REJECTED:
            counts["rejected", str(_payload_field(event, "action", "type"))] += 1
        elif event.kind is EventKind.ACTION_APPLIED:
            origin = _payload_field(event, "origin")
            if origin == "expiry":
                expired += 1
            elif origin == "policy":
                counts["applied", str(_payload_field(event, "action", "type"))] += 1
            else:
                raise ValidationError(f"unknown action origin {origin!r}")
    unknown = {name for _, name in counts} - set(type_names)
    if unknown:
        raise ValidationError(f"unknown action types {sorted(unknown)}")

    def total(kind: str) -> int:
        return sum(counts[kind, name] for name in type_names)

    for name in type_names:
        if counts["requested", name] != counts["applied", name] + counts["rejected", name]:
            raise ValidationError(f"inconsistent action outcomes for {name}")
    requested, rejected = total("requested"), total("rejected")
    p, a = Scope.EPISODE, Scope.ACTION_TYPE
    rows = [
        MetricValue(p, ALL, "decisions", decisions),
        MetricValue(p, ALL, "actions_requested", requested),
        MetricValue(p, ALL, "actions_applied", total("applied")),
        MetricValue(p, ALL, "actions_rejected", rejected),
        MetricValue(p, ALL, "holds_expired", expired),
        _value(p, ALL, "rejection_rate", rejected / requested if requested else None, NO_REQUESTS),
    ]
    for name in type_names:
        for kind in ("requested", "applied", "rejected"):
            rows.append(MetricValue(a, name, f"actions_{kind}", counts[kind, name]))
    return rows


def episode_metrics(
    samples: Sequence[StateSample],
    events: Sequence[SimulationEvent],
    *,
    base_priorities: Mapping[str, Priority],
) -> tuple[MetricValue, ...]:
    """All metrics of one episode, in a fixed order.

    ``samples`` must partition ``[0, T)`` (see :func:`check_episode`), with
    ``T`` the last sample's ``valid_until_s``. ``base_priorities`` are the
    flows' priorities without any policy hold (the scenario's values).
    """
    if not samples:
        raise ValidationError("episode_metrics: no samples")
    check_episode(samples, samples[-1].valid_until_s)
    total_ms = sum(sample.weight_ms for sample in samples)
    if total_ms == 0:
        raise ValidationError("episode_metrics: zero horizon")
    flows = samples[0].state.flows
    if base_priorities.keys() != {f.flow_id for f in flows}:
        raise ValidationError("episode_metrics: base priorities must cover exactly the flows")
    rows = _flow_metrics(ALL, [f.flow_id for f in flows], samples, total_ms, base_priorities)
    for traffic_class in TrafficClass:
        members = [f.flow_id for f in flows if f.traffic_class is traffic_class]
        if members:
            rows += _flow_metrics(traffic_class.value, members, samples, total_ms, base_priorities)
    state = samples[0].state
    rows += _site_metrics(
        Scope.STATION, [s.station_id for s in state.base_stations], samples, total_ms
    )
    rows += _site_metrics(
        Scope.EDGE_SERVER, [e.server_id for e in state.edge_servers], samples, total_ms
    )
    rows += action_metrics(events)
    return tuple(rows)
