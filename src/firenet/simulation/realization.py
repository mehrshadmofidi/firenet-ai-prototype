"""Pre-generated exogenous realizations: one per replication, shared by every policy.

An :class:`ExogenousRealization` is a pure function of the scenario, the
scripted schedule, the :class:`ExogenousModel` and the **replication seed**.
It is generated *before* any episode runs, so no policy can influence it,
and the runner passes the same realization to every policy of a
replication (common random numbers).

**Stream derivation (per entity).** Each random process of each site has its
own generator::

    namespace = f"exogenous.{process}.{site_kind}"          # a valid stream name
    stream    = RandomStreams(derive_seed(seed, namespace)).stream(site_id)

``process`` is one of :data:`PROCESSES`. Both names pass the core stream-name
check (``[A-Za-z0-9_.-]``, at most 64 characters, no ``/``), and neither uses
the ``replication/<i>`` namespace that ``RandomStreams.replication`` reserves.
Because each site and process owns its stream, adding a site, changing
another site's parameters or enabling another process never shifts a site's
draws.

Modes:

- ``schedule``: no stochastic process; the realization *is* the scripted
  schedule, identical in every replication (the Phase 1C/1D behaviour).
- ``stochastic``: scripted changes plus generated failure/repair changes.
  Scripted and stochastic sites are disjoint.
"""

import random
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from firenet.core import EmergencyScenario, RandomStreams, SiteStatus, ValidationError, derive_seed
from firenet.core._checks import check_identifier, check_instance, check_int, check_tuple_of
from firenet.simulation.clock import TICKS_PER_SECOND, ticks_to_seconds, to_ticks
from firenet.simulation.exogenous import ExogenousSchedule, SiteKind, SiteStatusChange
from firenet.simulation.failures import (
    FailureGroup,
    OutageInterval,
    SiteHistory,
    TickInterval,
    alternating_renewal,
    battery_depletions,
    exponential_duration,
    status_changes,
    ticks_of,
)

REALIZATION_VERSION: Final = 1

#: Random processes with their own per-site stream, in this fixed order.
PROCESSES: Final = (
    "equipment-failure",
    "equipment-repair",
    "power-interruption",
    "power-restoration",
)


class ExogenousMode(StrEnum):
    SCHEDULE = "schedule"
    STOCHASTIC = "stochastic"


_KIND_ORDER: Final = {SiteKind.BASE_STATION: 0, SiteKind.EDGE_SERVER: 1}


@dataclass(frozen=True, slots=True, kw_only=True)
class ExogenousModel:
    """The stochastic exogenous processes of an experiment (none: schedule mode)."""

    failure_groups: tuple[FailureGroup, ...]

    def __post_init__(self) -> None:
        check_tuple_of("ExogenousModel", "failure_groups", self.failure_groups, FailureGroup)
        group_ids = [g.group_id for g in self.failure_groups]
        if len(set(group_ids)) != len(group_ids):
            raise ValidationError("ExogenousModel.failure_groups: duplicate group_id")
        sites = [(g.site_kind, s) for g in self.failure_groups for s in g.site_ids]
        if len(set(sites)) != len(sites):
            raise ValidationError("ExogenousModel: a site belongs to more than one failure group")

    @property
    def mode(self) -> ExogenousMode:
        return ExogenousMode.STOCHASTIC if self.failure_groups else ExogenousMode.SCHEDULE

    def check_against(self, scenario: EmergencyScenario, schedule: ExogenousSchedule) -> None:
        """Sites must exist, must not start failed and must not also be scripted."""
        state = scenario.initial_state
        initial = {
            SiteKind.BASE_STATION: {s.station_id: s.status for s in state.base_stations},
            SiteKind.EDGE_SERVER: {e.server_id: e.status for e in state.edge_servers},
        }
        scripted = {(c.site_kind, c.site_id) for c in schedule.site_changes}
        for group in self.failure_groups:
            where = f"ExogenousModel.failure_groups[{group.group_id}]"
            for site_id in group.site_ids:
                status = initial[group.site_kind].get(site_id)
                if status is None:
                    raise ValidationError(f"{where}: unknown {group.site_kind} {site_id!r}")
                if status is SiteStatus.FAILED:
                    raise ValidationError(f"{where}: {site_id!r} starts failed")
                if (group.site_kind, site_id) in scripted:
                    raise ValidationError(
                        f"{where}: {site_id!r} also has scripted schedule changes; "
                        "scripted and stochastic sites must be disjoint"
                    )


@dataclass(frozen=True, slots=True, kw_only=True)
class ExogenousRealization:
    """Everything exogenous that happens in one replication, fixed before any episode."""

    realization_version: int
    mode: ExogenousMode
    replication: int
    seed: int
    horizon_s: float
    site_histories: tuple[SiteHistory, ...]
    site_changes: tuple[SiteStatusChange, ...]

    def __post_init__(self) -> None:
        owner = "ExogenousRealization"
        check_int(owner, "realization_version", self.realization_version)
        if self.realization_version != REALIZATION_VERSION:
            raise ValidationError(f"{owner}.realization_version: only {REALIZATION_VERSION}")
        check_instance(owner, "mode", self.mode, ExogenousMode)
        check_int(owner, "replication", self.replication, minimum=0)
        check_int(owner, "seed", self.seed, minimum=0)
        to_ticks(self.horizon_s, owner=owner, field="horizon_s")
        check_tuple_of(owner, "site_histories", self.site_histories, SiteHistory)
        check_tuple_of(owner, "site_changes", self.site_changes, SiteStatusChange)
        if self.mode is ExogenousMode.SCHEDULE and self.site_histories:
            raise ValidationError(f"{owner}: schedule mode has no stochastic site histories")

    def schedule(self) -> ExogenousSchedule:
        """The schedule the environment consumes."""
        return ExogenousSchedule(site_changes=self.site_changes)


def entity_stream(seed: int, process: str, site_kind: SiteKind, site_id: str) -> random.Random:
    """The generator of one process of one site (see the module docstring)."""
    if process not in PROCESSES:
        raise ValidationError(f"entity_stream: unknown process {process!r}")
    namespace = f"exogenous.{process}.{site_kind.value}"
    check_identifier("entity_stream", "namespace", namespace)
    return RandomStreams(derive_seed(seed, namespace)).stream(site_id)


def _interval(tick: TickInterval) -> OutageInterval:
    start, end = tick
    return OutageInterval(
        start_s=ticks_to_seconds(start), end_s=None if end is None else ticks_to_seconds(end)
    )


def _site(
    group: FailureGroup, site_id: str, base_status: SiteStatus, seed: int, horizon_ticks: int
) -> tuple[SiteHistory, list[tuple[int, SiteStatus]]]:
    kind = group.site_kind
    repairs: list[TickInterval] = []
    interruptions: list[TickInterval] = []
    depletions: list[TickInterval] = []
    battery_status = SiteStatus.OPERATIONAL
    if (equipment := group.equipment) is not None:
        fail_rng = entity_stream(seed, "equipment-failure", kind, site_id)
        repair_rng = entity_stream(seed, "equipment-repair", kind, site_id)
        repairs = ticks_of(
            alternating_renewal(
                lambda: exponential_duration(fail_rng, equipment.mean_time_to_failure_s),
                lambda: exponential_duration(repair_rng, equipment.mean_time_to_repair_s),
                horizon_ticks,
            )
        )
    if (power := group.power) is not None:
        off_rng = entity_stream(seed, "power-interruption", kind, site_id)
        on_rng = entity_stream(seed, "power-restoration", kind, site_id)
        drawn = alternating_renewal(
            lambda: exponential_duration(off_rng, power.mean_time_between_interruptions_s),
            lambda: exponential_duration(on_rng, power.mean_interruption_duration_s),
            horizon_ticks,
        )
        interruptions = ticks_of(drawn)
        depletions = battery_depletions(drawn, power.battery_autonomy_s, horizon_ticks)
        battery_status = power.battery_status
    history = SiteHistory(
        site_kind=kind,
        site_id=site_id,
        group_id=group.group_id,
        equipment_repairs=tuple(_interval(t) for t in repairs),
        power_interruptions=tuple(_interval(t) for t in interruptions),
        battery_depletions=tuple(_interval(t) for t in depletions),
    )
    changes = status_changes(
        base_status=base_status,
        repairs=repairs,
        interruptions=interruptions,
        depletions=depletions,
        battery_status=battery_status,
        horizon_ticks=horizon_ticks,
    )
    return history, changes


def generate_realization(
    scenario: EmergencyScenario,
    schedule: ExogenousSchedule,
    model: ExogenousModel,
    *,
    replication: int,
    seed: int,
) -> ExogenousRealization:
    """Generate the realization of replication ``replication`` from its seed.

    Deterministic: the same inputs always give an equal realization. In
    schedule mode the scripted changes are returned unchanged (same order),
    so Phase 1D runs reproduce exactly. In stochastic mode the changes are
    ordered by time, then scripted before generated, then by site kind and
    site id.
    """
    check_instance("generate_realization", "scenario", scenario, EmergencyScenario)
    check_instance("generate_realization", "schedule", schedule, ExogenousSchedule)
    check_instance("generate_realization", "model", model, ExogenousModel)
    check_int("generate_realization", "replication", replication, minimum=0)
    schedule.check_against(scenario)
    model.check_against(scenario, schedule)
    horizon_ticks = to_ticks(scenario.duration_s, owner="scenario", field="duration_s")
    if model.mode is ExogenousMode.SCHEDULE:
        return ExogenousRealization(
            realization_version=REALIZATION_VERSION,
            mode=ExogenousMode.SCHEDULE,
            replication=replication,
            seed=seed,
            horizon_s=scenario.duration_s,
            site_histories=(),
            site_changes=schedule.site_changes,
        )
    state = scenario.initial_state
    initial = {
        SiteKind.BASE_STATION: {s.station_id: s.status for s in state.base_stations},
        SiteKind.EDGE_SERVER: {e.server_id: e.status for e in state.edge_servers},
    }
    sites = sorted(
        ((group, site_id) for group in model.failure_groups for site_id in group.site_ids),
        key=lambda item: (_KIND_ORDER[item[0].site_kind], item[1]),
    )
    histories: list[SiteHistory] = []
    keyed: list[tuple[int, int, int, str, SiteStatusChange]] = []
    for index, change in enumerate(schedule.site_changes):
        tick = to_ticks(change.time_s, owner="schedule", field="time_s")
        keyed.append((tick, 0, index, "", change))
    for group, site_id in sites:
        history, changes = _site(
            group, site_id, initial[group.site_kind][site_id], seed, horizon_ticks
        )
        histories.append(history)
        for tick, status in changes:
            change = SiteStatusChange(
                time_s=tick / TICKS_PER_SECOND,
                site_kind=group.site_kind,
                site_id=site_id,
                status=status,
            )
            keyed.append((tick, 1, _KIND_ORDER[group.site_kind], site_id, change))
    keyed.sort(key=lambda item: item[:4])
    return ExogenousRealization(
        realization_version=REALIZATION_VERSION,
        mode=ExogenousMode.STOCHASTIC,
        replication=replication,
        seed=seed,
        horizon_s=scenario.duration_s,
        site_histories=tuple(histories),
        site_changes=tuple(item[4] for item in keyed),
    )
