"""Stochastic site failure and repair (Phase 2B): an alternating renewal model.

EVERY PARAMETER OF THIS MODEL IS ILLUSTRATIVE (``ParameterBasis``). No value
is calibrated against real infrastructure. See ``docs/simulation_model.md``
section 9 for the definitions, and ``docs/literature/source_register.md``
for the status of every source.

Per site there are two **independent** processes, both optional:

1. **Equipment.** An alternating renewal process. Up times are
   ``Exp(mean_time_to_failure_s)`` and repair times
   ``Exp(mean_time_to_repair_s)``, all mutually independent. The process
   starts "as new" (up) at t = 0 and runs in calendar time, whatever the
   site's power state.
2. **Grid power.** An alternating renewal process of grid-on times
   ``Exp(mean_time_between_interruptions_s)`` and interruption durations
   ``Exp(mean_interruption_duration_s)``, starting with the grid on. During
   an interruption the site runs on a battery with a fixed autonomy ``A``:
   it is depleted from ``start + A`` until the grid returns. The battery is
   assumed fully recharged when the grid returns.

A site's status at time t (half-open intervals ``[start, end)``):

- ``FAILED`` while its equipment is under repair **or** its battery is
  depleted (competing causes: it returns to service only when neither holds);
- else retain the initial status or degrade it according to ``battery_status`` during
  an interruption (``DEGRADED`` models a power-saving mode; ``OPERATIONAL`` has no effect);
- else its initial status from the scenario.

Interval boundaries are drawn in continuous time and then rounded **up** to
the 1 ms tick grid (``ceil``), so every boundary is strictly after t = 0 and
boundaries keep their order. A boundary after the horizon is censored and
recorded as ``None``.
"""

import math
import random
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Context, Decimal
from enum import StrEnum
from typing import Final

from firenet.core import SiteStatus, ValidationError
from firenet.core._checks import (  # internal helpers shared within firenet
    check_identifier,
    check_instance,
    check_optional_real,
    check_real,
    check_tuple_of,
)
from firenet.simulation.clock import TICKS_PER_SECOND
from firenet.simulation.exogenous import SiteKind

#: Upper bound on the intervals one process may generate in one realization.
#: A guard against configurations whose mean times are tiny relative to the
#: horizon (an accidental unit error), not a modelling parameter.
MAX_INTERVALS_PER_PROCESS: Final = 100_000


class ParameterBasis(StrEnum):
    """Evidential basis of a parameter set. Only illustrative values exist so far.

    Further values (literature-transferred, calibrated) are added only together
    with verified sources (``docs/literature/source_register.md``).
    """

    ILLUSTRATIVE = "illustrative"


def exponential_duration(rng: random.Random, mean_s: float) -> float:
    """One ``Exp(1/mean_s)`` draw by inversion, from exactly one ``random()`` call.

    ``-mean * ln(1 - U)`` with ``U`` in ``[0, 1)``. Inversion, rather than
    ``random.expovariate``, keeps one uniform per duration (so changing a
    mean rescales the same draw, which preserves common random numbers in
    sensitivity analyses) and relies only on ``random()``, whose sequence
    Python keeps stable.
    """
    check_real("exponential_duration", "mean_s", mean_s, minimum=0.0, exclusive_minimum=True)
    return -mean_s * math.log(1.0 - rng.random())


def to_tick_ceil(time_s: Decimal | float) -> int:
    """Round a generated boundary up, reserving tick zero for the initial state."""
    seconds = time_s if isinstance(time_s, Decimal) else Decimal(str(time_s))
    return max(1, math.ceil(Context(prec=40).multiply(seconds, TICKS_PER_SECOND)))


@dataclass(frozen=True, slots=True, kw_only=True)
class EquipmentFailureModel:
    """Exponential up and repair times of an alternating renewal process."""

    mean_time_to_failure_s: float
    mean_time_to_repair_s: float
    basis: ParameterBasis

    def __post_init__(self) -> None:
        owner = "EquipmentFailureModel"
        for field in ("mean_time_to_failure_s", "mean_time_to_repair_s"):
            check_real(owner, field, getattr(self, field), minimum=0.0, exclusive_minimum=True)
        check_instance(owner, "basis", self.basis, ParameterBasis)


@dataclass(frozen=True, slots=True, kw_only=True)
class PowerInterruptionModel:
    """Exponential grid-on and interruption times, with a fixed battery autonomy."""

    mean_time_between_interruptions_s: float
    mean_interruption_duration_s: float
    battery_autonomy_s: float
    battery_status: SiteStatus
    basis: ParameterBasis

    def __post_init__(self) -> None:
        owner = "PowerInterruptionModel"
        for field in ("mean_time_between_interruptions_s", "mean_interruption_duration_s"):
            check_real(owner, field, getattr(self, field), minimum=0.0, exclusive_minimum=True)
        check_real(owner, "battery_autonomy_s", self.battery_autonomy_s, minimum=0.0)
        check_instance(owner, "battery_status", self.battery_status, SiteStatus)
        if self.battery_status is SiteStatus.FAILED:
            raise ValidationError(
                f"{owner}.battery_status: must be operational or degraded; "
                "a failed site is modelled by battery depletion"
            )
        check_instance(owner, "basis", self.basis, ParameterBasis)


@dataclass(frozen=True, slots=True, kw_only=True)
class FailureGroup:
    """Sites of one kind that share failure and repair parameters."""

    group_id: str
    site_kind: SiteKind
    site_ids: tuple[str, ...]
    equipment: EquipmentFailureModel | None
    power: PowerInterruptionModel | None

    def __post_init__(self) -> None:
        owner = "FailureGroup"
        check_identifier(owner, "group_id", self.group_id)
        check_instance(owner, "site_kind", self.site_kind, SiteKind)
        check_tuple_of(owner, "site_ids", self.site_ids, str)
        if not self.site_ids:
            raise ValidationError(f"{owner}.site_ids: at least one site is required")
        for site_id in self.site_ids:
            check_identifier(owner, "site_ids[]", site_id)
        if len(set(self.site_ids)) != len(self.site_ids):
            raise ValidationError(f"{owner}.site_ids: duplicate site id")
        if self.equipment is not None:
            check_instance(owner, "equipment", self.equipment, EquipmentFailureModel)
        if self.power is not None:
            check_instance(owner, "power", self.power, PowerInterruptionModel)
        if self.equipment is None and self.power is None:
            raise ValidationError(
                f"{owner}: enable equipment failures, power interruptions or both"
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class OutageInterval:
    """``[start_s, end_s)`` on the 1 ms grid.

    ``end_s`` is ``None`` when the interval continues past the horizon.
    """

    start_s: float
    end_s: float | None

    def __post_init__(self) -> None:
        owner = "OutageInterval"
        check_real(owner, "start_s", self.start_s, minimum=0.0)
        check_optional_real(owner, "end_s", self.end_s, minimum=self.start_s)


@dataclass(frozen=True, slots=True, kw_only=True)
class SiteHistory:
    """The realized elementary intervals of one site (the cause record)."""

    site_kind: SiteKind
    site_id: str
    group_id: str
    equipment_repairs: tuple[OutageInterval, ...]
    power_interruptions: tuple[OutageInterval, ...]
    battery_depletions: tuple[OutageInterval, ...]

    def __post_init__(self) -> None:
        owner = "SiteHistory"
        check_instance(owner, "site_kind", self.site_kind, SiteKind)
        check_identifier(owner, "site_id", self.site_id)
        check_identifier(owner, "group_id", self.group_id)
        for field in ("equipment_repairs", "power_interruptions", "battery_depletions"):
            check_tuple_of(owner, field, getattr(self, field), OutageInterval)


# -- generation ---------------------------------------------------------------

type TickInterval = tuple[int, int | None]


@dataclass(frozen=True, slots=True)
class DrawnInterval:
    """A down interval in continuous time (``start_s``) and on the tick grid."""

    start_s: Decimal | float
    start: int
    end: int | None  # None: still down at the horizon


def alternating_renewal(
    up: Callable[[], float], down: Callable[[], float], horizon_ticks: int
) -> list[DrawnInterval]:
    """Down intervals of an alternating renewal process that starts up at t = 0.

    ``up`` and ``down`` each return one continuous duration in seconds. The
    process stops at the first boundary after the horizon; a down interval
    that ends after the horizon is censored (end ``None``). Draw order is
    fixed: up, down, up, down, ...; each callable is backed by its own stream.
    """
    intervals: list[DrawnInterval] = []
    time_s = Decimal(0)
    context = Context(prec=40)
    horizon = context.divide(Decimal(horizon_ticks), TICKS_PER_SECOND)
    while True:
        # Sum decimal seconds before rounding, as in clock.deadline_s.
        start_s = context.add(time_s, Decimal(str(up())))
        if start_s > horizon:
            return intervals
        if len(intervals) >= MAX_INTERVALS_PER_PROCESS:
            raise ValidationError(
                f"failure model: more than {MAX_INTERVALS_PER_PROCESS} intervals in one "
                "realization; check the mean times against the horizon"
            )
        start = to_tick_ceil(start_s)
        time_s = context.add(start_s, Decimal(str(down())))
        end = None if time_s > horizon else to_tick_ceil(time_s)
        intervals.append(DrawnInterval(start_s, start, end))
        if end is None:
            return intervals


def ticks_of(intervals: list[DrawnInterval]) -> list[TickInterval]:
    return [(i.start, i.end) for i in intervals]


def battery_depletions(
    interruptions: list[DrawnInterval], autonomy_s: float, horizon_ticks: int
) -> list[TickInterval]:
    """Depleted sub-intervals ``[start + A, end)`` of every interruption longer than ``A``.

    ``start + A`` is computed in continuous time and then rounded up, like
    every other boundary.
    """
    depletions: list[TickInterval] = []
    context = Context(prec=40)
    autonomy = Decimal(str(autonomy_s))
    for interruption in interruptions:
        depleted = to_tick_ceil(context.add(Decimal(str(interruption.start_s)), autonomy))
        if depleted > horizon_ticks:
            continue
        if interruption.end is None or depleted < interruption.end:
            depletions.append((depleted, interruption.end))
    return depletions


def status_changes(
    *,
    base_status: SiteStatus,
    repairs: list[TickInterval],
    interruptions: list[TickInterval],
    depletions: list[TickInterval],
    battery_status: SiteStatus,
    horizon_ticks: int,
) -> list[tuple[int, SiteStatus]]:
    """The status timeline as ``(tick, new status)`` changes, emitted only on a real change.

    A sweep over interval boundaries: at each boundary tick the number of
    active repair, depletion and interruption intervals is updated and the
    status rule from the module docstring is applied.
    """
    if base_status is SiteStatus.FAILED:
        raise ValidationError("status_changes: a site that starts failed has no failure process")
    deltas: dict[int, list[int]] = {}
    for slot, intervals in enumerate((repairs, depletions, interruptions)):
        for start, end in intervals:
            if start > horizon_ticks:
                raise ValidationError("status_changes: interval starts after the horizon")
            deltas.setdefault(start, [0, 0, 0])[slot] += 1
            if end is not None and end <= horizon_ticks:
                deltas.setdefault(end, [0, 0, 0])[slot] -= 1
    active = [0, 0, 0]
    changes: list[tuple[int, SiteStatus]] = []
    current: SiteStatus = base_status
    for tick in sorted(deltas):
        active = [a + d for a, d in zip(active, deltas[tick], strict=True)]
        status: SiteStatus
        if active[0] or active[1]:
            status = SiteStatus.FAILED
        elif active[2] and battery_status is SiteStatus.DEGRADED:
            status = SiteStatus.DEGRADED
        else:
            status = base_status
        if status is not current:
            changes.append((tick, status))
            current = status
    return changes
