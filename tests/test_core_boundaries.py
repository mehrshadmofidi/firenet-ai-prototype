"""Regression cases for policy, numeric and trace boundaries."""

import math
import sys
import unittest
from dataclasses import replace

from firenet import core
from tests import core_fixtures as fx
from tests.test_core_events import event


class BoundaryTest(unittest.TestCase):
    def test_payload_is_deeply_immutable(self) -> None:
        source = [{"x": 1}]
        record = event(items=source)
        before = core.fingerprint(record)
        source[0]["x"] = 2
        with self.assertRaises(TypeError):
            record.payload["items"] = ()  # type: ignore[index]
        items = record.payload["items"]
        self.assertIsInstance(items, tuple)
        with self.assertRaises(TypeError):
            items[0]["x"] = 3  # type: ignore[index]
        self.assertEqual(before, core.fingerprint(record))
        self.assertEqual(core.loads(core.dumps(record), core.SimulationEvent), record)
        self.assertEqual(replace(record, time_s=2).payload, record.payload)

    def test_json_scalar_identity(self) -> None:
        self.assertEqual(len({event(a=True), event(a=1), event(a=1.0)}), 3)
        self.assertEqual(event(a=-0.0, b=1), event(b=1, a=0.0))

    def test_bad_payloads(self) -> None:
        cyclic: list[object] = []
        cyclic.append(cyclic)
        for bad in (cyclic, "\ud800", {"\ud800": 1}, 10**5000):
            with self.assertRaises(core.SerializationError):
                event(data=bad)

    def test_bad_envelopes(self) -> None:
        good = core.to_envelope(core.Position(x_m=0, y_m=0))
        with self.assertRaises(core.SerializationError):
            core.from_envelope({**good, "schema_version": 1.0}, core.Position)
        with self.assertRaises(core.SerializationError):
            core.from_json_dict(core.Position, {1: 0, "x": 1})
        for text in ("1" * 5000, "[" * 2000 + "]" * 2000):
            with self.assertRaises(core.SerializationError):
                core.loads(text, core.Position)

    def test_lossy_numbers(self) -> None:
        for bad in (2**53 + 1, 10**400, core.Priority.HIGH):
            with self.assertRaises(core.ValidationError):
                core.Position(x_m=bad, y_m=0)
            with self.assertRaises(core.SerializationError):
                core.from_json_dict(core.Position, {"x_m": bad, "y_m": 0})

    def test_bad_text_and_counts(self) -> None:
        with self.assertRaises(core.ValidationError):
            fx.scenario(description="\ud800")
        with self.assertRaises(core.ValidationError):
            core.derive_seed(1, "\ud800")
        with self.assertRaises(core.ValidationError):
            fx.scenario(population_at_risk=10**5000)

    def test_no_future_incident(self) -> None:
        fx.observation(measured_at_s=60)
        with self.assertRaises(core.ValidationError):
            fx.observation(measured_at_s=59)

    def test_reject_ground_truth_and_subclasses(self) -> None:
        class ExtraPosition(core.Position):
            truth = fx.network_state()

        with self.assertRaises(core.ValidationError):
            fx.observed_flow(approximate_position=ExtraPosition(x_m=0, y_m=1))
        with self.assertRaises(core.ValidationError):
            fx.observation(flows=(fx.served_flow(),))
        with self.assertRaises(core.ValidationError):
            core.check_action_references(fx.served_flow(), fx.observation())  # type: ignore[arg-type]

    def test_capacity_extremes(self) -> None:
        with self.assertRaises(core.ValidationError):
            fx.served_flow(throughput_mbps=math.nextafter(8, math.inf))
        maximum = sys.float_info.max
        flows = tuple(
            fx.served_flow(flow_id=str(i), demand_mbps=maximum, throughput_mbps=maximum)
            for i in range(2)
        )
        with self.assertRaisesRegex(core.ValidationError, "exceeds capacity"):
            fx.network_state(base_stations=(fx.station(capacity_mbps=maximum),), flows=flows)
        state = fx.network_state(base_stations=(fx.station(capacity_mbps=6 - 1e-10),))
        self.assertEqual(state.station_load_ratio("bs-1"), 1)
