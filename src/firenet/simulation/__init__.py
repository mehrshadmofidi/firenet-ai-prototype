"""Discrete-event simulation of the emergency scenario.

Contents: a deterministic SimPy clock with integer 1 ms ticks
(:mod:`~firenet.simulation.clock`), exogenous site-status schedules
(:mod:`~firenet.simulation.exogenous`), illustrative synthetic scenarios
(:mod:`~firenet.simulation.scenarios`) and, since Phase 2B, stochastic site
failure and repair (:mod:`~firenet.simulation.failures`) drawn into
pre-generated per-replication realizations
(:mod:`~firenet.simulation.realization`). SimPy is imported lazily, only
when a timeline runs. Fire spread, backhaul, mobility and stochastic traffic
come later.

Layering rule: may import ``firenet.core`` only.
Status: Phase 2B, exogenous realizations with stochastic failure and repair.
"""

from firenet.simulation.clock import (
    TICKS_PER_SECOND,
    TimelineItem,
    run_timeline,
    ticks_to_seconds,
    to_ticks,
)
from firenet.simulation.exogenous import ExogenousSchedule, SiteKind, SiteStatusChange
from firenet.simulation.failures import (
    EquipmentFailureModel,
    FailureGroup,
    OutageInterval,
    ParameterBasis,
    PowerInterruptionModel,
    SiteHistory,
    exponential_duration,
)
from firenet.simulation.realization import (
    PROCESSES,
    REALIZATION_VERSION,
    ExogenousMode,
    ExogenousModel,
    ExogenousRealization,
    entity_stream,
    generate_realization,
)
from firenet.simulation.scenarios import (
    SYNTHETIC_WILDFIRE_ASSUMPTIONS,
    ScenarioBundle,
    flow_spec,
    synthetic_wildfire,
)

__all__ = [
    "PROCESSES",
    "REALIZATION_VERSION",
    "SYNTHETIC_WILDFIRE_ASSUMPTIONS",
    "TICKS_PER_SECOND",
    "EquipmentFailureModel",
    "ExogenousMode",
    "ExogenousModel",
    "ExogenousRealization",
    "ExogenousSchedule",
    "FailureGroup",
    "OutageInterval",
    "ParameterBasis",
    "PowerInterruptionModel",
    "ScenarioBundle",
    "SiteHistory",
    "SiteKind",
    "SiteStatusChange",
    "TimelineItem",
    "entity_stream",
    "exponential_duration",
    "flow_spec",
    "generate_realization",
    "run_timeline",
    "synthetic_wildfire",
    "ticks_to_seconds",
    "to_ticks",
]
