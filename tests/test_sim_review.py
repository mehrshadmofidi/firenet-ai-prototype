"""Independent boundary cases and replay of the observation stream."""

import math
import unittest
from dataclasses import replace

from firenet import core as c
from firenet import network as n
from firenet import simulation as sim
from firenet.experiments import demo
from firenet.policies import RuleBasedV1Config
from tests import sim_fixtures as sf
from tests.test_environment import ScriptedPolicy, once, plain


class ModelBoundaries(unittest.TestCase):
    def test_strict_starvation(self) -> None:
        for count in (11, 49):
            flows = [sf.flow(str(i), 0, 0, 2, priority=c.Priority.HIGH) for i in range(count)]
            flows.append(sf.flow("low", 0, 0, 1))
            state = sf.template([sf.station("s", 0, 0, capacity_mbps=1)], flows)
            truth = sf.evaluate(state).state
            self.assertEqual({f.throughput_mbps for f in truth.flows[:-1]}, {1 / count})
            self.assertIsNone(truth.flows[-1].serving_station_id)

    def test_reservations_including_disconnected(self) -> None:
        state = sf.template(
            [], [sf.flow("x", 0, 0, 1), sf.flow("y", 0, 0, 1)], [sf.edge("e", 0, 0, max_sessions=1)]
        )
        for bad in ({"x": "e", "y": "e"}, {"x": "ghost"}, {"ghost": "e"}):
            with self.assertRaises(c.ValidationError):
                sf.evaluate(state, assignments=bad)
        with self.assertRaises(c.ValidationError):
            sf.evaluate(state, priorities={"wrong": c.Priority.HIGH})

    def test_invalid_loads(self) -> None:
        for bad in (math.nan, math.inf, -1):
            with self.assertRaises(c.ValidationError):
                n.max_min_fair_share([bad], 1)
            with self.assertRaises(c.ValidationError):
                n.station_sojourn_ms(
                    capacity_mbps=1, sigma_higher=0, sigma_including=bad, params=sf.model_params()
                )
        with self.assertRaises(c.ValidationError):
            n.station_sojourn_ms(
                capacity_mbps=1, sigma_higher=0.9, sigma_including=0.4, params=sf.model_params()
            )
        with self.assertRaises(c.ValidationError):
            sf.env_config(interval_s=1e-12)
        with self.assertRaises(c.ValidationError):
            RuleBasedV1Config(hold_s=2, qod_classes=["bad"])  # type: ignore[arg-type]

    def test_delivery_guard(self) -> None:
        state = sf.two_cell_template()
        observer = n.ObservationModel(
            sf.obs_params(measurement_delay_s=0.2), sf.scenario_for(state), c.RandomStreams(1)
        )
        with self.assertRaises(ValueError):
            observer.observe(0.29, sf.evaluate(state, time_s=0.1))
        observer.observe(0.3, sf.evaluate(state, time_s=0.1))


@sf.requires_simpy
class SimulationBoundaries(unittest.TestCase):
    def test_fractional_deadlines_and_last_partial_interval(self) -> None:
        scenario = sf.scenario_for(sf.two_cell_template(), duration_s=0.35, incident_start_s=0.1)
        requests = tuple(
            c.PrioritizeFlow(flow_id="near-a", priority=p, duration_s=0.2)
            for p in (c.Priority.HIGH, c.Priority.STANDARD)
        )
        result = n.run_episode(
            scenario,
            sf.NO_CHANGES,
            sf.env_config(0.1, incident_detection_delay_s=0.2),
            ScriptedPolicy(once(0.1, *requests)),
            seed=0,
        )
        self.assertEqual([s.state.time_s for s in result.snapshots], [0, 0.1, 0.2, 0.3])
        self.assertEqual(result.events[-1].time_s, 0.35)
        self.assertEqual(
            [e.time_s for e in result.events if e.kind is c.EventKind.INCIDENT_DETECTED], [0.3]
        )
        self.assertEqual(
            [
                (e.time_s, e.payload["changed"])
                for e in result.events
                if e.payload.get("origin") == "expiry"
            ],
            [(0.3, False)],
        )
        self.assertIn("applied=2 expired=1", demo._describe(result)[1])
        for e in result.events:
            n.validate_payload(c.loads(c.dumps(e), c.SimulationEvent))

    def test_same_tick_changes_before_final_snapshot(self) -> None:
        scenario = sf.scenario_for(sf.two_cell_template(), duration_s=0.3, incident_start_s=0)
        changes = tuple(
            sim.SiteStatusChange(
                time_s=0.1 + 0.2, site_kind=sim.SiteKind.BASE_STATION, site_id="bs-a", status=status
            )
            for status in (c.SiteStatus.DEGRADED, c.SiteStatus.FAILED)
        )
        result = n.run_episode(
            scenario,
            sim.ExogenousSchedule(site_changes=changes),
            sf.env_config(0.1),
            ScriptedPolicy(once(0)),
            seed=0,
        )
        self.assertIsNone(result.snapshots[-1].state.flows[0].serving_station_id)
        self.assertEqual(
            [e.kind for e in result.events[-4:]],
            [
                c.EventKind.SITE_STATUS_CHANGED,
                c.EventKind.SITE_STATUS_CHANGED,
                c.EventKind.OBSERVATION_EMITTED,
                c.EventKind.SCENARIO_ENDED,
            ],
        )

    def test_tick_type_and_integer_onset(self) -> None:
        with self.assertRaises(c.ValidationError):
            sim.run_timeline([sim.TimelineItem(0.5, 0, 0, lambda _: None)])  # type: ignore[arg-type]
        result = n.run_episode(
            sf.scenario_for(sf.two_cell_template(), incident_start_s=0),
            sf.NO_CHANGES,
            sf.env_config(),
            ScriptedPolicy(once(0)),
            seed=2,
        )
        for e in result.events:
            n.validate_payload(e)

    def test_replay_noise_by_entity_across_policies(self) -> None:
        bundle = sim.synthetic_wildfire()
        state = bundle.scenario.initial_state
        reversed_state = replace(
            state, flows=state.flows[::-1], base_stations=state.base_stations[::-1]
        )
        bundle = replace(bundle, scenario=replace(bundle.scenario, initial_state=reversed_state))
        params = demo.illustrative_config().observation
        for result in demo.run_demo(42, bundle):
            self._check_replay(result, bundle, params)

    def _check_replay(
        self,
        result: n.EpisodeResult,
        bundle: sim.ScenarioBundle,
        params: n.ObservationModelParameters,
    ) -> None:
        draw = c.RandomStreams(42).stream("observation").random

        def normal() -> float:
            return math.sqrt(-2 * math.log(1 - draw())) * math.cos(2 * math.pi * draw())

        def measurement(value: float | None, sigma: float, ratio: bool = False) -> float | None:
            missing = draw() < params.missing_probability
            z = normal()
            if missing or value is None:
                return None
            return min(1, max(0, value + sigma * z)) if ratio else value * math.exp(sigma * z)

        snapshots = {s.state.time_s: s for s in result.snapshots}
        changes = [
            (e.time_s, e.entity_id, e.payload["status"])
            for e in result.events
            if e.kind is c.EventKind.SITE_STATUS_CHANGED
        ]
        self.assertEqual(
            changes,
            [(x.time_s, x.site_id, x.status.value) for x in bundle.schedule.site_changes],
        )
        for event in result.events:
            if event.kind is not c.EventKind.OBSERVATION_EMITTED:
                continue
            obs = c.from_envelope(plain(event)["observation"], c.Observation)
            snap = snapshots[event.time_s - params.measurement_delay_s]
            self.assertEqual(obs.measured_at_s, snap.state.time_s)
            pop = measurement(bundle.scenario.population_at_risk, params.population_noise_sigma)
            self.assertEqual(
                obs.estimated_population_at_risk,
                None if obs.incident is None or pop is None else round(pop),
            )
            self.assertEqual([s.station_id for s in obs.stations], sorted(snap.station_utilization))
            self.assertEqual([e.server_id for e in obs.edge_servers], sorted(snap.edge_utilization))
            for station in obs.stations:
                self.assertEqual(
                    station.load_ratio,
                    measurement(
                        snap.station_utilization[station.station_id],
                        params.ratio_noise_sd,
                        True,
                    ),
                )
            for edge in obs.edge_servers:
                self.assertEqual(
                    edge.utilization_ratio,
                    measurement(snap.edge_utilization[edge.server_id], params.ratio_noise_sd, True),
                )
            for f, g in zip(
                obs.flows, sorted(snap.state.flows, key=lambda x: x.flow_id), strict=True
            ):
                self.assertEqual(f.flow_id, g.flow_id)
                self.assertEqual(
                    f.latency_ms, measurement(g.latency_ms, params.latency_noise_sigma)
                )
                self.assertEqual(
                    f.throughput_mbps,
                    measurement(g.throughput_mbps, params.throughput_noise_sigma),
                )
                self.assertEqual(
                    f.loss_ratio, measurement(g.loss_ratio, params.ratio_noise_sd, True)
                )
                self.assertEqual(
                    f.approximate_position,
                    c.Position(
                        x_m=g.source_position.x_m + params.position_noise_m * normal(),
                        y_m=g.source_position.y_m + params.position_noise_m * normal(),
                    ),
                )
