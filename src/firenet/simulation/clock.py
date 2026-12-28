"""Deterministic SimPy clock.

SimPy drives simulated time. To make event order exact and reproducible:

- Time is kept in **integer ticks of 1 ms** inside SimPy, so there is no
  floating-point accumulation (``0.1 + 0.2`` style drift). Every scheduled
  time must be a non-negative multiple of 1 ms.
- All timeline items are known in advance and are executed by a single
  SimPy process in the total order ``(tick, rank, order)``. ``rank`` orders
  different kinds of work at the same instant (for example exogenous
  changes before a decision epoch); ``order`` is the declaration order.

SimPy is imported lazily so that ``import firenet`` never loads it.
Phase 1C uses one driver process; later phases may add concurrent
processes (mobility, fire spread) through the same clock.
"""

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from firenet.core import ValidationError
from firenet.core._checks import check_int, check_real

TICKS_PER_SECOND: Final = 1_000
_TICK_TOLERANCE: Final = 1e-6


def to_ticks(time_s: float, *, owner: str, field: str) -> int:
    """Convert seconds to integer 1 ms ticks, rejecting non-multiples."""
    check_real(owner, field, time_s, minimum=0.0)
    scaled = time_s * TICKS_PER_SECOND
    if not math.isfinite(scaled):
        raise ValidationError(f"{owner}.{field}: tick overflow")
    ticks = round(scaled)
    if (time_s > 0 and ticks == 0) or abs(scaled - ticks) > _TICK_TOLERANCE:
        raise ValidationError(f"{owner}.{field}: {time_s!r} s is not a multiple of 1 ms")
    return ticks


def deadline_s(start: float, delay: float) -> float:
    """Add decimal seconds without moving 0.1 + 0.2 past the 300 ms epoch."""
    result = float(Decimal(str(start)) + Decimal(str(delay)))
    check_real("deadline_s", "result", result, minimum=0.0)
    return result


def ticks_to_seconds(ticks: int) -> float:
    return ticks / TICKS_PER_SECOND


@dataclass(frozen=True, slots=True)
class TimelineItem:
    """One unit of work at an exact simulated instant."""

    tick: int
    rank: int
    order: int
    action: Callable[[float], None]


def run_timeline(items: Iterable[TimelineItem]) -> int:
    """Execute ``items`` in ``(tick, rank, order)`` order on a SimPy clock.

    Each item's ``action`` receives the exact time in seconds. Returns the
    final clock value in ticks.
    """
    import simpy  # lazy by design, see the module docstring

    pending = list(items)
    for item in pending:
        for field in ("tick", "rank", "order"):
            check_int("TimelineItem", field, getattr(item, field))
    ordered = sorted(pending, key=lambda item: (item.tick, item.rank, item.order))
    if any(item.tick < 0 for item in ordered):
        raise ValidationError("TimelineItem.tick: must be >= 0")
    environment = simpy.Environment(initial_time=0)

    def driver() -> simpy.events.ProcessGenerator:
        for item in ordered:
            yield environment.timeout(item.tick - environment.now)
            item.action(ticks_to_seconds(item.tick))

    environment.process(driver())
    environment.run()
    return int(environment.now)
