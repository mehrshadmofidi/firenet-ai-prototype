"""Discrete-event simulation of the emergency scenario.

Contents (Phase 1C): a deterministic SimPy clock with integer 1 ms ticks
(:mod:`~firenet.simulation.clock`), exogenous site-status schedules
(:mod:`~firenet.simulation.exogenous`) and illustrative synthetic scenarios
(:mod:`~firenet.simulation.scenarios`). SimPy is imported lazily, only when
a timeline runs. Fire spread, mobility and stochastic traffic come later.

Layering rule: may import ``firenet.core`` only.
Status: Phase 1C, minimal clock, exogenous schedule and synthetic scenarios.
"""

from firenet.simulation.clock import (
    TICKS_PER_SECOND,
    TimelineItem,
    run_timeline,
    ticks_to_seconds,
    to_ticks,
)
from firenet.simulation.exogenous import ExogenousSchedule, SiteKind, SiteStatusChange
from firenet.simulation.scenarios import (
    SYNTHETIC_WILDFIRE_ASSUMPTIONS,
    ScenarioBundle,
    flow_spec,
    synthetic_wildfire,
)

__all__ = [
    "SYNTHETIC_WILDFIRE_ASSUMPTIONS",
    "TICKS_PER_SECOND",
    "ExogenousSchedule",
    "ScenarioBundle",
    "SiteKind",
    "SiteStatusChange",
    "TimelineItem",
    "flow_spec",
    "run_timeline",
    "synthetic_wildfire",
    "ticks_to_seconds",
    "to_ticks",
]
