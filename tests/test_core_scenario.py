"""Scenario invariants."""

import unittest

from firenet.core import IncidentZone, Position, ValidationError
from tests import core_fixtures as fx


class EmergencyScenarioTest(unittest.TestCase):
    def test_valid_scenario(self) -> None:
        self.assertEqual(fx.scenario().population_at_risk, 1_240)

    def test_requires_documented_assumptions(self) -> None:
        for bad in ((), ("   ",), ("ok", "")):
            with self.subTest(assumptions=bad), self.assertRaisesRegex(ValidationError, "assumpt"):
                fx.scenario(assumptions=bad)

    def test_rejects_blank_description(self) -> None:
        with self.assertRaises(ValidationError):
            fx.scenario(description=" \n")

    def test_rejects_non_positive_duration(self) -> None:
        with self.assertRaises(ValidationError):
            fx.scenario(duration_s=0.0)

    def test_rejects_negative_population(self) -> None:
        with self.assertRaises(ValidationError):
            fx.scenario(population_at_risk=-1)

    def test_initial_state_starts_at_zero(self) -> None:
        with self.assertRaisesRegex(ValidationError, "time_s"):
            fx.scenario(initial_state=fx.network_state(time_s=1.0))

    def test_incident_start_boundary(self) -> None:
        center = Position(x_m=2_500.0, y_m=2_500.0)
        fx.scenario(incident=IncidentZone(center=center, radius_m=1.0, start_s=3_600.0))
        with self.assertRaisesRegex(ValidationError, "after the end"):
            fx.scenario(incident=IncidentZone(center=center, radius_m=1.0, start_s=3_600.1))

    def test_everything_lies_inside_the_area(self) -> None:
        outside = Position(x_m=5_000.1, y_m=0.0)
        cases: dict[str, dict[str, object]] = {
            "incident": {"incident": IncidentZone(center=outside, radius_m=1.0, start_s=0.0)},
            "station": {
                "initial_state": fx.network_state(
                    base_stations=(fx.station(), fx.station(station_id="bs-2", position=outside))
                )
            },
            "edge": {
                "initial_state": fx.network_state(edge_servers=(fx.edge_server(position=outside),))
            },
            "flow": {
                "initial_state": fx.network_state(
                    flows=(fx.served_flow(), fx.unserved_flow(source_position=outside))
                )
            },
        }
        for name, overrides in cases.items():
            with self.subTest(case=name), self.assertRaisesRegex(ValidationError, "outside"):
                fx.scenario(**overrides)


if __name__ == "__main__":
    unittest.main()
