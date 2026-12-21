"""Simulation events: the records that make up a run trace.

A trace is a sequence of events with consecutive ``sequence`` numbers
starting at 0 and non-decreasing ``time_s``. ``payload`` holds
event-specific JSON data. Its per-kind contents are defined by the emitting
layer and versioned by a ``payload_version`` key inside the payload
(``firenet.network.trace``); ``SCHEMA_VERSION`` versions this envelope.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType

from firenet.core._checks import (
    check_instance,
    check_int,
    check_optional_identifier,
    check_real,
    fail,
)
from firenet.core.serialization import EventPayload, JSONValue, normalize_json


def _freeze(value: JSONValue) -> object:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


class EventKind(StrEnum):
    SCENARIO_STARTED = "scenario_started"
    SCENARIO_ENDED = "scenario_ended"
    INCIDENT_DETECTED = "incident_detected"
    SITE_STATUS_CHANGED = "site_status_changed"
    FLOW_STARTED = "flow_started"
    FLOW_ENDED = "flow_ended"
    OBSERVATION_EMITTED = "observation_emitted"
    ACTION_REQUESTED = "action_requested"
    ACTION_APPLIED = "action_applied"
    ACTION_REJECTED = "action_rejected"


@dataclass(frozen=True, slots=True, kw_only=True)
class SimulationEvent:
    """One trace record.

    ``payload`` is validated and copied at construction; treat it as
    read-only.
    """

    sequence: int
    time_s: float
    kind: EventKind
    entity_id: str | None
    payload: EventPayload = field(compare=False)
    # JSON distinguishes true, 1 and 1.0 even though Python containers equate them.
    _payload_json: str = field(init=False, repr=False)

    def __post_init__(self) -> None:
        owner = "SimulationEvent"
        check_int(owner, "sequence", self.sequence, minimum=0)
        check_real(owner, "time_s", self.time_s, minimum=0.0)
        check_instance(owner, "kind", self.kind, EventKind)
        check_optional_identifier(owner, "entity_id", self.entity_id)
        if not isinstance(self.payload, Mapping):
            raise fail(owner, "payload", "expected a JSON object")
        data = normalize_json(self.payload, "payload")
        object.__setattr__(
            self, "_payload_json", json.dumps(data, sort_keys=True, ensure_ascii=False)
        )
        object.__setattr__(self, "payload", _freeze(data))


def check_event_order(events: Sequence[SimulationEvent]) -> None:
    """Check trace ordering: sequence 0, 1, 2, ... and non-decreasing time."""
    previous_time = 0.0
    for index, event in enumerate(events):
        if event.sequence != index:
            raise fail("trace", f"[{index}].sequence", f"expected {index}, got {event.sequence}")
        if event.time_s < previous_time:
            raise fail("trace", f"[{index}].time_s", "goes backwards in time")
        previous_time = event.time_s
