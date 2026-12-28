"""Versioned event-payload contracts."""

import unittest
from typing import Any

from firenet.core import (
    EventKind,
    PrioritizeFlow,
    Priority,
    ReleaseFlowPriority,
    SerializationError,
    SimulationEvent,
    SiteStatus,
    fingerprint,
    to_json_dict,
)
from firenet.network import PAYLOAD_VERSION, ActionOrigin, RejectionReason, validate_payload
from firenet.network.trace import action_payload, observation_payload, payload, trace_fingerprint
from tests import core_fixtures as fx
from tests import sim_fixtures as sf

ACTION = action_payload(PrioritizeFlow(flow_id="f", priority=Priority.HIGH, duration_s=5.0))


def event(kind: EventKind, **fields: object) -> SimulationEvent:
    return SimulationEvent(
        sequence=0, time_s=120.0, kind=kind, entity_id="f", payload=payload(**fields)
    )


VALID: dict[EventKind, dict[str, Any]] = {
    EventKind.SCENARIO_STARTED: dict(
        scenario_id="s",
        scenario_fingerprint="sha256:" + "a" * 64,
        schedule_fingerprint="sha256:" + "b" * 64,
        config_fingerprint=fingerprint(sf.env_config()),
        config=to_json_dict(sf.env_config()),
        seed=3,
        policy="p",
    ),
    EventKind.SCENARIO_ENDED: dict(epochs=2, decisions=1),
    EventKind.SITE_STATUS_CHANGED: dict(
        site_kind="edge_server",
        previous_status=SiteStatus.OPERATIONAL,
        status=SiteStatus.FAILED,
        released_flow_ids=["f"],
    ),
    EventKind.INCIDENT_DETECTED: dict(reported_start_s=20.0, measured_at_s=30.0),
    EventKind.OBSERVATION_EMITTED: dict(epoch=1, observation=observation_payload(fx.observation())),
    EventKind.ACTION_REQUESTED: dict(epoch=1, action=ACTION),
    EventKind.ACTION_APPLIED: dict(
        epoch=1,
        origin=ActionOrigin.EXPIRY,
        action=action_payload(ReleaseFlowPriority(flow_id="f")),
        changed=True,
        expires_at_s=None,
    ),
    EventKind.ACTION_REJECTED: dict(epoch=1, action=ACTION, reason=RejectionReason.UNKNOWN_FLOW),
}


class PayloadContractTest(unittest.TestCase):
    def test_every_valid_payload_passes(self) -> None:
        for kind, fields in VALID.items():
            with self.subTest(kind=kind):
                record = event(kind, **fields)
                self.assertEqual(record.payload["payload_version"], PAYLOAD_VERSION)
                validate_payload(record)

    def test_rejects_shape_errors(self) -> None:
        base = VALID[EventKind.ACTION_REJECTED]
        bad_events = [
            event(EventKind.ACTION_REJECTED, **{k: v for k, v in base.items() if k != "reason"}),
            event(EventKind.ACTION_REJECTED, **base, extra=1),
            event(EventKind.ACTION_REJECTED, **{**base, "reason": "because"}),
            event(EventKind.ACTION_REJECTED, **{**base, "epoch": 1.0}),
            event(EventKind.ACTION_REJECTED, **{**base, "action": {"schema_version": 1}}),
            event(
                EventKind.ACTION_APPLIED, **{**VALID[EventKind.ACTION_APPLIED], "origin": "magic"}
            ),
            event(
                EventKind.SITE_STATUS_CHANGED,
                **{**VALID[EventKind.SITE_STATUS_CHANGED], "status": "on_fire"},
            ),
            event(
                EventKind.SITE_STATUS_CHANGED,
                **{**VALID[EventKind.SITE_STATUS_CHANGED], "site_kind": "tower"},
            ),
            event(
                EventKind.SITE_STATUS_CHANGED,
                **{**VALID[EventKind.SITE_STATUS_CHANGED], "released_flow_ids": [1]},
            ),
            event(EventKind.OBSERVATION_EMITTED, epoch=1, observation=ACTION),
            event(EventKind.FLOW_STARTED),
            event(EventKind.SCENARIO_ENDED, epochs=1, decisions=2),
            event(EventKind.SCENARIO_ENDED, epochs=-1, decisions=0),
            event(EventKind.INCIDENT_DETECTED, reported_start_s=12.0, measured_at_s=10.0),
            event(
                EventKind.SCENARIO_STARTED, **{**VALID[EventKind.SCENARIO_STARTED], "config": {}}
            ),
            event(
                EventKind.SCENARIO_STARTED,
                **{**VALID[EventKind.SCENARIO_STARTED], "config_fingerprint": "sha256:" + "0" * 64},
            ),
            event(
                EventKind.ACTION_APPLIED, **{**VALID[EventKind.ACTION_APPLIED], "action": ACTION}
            ),
            event(
                EventKind.ACTION_APPLIED,
                **{**VALID[EventKind.ACTION_APPLIED], "expires_at_s": 20.0},
            ),
            SimulationEvent(
                sequence=0,
                time_s=0.0,
                kind=EventKind.SCENARIO_ENDED,
                entity_id=None,
                payload={"payload_version": 2, "epochs": 1, "decisions": 0},
            ),
        ]
        for index, bad in enumerate(bad_events):
            with self.subTest(case=index), self.assertRaises(SerializationError):
                validate_payload(bad)

    def test_trace_fingerprint_is_order_sensitive(self) -> None:
        a = event(EventKind.SCENARIO_ENDED, epochs=1, decisions=0)
        b = event(EventKind.SCENARIO_ENDED, epochs=2, decisions=0)
        self.assertEqual(trace_fingerprint([a, b]), trace_fingerprint([a, b]))
        self.assertNotEqual(trace_fingerprint([a, b]), trace_fingerprint([b, a]))
        self.assertTrue(trace_fingerprint([]).startswith("sha256:"))


if __name__ == "__main__":
    unittest.main()
