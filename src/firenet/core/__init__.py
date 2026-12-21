"""Core domain model shared by every layer.

Immutable, validated, standard-library dataclasses for:

- ground truth (:mod:`~firenet.core.state`): base stations, edge servers,
  traffic flows and the network state, which only the simulator and
  network environment may read;
- what a policy may see (:mod:`~firenet.core.observation`), kept separate
  from ground truth to prevent information leakage;
- scenarios, network actions, simulation events, reproducible random
  streams, and a versioned JSON serialization contract.

Units are encoded in field names (``_s``, ``_ms``, ``_m``, ``_mbps``,
``_ratio``). The full contract is in ``docs/core_domain.md``.

Layering rule: ``core`` imports nothing from other ``firenet`` subpackages.
Status: Phase 1B, domain model implemented; no simulation logic.
"""

from firenet.core.actions import (
    ACTION_TYPES,
    AssignEdgeServer,
    NetworkAction,
    PrioritizeFlow,
    ReleaseFlowPriority,
    check_action_references,
)
from firenet.core.enums import Priority, SiteStatus, TrafficClass
from firenet.core.errors import SerializationError, ValidationError
from firenet.core.events import EventKind, SimulationEvent, check_event_order
from firenet.core.geometry import Area, IncidentZone, Position
from firenet.core.observation import (
    Observation,
    ObservedEdgeServer,
    ObservedFlow,
    ObservedStation,
)
from firenet.core.policy import Policy
from firenet.core.rng import MAX_SEED, RandomStreams, derive_seed
from firenet.core.scenario import EmergencyScenario
from firenet.core.serialization import (
    SCHEMA_VERSION,
    JSONObject,
    JSONValue,
    dumps,
    fingerprint,
    from_envelope,
    from_json_dict,
    loads,
    to_envelope,
    to_json_dict,
)
from firenet.core.state import BaseStation, EdgeServer, NetworkState, TrafficFlow

__all__ = [
    "ACTION_TYPES",
    "MAX_SEED",
    "SCHEMA_VERSION",
    "Area",
    "AssignEdgeServer",
    "BaseStation",
    "EdgeServer",
    "EmergencyScenario",
    "EventKind",
    "IncidentZone",
    "JSONObject",
    "JSONValue",
    "NetworkAction",
    "NetworkState",
    "Observation",
    "ObservedEdgeServer",
    "ObservedFlow",
    "ObservedStation",
    "Policy",
    "Position",
    "PrioritizeFlow",
    "Priority",
    "RandomStreams",
    "ReleaseFlowPriority",
    "SerializationError",
    "SimulationEvent",
    "SiteStatus",
    "TrafficClass",
    "TrafficFlow",
    "ValidationError",
    "check_action_references",
    "check_event_order",
    "derive_seed",
    "dumps",
    "fingerprint",
    "from_envelope",
    "from_json_dict",
    "loads",
    "to_envelope",
    "to_json_dict",
]
