"""Network environment: the system under control.

Contents (Phase 1C):

- :mod:`~firenet.network.model`: a pure, analytic, quasi-static network
  model (attachment, strict-priority max-min allocation, M/M/1
  preemptive-priority latency, fluid overflow loss) that also classifies
  each flow as served, blocked or disconnected (Phase 1D).
- :mod:`~firenet.network.observation_model`: delayed, noisy, partially
  missing observations drawn from a named RNG stream.
- :mod:`~firenet.network.executor`: validation and control-state effects
  of network actions.
- :mod:`~firenet.network.trace`: versioned event-payload contracts.
- :mod:`~firenet.network.environment`: the SimPy-driven closed-loop
  episode (``run_episode``).

All parameters are explicit and have no defaults; see
``docs/simulation_model.md``. SimPy is loaded only when an episode runs.

Layering rule: may import ``firenet.core`` and ``firenet.simulation``.
Status: Phase 1C, minimal headless environment; illustrative, not calibrated.
"""

from firenet.network.environment import EnvironmentConfig, EpisodeResult, run_episode
from firenet.network.executor import (
    ActionExecutor,
    ActionOutcome,
    PriorityHold,
    RejectionReason,
)
from firenet.network.model import (
    FlowService,
    NetworkModelParameters,
    NetworkSnapshot,
    allocate_station,
    evaluate_network,
    max_min_fair_share,
    station_sojourn_ms,
)
from firenet.network.observation_model import (
    OBSERVATION_STREAM,
    ObservationModel,
    ObservationModelParameters,
    draws_per_observation,
)
from firenet.network.trace import (
    PAYLOAD_VERSION,
    ActionOrigin,
    trace_fingerprint,
    validate_payload,
)

__all__ = [
    "OBSERVATION_STREAM",
    "PAYLOAD_VERSION",
    "ActionExecutor",
    "ActionOrigin",
    "ActionOutcome",
    "EnvironmentConfig",
    "EpisodeResult",
    "FlowService",
    "NetworkModelParameters",
    "NetworkSnapshot",
    "ObservationModel",
    "ObservationModelParameters",
    "PriorityHold",
    "RejectionReason",
    "allocate_station",
    "draws_per_observation",
    "evaluate_network",
    "max_min_fair_share",
    "run_episode",
    "station_sojourn_ms",
    "trace_fingerprint",
    "validate_payload",
]
