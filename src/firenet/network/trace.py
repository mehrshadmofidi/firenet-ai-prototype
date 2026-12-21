"""Versioned event-payload contracts and trace fingerprints.

Core ``SimulationEvent.payload`` is free-form JSON under core schema
version 1. This module fixes the payload of every event the environment
emits. Each payload carries ``"payload_version": PAYLOAD_VERSION``, so
payload contracts can evolve without changing the core envelope
encoding. A change to keys, meanings or units below must bump
``PAYLOAD_VERSION``.

Payload version 1 (all keys required, no extras):

==================== ===========================================================
kind                 keys besides ``payload_version``
==================== ===========================================================
scenario_started     scenario_id, scenario_fingerprint, schedule_fingerprint,
                     config_fingerprint, config, seed, policy
scenario_ended       epochs, decisions
site_status_changed  site_kind, previous_status, status, released_flow_ids
incident_detected    reported_start_s, measured_at_s
observation_emitted  epoch, observation (core envelope of ``Observation``)
action_requested     epoch, action (core envelope of a network action)
action_applied       epoch, origin ("policy" | "expiry"), action, changed,
                     expires_at_s (float or null)
action_rejected      epoch, action, reason
==================== ===========================================================

``flow_started`` and ``flow_ended`` are not emitted in payload version 1.
A hold expiry is recorded as ``action_applied`` with origin ``"expiry"``
and a ``ReleaseFlowPriority`` action, because core schema version 1 has no
dedicated event kind for it (a proposed future core change; see
``docs/simulation_model.md``).
"""

import hashlib
import re
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Final, cast

from firenet.core import (
    ACTION_TYPES,
    MAX_SEED,
    EventKind,
    JSONObject,
    NetworkAction,
    Observation,
    PrioritizeFlow,
    ReleaseFlowPriority,
    SerializationError,
    SimulationEvent,
    SiteStatus,
    ValidationError,
    dumps,
    fingerprint,
    from_envelope,
    from_json_dict,
    to_envelope,
)
from firenet.core._checks import check_identifier
from firenet.core.serialization import normalize_json
from firenet.network.executor import RejectionReason
from firenet.simulation.clock import deadline_s

PAYLOAD_VERSION: Final = 1


class ActionOrigin(StrEnum):
    POLICY = "policy"
    EXPIRY = "expiry"


_SITE_KINDS: Final = frozenset({"base_station", "edge_server"})

# Expected keys and JSON types for each kind, payload version 1.
_SCHEMAS: Final[Mapping[EventKind, Mapping[str, tuple[type, ...]]]] = {
    EventKind.SCENARIO_STARTED: {
        "scenario_id": (str,),
        "scenario_fingerprint": (str,),
        "schedule_fingerprint": (str,),
        "config_fingerprint": (str,),
        "config": (dict,),
        "seed": (int,),
        "policy": (str,),
    },
    EventKind.SCENARIO_ENDED: {"epochs": (int,), "decisions": (int,)},
    EventKind.SITE_STATUS_CHANGED: {
        "site_kind": (str,),
        "previous_status": (str,),
        "status": (str,),
        "released_flow_ids": (list,),
    },
    EventKind.INCIDENT_DETECTED: {"reported_start_s": (float,), "measured_at_s": (float,)},
    EventKind.OBSERVATION_EMITTED: {"epoch": (int,), "observation": (dict,)},
    EventKind.ACTION_REQUESTED: {"epoch": (int,), "action": (dict,)},
    EventKind.ACTION_APPLIED: {
        "epoch": (int,),
        "origin": (str,),
        "action": (dict,),
        "changed": (bool,),
        "expires_at_s": (float, type(None)),
    },
    EventKind.ACTION_REJECTED: {"epoch": (int,), "action": (dict,), "reason": (str,)},
}


def payload(**fields: object) -> JSONObject:
    """A JSON payload with the current ``payload_version``."""
    # A mapping always normalizes to a dict.
    return cast(JSONObject, normalize_json({"payload_version": PAYLOAD_VERSION, **fields}))


def _check_enum(enum_cls: type[StrEnum], value: object, where: str) -> None:
    if type(value) is not str or value not in {member.value for member in enum_cls}:
        raise SerializationError(f"{where}: {value!r} is not a valid {enum_cls.__name__}")


def action_payload(action: NetworkAction) -> JSONObject:
    return to_envelope(action)


def observation_payload(observation: Observation) -> JSONObject:
    return to_envelope(observation)


def validate_payload(event: SimulationEvent) -> None:
    """Check ``event.payload`` against payload version 1.

    Raises :class:`~firenet.core.SerializationError` on any mismatch.
    Embedded envelopes are fully decoded, which re-checks their invariants.
    """
    try:
        _validate(event)
    except SerializationError:
        raise
    except ValidationError as exc:
        raise SerializationError(str(exc)) from exc


def _validate(event: SimulationEvent) -> None:
    data = normalize_json(event.payload)
    if not isinstance(data, dict):  # pragma: no cover - core guarantees a mapping
        raise SerializationError("payload: expected an object")
    schema = _SCHEMAS.get(event.kind)
    if schema is None:
        raise SerializationError(f"{event.kind}: not emitted in payload version {PAYLOAD_VERSION}")
    if data.get("payload_version") != PAYLOAD_VERSION or type(data["payload_version"]) is not int:
        raise SerializationError(f"{event.kind}: unsupported payload_version")
    expected = {"payload_version", *schema}
    if set(data) != expected:
        raise SerializationError(
            f"{event.kind}: keys {sorted(data)} differ from expected {sorted(expected)}"
        )
    for key, types in schema.items():
        value = data[key]
        if type(value) not in types:
            raise SerializationError(f"{event.kind}.{key}: unexpected type {type(value).__name__}")

    for key in ("epoch", "epochs", "decisions", "seed"):
        if key in data and cast(int, data[key]) < 0:
            raise SerializationError(f"{key}: negative count")
    if event.kind is EventKind.SCENARIO_STARTED:
        # Imported here because the environment uses the payload builders.
        from firenet.network.environment import EnvironmentConfig

        for key in ("scenario_id", "policy"):
            check_identifier("trace", key, data[key])
        for key in ("scenario_fingerprint", "schedule_fingerprint", "config_fingerprint"):
            if not re.fullmatch("sha256:[0-9a-f]{64}", cast(str, data[key])):
                raise SerializationError(f"{key}: invalid fingerprint")
        config = from_json_dict(EnvironmentConfig, data["config"])
        if fingerprint(config) != data["config_fingerprint"] or cast(int, data["seed"]) > MAX_SEED:
            raise SerializationError("invalid config fingerprint or seed")
    if event.kind is EventKind.SCENARIO_ENDED and cast(int, data["decisions"]) > cast(
        int, data["epochs"]
    ):
        raise SerializationError("more decisions than epochs")
    if event.kind is EventKind.INCIDENT_DETECTED and (
        not 0
        <= cast(float, data["reported_start_s"])
        <= cast(float, data["measured_at_s"])
        <= event.time_s
    ):
        raise SerializationError("invalid incident timing")
    if "action" in data:
        action = cast(NetworkAction, from_envelope(data["action"], *ACTION_TYPES))
        if event.entity_id != action.flow_id:
            raise SerializationError("action target mismatch")
        if event.kind is EventKind.ACTION_APPLIED:
            if data["origin"] == "expiry" and not isinstance(action, ReleaseFlowPriority):
                raise SerializationError("only a release can expire")
            expiry = cast(float | None, data["expires_at_s"])
            if isinstance(action, PrioritizeFlow):
                if expiry != deadline_s(event.time_s, action.duration_s):
                    raise SerializationError("invalid hold expiry")
            elif expiry is not None:
                raise SerializationError("unexpected hold expiry")
    if (
        event.kind is EventKind.OBSERVATION_EMITTED
        and from_envelope(data["observation"], Observation).time_s != event.time_s
    ):
        raise SerializationError("observation time mismatch")
    if event.kind is EventKind.ACTION_APPLIED:
        _check_enum(ActionOrigin, data["origin"], f"{event.kind}.origin")
    if event.kind is EventKind.ACTION_REJECTED:
        _check_enum(RejectionReason, data["reason"], f"{event.kind}.reason")
    if event.kind is EventKind.SITE_STATUS_CHANGED:
        if data["site_kind"] not in _SITE_KINDS:
            raise SerializationError(f"{event.kind}.site_kind: {data['site_kind']!r}")
        _check_enum(SiteStatus, data["previous_status"], f"{event.kind}.previous_status")
        _check_enum(SiteStatus, data["status"], f"{event.kind}.status")
        released = data["released_flow_ids"]
        if not isinstance(released, list) or any(type(item) is not str for item in released):
            raise SerializationError(f"{event.kind}.released_flow_ids: expected strings")
        for identifier in released:
            check_identifier("trace", "released_flow_ids", identifier)
        if len(set(released)) != len(released) or (
            released and (data["site_kind"] != "edge_server" or data["status"] != "failed")
        ):
            raise SerializationError("invalid edge releases")


def trace_fingerprint(events: Sequence[SimulationEvent]) -> str:
    """``"sha256:"`` digest of the canonical event texts joined by newlines."""
    text = "\n".join(dumps(event) for event in events)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
