"""Serialization contract: round trips, canonical form and strict decoding."""

import json
import unittest

from firenet.core import (
    ACTION_TYPES,
    SCHEMA_VERSION,
    AssignEdgeServer,
    EmergencyScenario,
    EventKind,
    NetworkState,
    Observation,
    Position,
    PrioritizeFlow,
    Priority,
    ReleaseFlowPriority,
    SerializationError,
    SimulationEvent,
    TrafficFlow,
    ValidationError,
    dumps,
    fingerprint,
    from_envelope,
    from_json_dict,
    loads,
    to_envelope,
    to_json_dict,
)
from tests import core_fixtures as fx


def sample_objects() -> list[object]:
    return [
        fx.scenario(),
        fx.observation(),
        fx.observation(incident=None, estimated_population_at_risk=None),
        PrioritizeFlow(flow_id="f1", priority=Priority.MISSION_CRITICAL, duration_s=30.0),
        ReleaseFlowPriority(flow_id="f1"),
        AssignEdgeServer(flow_id="f1", server_id="edge-1"),
        SimulationEvent(
            sequence=3,
            time_s=12.5,
            kind=EventKind.ACTION_APPLIED,
            entity_id=None,
            payload={"action": to_envelope(ReleaseFlowPriority(flow_id="f1")), "n": [1, 2.5]},
        ),
    ]


class RoundTripTest(unittest.TestCase):
    def test_dumps_loads_round_trip(self) -> None:
        for obj in sample_objects():
            with self.subTest(type=type(obj).__name__):
                self.assertEqual(loads(dumps(obj), type(obj)), obj)

    def test_dict_round_trip(self) -> None:
        for obj in sample_objects():
            with self.subTest(type=type(obj).__name__):
                self.assertEqual(from_json_dict(type(obj), to_json_dict(obj)), obj)

    def test_action_dispatch_by_type_name(self) -> None:
        actions = [obj for obj in sample_objects() if isinstance(obj, ACTION_TYPES)]
        self.assertEqual({type(action) for action in actions}, set(ACTION_TYPES))
        for action in actions:
            with self.subTest(type=type(action).__name__):
                decoded = from_envelope(json.loads(dumps(action)), *ACTION_TYPES)
                self.assertEqual(decoded, action)

    def test_enum_encodings(self) -> None:
        data = to_json_dict(fx.served_flow())
        self.assertEqual(data["priority"], 2)
        self.assertEqual(data["traffic_class"], "responder_video")


class CanonicalFormTest(unittest.TestCase):
    def test_pinned_canonical_text(self) -> None:
        self.assertEqual(
            dumps(Position(x_m=1.5, y_m=0)),
            '{"data":{"x_m":1.5,"y_m":0.0},"schema_version":1,"type":"Position"}',
        )
        self.assertEqual(
            fingerprint(Position(x_m=1.5, y_m=0)),
            "sha256:789108acc1132ca280d4208e30b8211a95041621df5d2a81df1ec889fcfd8a56",
        )

    def test_equal_objects_have_equal_fingerprints(self) -> None:
        self.assertEqual(fingerprint(fx.scenario()), fingerprint(fx.scenario()))
        self.assertEqual(fingerprint(Position(x_m=1, y_m=0)), fingerprint(Position(x_m=1.0, y_m=0)))
        self.assertEqual(
            fingerprint(Position(x_m=-0.0, y_m=0)), fingerprint(Position(x_m=0.0, y_m=0))
        )

    def test_fingerprint_changes_with_content(self) -> None:
        self.assertNotEqual(
            fingerprint(fx.scenario()), fingerprint(fx.scenario(population_at_risk=1_241))
        )

    def test_text_is_canonical_compact_utf8(self) -> None:
        text = dumps(fx.scenario(description="Incendi a Collserola — Barcelona"))
        recanonicalized = json.dumps(
            json.loads(text), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        self.assertEqual(text, recanonicalized)
        self.assertIn("—", text)  # stored as UTF-8, not as a \u escape
        self.assertEqual(json.loads(text)["schema_version"], SCHEMA_VERSION)


class StrictDecodingTest(unittest.TestCase):
    def _envelope(self, obj: object) -> dict[str, object]:
        envelope: dict[str, object] = json.loads(dumps(obj))
        return envelope

    def test_rejects_unknown_and_missing_fields(self) -> None:
        data = to_json_dict(fx.served_flow())
        with self.assertRaisesRegex(SerializationError, "unknown"):
            from_json_dict(TrafficFlow, {**data, "extra": 1})
        del data["loss_ratio"]
        with self.assertRaisesRegex(SerializationError, "missing"):
            from_json_dict(TrafficFlow, data)

    def test_rejects_wrong_value_types(self) -> None:
        base = to_json_dict(fx.served_flow())
        cases: dict[str, object] = {
            "demand_mbps": "8.0",
            "priority": "HIGH",
            "traffic_class": 1,
            "loss_ratio": True,
            "flow_id": 5,
            "source_position": [1.0, 2.0],
        }
        for field, value in cases.items():
            with self.subTest(field=field), self.assertRaises(SerializationError):
                from_json_dict(TrafficFlow, {**base, field: value})
        state = to_json_dict(fx.network_state())
        with self.assertRaisesRegex(SerializationError, "array"):
            from_json_dict(NetworkState, {**state, "flows": {}})

    def test_rejects_invalid_enum_values(self) -> None:
        base = to_json_dict(fx.served_flow())
        for field, value in (("priority", 9), ("traffic_class", "telepathy")):
            with self.subTest(field=field), self.assertRaisesRegex(SerializationError, "valid"):
                from_json_dict(TrafficFlow, {**base, field: value})

    def test_rejects_int_where_bool_or_bool_where_int(self) -> None:
        data = to_json_dict(fx.scenario())
        with self.assertRaises(SerializationError):
            from_json_dict(EmergencyScenario, {**data, "population_at_risk": True})

    def test_decoding_re_checks_invariants(self) -> None:
        data = to_json_dict(fx.served_flow())
        with self.assertRaises(ValidationError):
            from_json_dict(TrafficFlow, {**data, "throughput_mbps": 99.0})

    def test_rejects_non_finite_and_duplicate_keys_in_text(self) -> None:
        text = dumps(Position(x_m=1.0, y_m=2.0))
        for bad in (
            text.replace("1.0", "NaN"),
            text.replace("1.0", "Infinity"),
            text.replace('"y_m":2.0', '"y_m":2.0,"y_m":3.0'),
            text[:-1],
        ):
            with self.subTest(text=bad), self.assertRaises(SerializationError):
                loads(bad, Position)

    def test_envelope_checks(self) -> None:
        good = self._envelope(Position(x_m=1.0, y_m=2.0))
        for bad in (
            {**good, "schema_version": 2},
            {**good, "schema_version": True},
            {**good, "type": "Area"},
            {**good, "type": None},
            {**good, "extra": 1},
            {k: v for k, v in good.items() if k != "data"},
            [good],
        ):
            with self.subTest(envelope=bad), self.assertRaises(SerializationError):
                from_envelope(bad, Position)

    def test_wrong_target_type_is_rejected(self) -> None:
        with self.assertRaises(SerializationError):
            loads(dumps(fx.observation()), EmergencyScenario)
        self.assertIsInstance(loads(dumps(fx.observation()), Observation), Observation)

    def test_programming_errors_raise_type_error(self) -> None:
        with self.assertRaises(TypeError):
            to_json_dict({"not": "a dataclass"})
        with self.assertRaises(TypeError):
            to_json_dict(Position)


if __name__ == "__main__":
    unittest.main()
