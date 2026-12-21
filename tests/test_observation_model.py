"""Observation model: delay inputs, noise, missing data, incident timing, CRN."""

import random
import unittest
from dataclasses import replace
from typing import ClassVar

from firenet.core import Observation, RandomStreams, SiteStatus, ValidationError, derive_seed
from firenet.network import (
    OBSERVATION_STREAM,
    NetworkSnapshot,
    ObservationModel,
    draws_per_observation,
)
from tests import sim_fixtures as sf

STATE = sf.two_cell_template()
SCENARIO = sf.scenario_for(STATE, incident_start_s=20.0, population=1_000)


def snapshot_at(time_s: float, **kwargs: object) -> NetworkSnapshot:
    return sf.evaluate(STATE, time_s=time_s, **kwargs)  # type: ignore[arg-type]


def model(seed: int = 1, **params: float) -> ObservationModel:
    return ObservationModel(sf.obs_params(**params), SCENARIO, RandomStreams(seed))


class ObservationContentTest(unittest.TestCase):
    def test_noise_free_measurements_equal_truth(self) -> None:
        snap = snapshot_at(30.0)
        obs = model().observe(30.0, snap)
        truth = {f.flow_id: f for f in snap.state.flows}
        for f in obs.flows:
            with self.subTest(flow=f.flow_id):
                t = truth[f.flow_id]
                self.assertEqual(
                    (f.latency_ms, f.throughput_mbps, f.loss_ratio),
                    (t.latency_ms, t.throughput_mbps, t.loss_ratio),
                )
                self.assertEqual(
                    (f.priority, f.serving_station_id), (t.priority, t.serving_station_id)
                )
        self.assertEqual(
            {s.station_id: s.load_ratio for s in obs.stations}, dict(snap.station_utilization)
        )

    def test_exact_positions_are_never_exposed(self) -> None:
        snap = snapshot_at(30.0)
        obs = model().observe(30.0, snap)
        truth = {f.flow_id: f.source_position for f in snap.state.flows}
        for f in obs.flows:
            self.assertNotEqual(f.approximate_position, truth[f.flow_id])
        with self.assertRaises(ValidationError):
            sf.obs_params(position_noise_m=0.0)

    def test_everything_measured_can_go_missing(self) -> None:
        obs = model(missing_probability=1.0).observe(30.0, snapshot_at(30.0))
        self.assertIsNone(obs.estimated_population_at_risk)
        self.assertTrue(all(s.load_ratio is None for s in obs.stations))
        self.assertTrue(all(e.utilization_ratio is None for e in obs.edge_servers))
        for f in obs.flows:
            self.assertEqual((f.latency_ms, f.throughput_mbps, f.loss_ratio), (None, None, None))
        # Configuration-level facts stay visible.
        self.assertEqual({s.status for s in obs.stations}, {SiteStatus.OPERATIONAL})

    def test_noise_stays_in_valid_ranges(self) -> None:
        m = model(latency_noise_sigma=2.0, throughput_noise_sigma=2.0, ratio_noise_sd=1.0)
        for t in range(0, 300, 10):
            obs = m.observe(float(t), snapshot_at(float(t)))  # constructors validate ranges
            self.assertTrue(
                all(0 <= s.load_ratio <= 1 for s in obs.stations if s.load_ratio is not None)
            )

    def test_failed_station_load_is_unavailable_not_zero(self) -> None:
        snap = snapshot_at(
            30.0, station_status={"bs-a": SiteStatus.FAILED, "bs-b": SiteStatus.OPERATIONAL}
        )
        obs = model().observe(30.0, snap)
        failed = next(s for s in obs.stations if s.station_id == "bs-a")
        self.assertEqual((failed.status, failed.load_ratio), (SiteStatus.FAILED, None))


class IncidentTimingTest(unittest.TestCase):
    def test_incident_reported_after_detection_delay(self) -> None:
        m = model(incident_detection_delay_s=5.0)
        self.assertIsNone(m.observe(24.999, snapshot_at(24.999)).incident)
        before = m.observe(24.0, snapshot_at(24.0))
        self.assertEqual((before.incident, before.estimated_population_at_risk), (None, None))
        after = m.observe(25.0, snapshot_at(25.0))
        self.assertEqual(after.incident, SCENARIO.incident)
        self.assertEqual(after.estimated_population_at_risk, 1_000)  # zero population noise

    def test_report_depends_on_measurement_time_not_decision_time(self) -> None:
        obs = model().observe(100.0, snapshot_at(10.0))  # stale snapshot from before onset
        self.assertIsNone(obs.incident)
        self.assertEqual(obs.age_s, 90.0)

    def test_snapshot_from_the_future_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            model().observe(10.0, snapshot_at(10.5))


class RandomnessTest(unittest.TestCase):
    NOISY: ClassVar[dict[str, float]] = {
        "latency_noise_sigma": 0.3,
        "ratio_noise_sd": 0.05,
        "missing_probability": 0.3,
    }

    def test_same_seed_same_observations(self) -> None:
        a, b = model(3, **self.NOISY), model(3, **self.NOISY)
        for t in (10.0, 20.0, 30.0):
            self.assertEqual(a.observe(t, snapshot_at(t)), b.observe(t, snapshot_at(t)))

    def test_different_seeds_differ(self) -> None:
        a = model(3, **self.NOISY).observe(10.0, snapshot_at(10.0))
        b = model(4, **self.NOISY).observe(10.0, snapshot_at(10.0))
        self.assertNotEqual(a, b)

    def test_draw_count_is_fixed_and_documented(self) -> None:
        reference = random.Random(derive_seed(9, OBSERVATION_STREAM))
        for _ in range(2 * draws_per_observation(2, 1, 2)):
            reference.random()
        streams = RandomStreams(9)
        replay = ObservationModel(sf.obs_params(**self.NOISY), SCENARIO, streams)
        replay.observe(10.0, snapshot_at(10.0))
        replay.observe(20.0, snapshot_at(20.0))
        self.assertEqual(streams.stream(OBSERVATION_STREAM).getstate(), reference.getstate())

    def test_common_random_numbers_across_different_truths(self) -> None:
        """Earlier truths that differ must not shift later noise."""
        a, b = model(5, **self.NOISY), model(5, **self.NOISY)
        a.observe(10.0, snapshot_at(10.0))
        b.observe(
            10.0,
            snapshot_at(
                10.0, station_status={"bs-a": SiteStatus.FAILED, "bs-b": SiteStatus.FAILED}
            ),
        )
        self.assertEqual(a.observe(20.0, snapshot_at(20.0)), b.observe(20.0, snapshot_at(20.0)))

    def test_observation_is_a_core_observation(self) -> None:
        self.assertIs(type(model().observe(30.0, snapshot_at(30.0))), Observation)
        self.assertEqual(replace(sf.obs_params(), missing_probability=0.5).missing_probability, 0.5)


if __name__ == "__main__":
    unittest.main()
