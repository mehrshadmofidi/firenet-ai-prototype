"""Simulation events and trace ordering."""

import math
import unittest
from typing import cast

from firenet.core import (
    EventKind,
    JSONObject,
    Priority,
    SerializationError,
    SimulationEvent,
    ValidationError,
    check_event_order,
)


def event(sequence: int = 0, time_s: float = 0.0, **payload: object) -> SimulationEvent:
    return SimulationEvent(
        sequence=sequence,
        time_s=time_s,
        kind=EventKind.ACTION_REQUESTED,
        entity_id="f1",
        # Deliberately unchecked: payload validation is what these tests exercise.
        payload=cast(JSONObject, dict(payload)),
    )


class SimulationEventTest(unittest.TestCase):
    def test_payload_is_normalized_and_copied(self) -> None:
        source: dict[str, object] = {"ids": ("a", "b"), "priority": Priority.HIGH, "x": -0.0}
        record = SimulationEvent(
            sequence=0,
            time_s=0.0,
            kind=EventKind.ACTION_REQUESTED,
            entity_id=None,
            payload=source,  # type: ignore[arg-type]
        )
        self.assertEqual(record.payload, {"ids": ("a", "b"), "priority": 2, "x": 0.0})
        source["ids"] = "mutated"
        self.assertEqual(record.payload["ids"], ("a", "b"))

    def test_payload_rejects_non_json(self) -> None:
        for bad in ({"x": math.nan}, {"x": {1: "a"}}, {"x": object()}, {"x": {"y": [math.inf]}}):
            with self.subTest(payload=bad), self.assertRaises(SerializationError):
                event(**bad)

    def test_field_validation(self) -> None:
        with self.assertRaises(ValidationError):
            event(sequence=-1)
        with self.assertRaises(ValidationError):
            event(time_s=-0.5)
        with self.assertRaises(ValidationError):
            SimulationEvent(
                sequence=0,
                time_s=0.0,
                kind="action_requested",  # type: ignore[arg-type]
                entity_id=None,
                payload={},
            )


class TraceOrderTest(unittest.TestCase):
    def test_valid_order_allows_equal_times(self) -> None:
        check_event_order([event(0, 0.0), event(1, 5.0), event(2, 5.0)])
        check_event_order([])

    def test_rejects_gaps_and_wrong_start(self) -> None:
        with self.assertRaisesRegex(ValidationError, "sequence"):
            check_event_order([event(0), event(2)])
        with self.assertRaisesRegex(ValidationError, "sequence"):
            check_event_order([event(1)])

    def test_rejects_time_going_backwards(self) -> None:
        with self.assertRaisesRegex(ValidationError, "backwards"):
            check_event_order([event(0, 5.0), event(1, 4.999)])


if __name__ == "__main__":
    unittest.main()
