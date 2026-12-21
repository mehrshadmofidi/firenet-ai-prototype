"""Closed-loop episodes on the SimPy clock: determinism, timing, isolation."""

import io
import unittest
from collections.abc import Callable, Sequence
from contextlib import redirect_stdout
from dataclasses import replace
from typing import Any, cast

from firenet.core import (
    AssignEdgeServer,
    EventKind,
    NetworkAction,
    Observation,
    PrioritizeFlow,
    Priority,
    ReleaseFlowPriority,
    SimulationEvent,
    SiteStatus,
    check_event_order,
    from_envelope,
)
from firenet.core.serialization import normalize_json
from firenet.experiments import demo
from firenet.network import EpisodeResult, run_episode, validate_payload
from firenet.network.model import effective_capacity_mbps
from firenet.policies import NoOpPolicy, RuleBasedV1Config, RuleBasedV1Policy
from firenet.simulation import ExogenousSchedule, SiteKind, SiteStatusChange, synthetic_wildfire
from tests import sim_fixtures as sf


class ScriptedPolicy:
    """Test policy: returns scripted actions per decision and records observations."""

    def __init__(
        self, script: Callable[[Observation], Sequence[NetworkAction]], name: str = "scripted"
    ):
        self.name = name
        self.script = script
        self.seen: list[object] = []

    def decide(self, observation: Observation) -> Sequence[NetworkAction]:
        self.seen.append(observation)
        return self.script(observation)


def once(at_s: float, *actions: NetworkAction) -> Callable[[Observation], Sequence[NetworkAction]]:
    return lambda obs: actions if obs.time_s == at_s else ()


SMALL = sf.scenario_for(sf.two_cell_template(), duration_s=60.0, incident_start_s=20.0)


def run_small(
    policy: object,
    *,
    seed: int = 0,
    schedule: ExogenousSchedule = sf.NO_CHANGES,
    **observation: float,
) -> EpisodeResult:
    return run_episode(SMALL, schedule, sf.env_config(**observation), policy, seed=seed)  # type: ignore[arg-type]


def plain(event: SimulationEvent) -> dict[str, Any]:
    """The payload as plain JSON data (dicts and lists)."""
    return cast(dict[str, Any], normalize_json(event.payload))


def payloads(result: EpisodeResult, kind: EventKind) -> list[dict[str, Any]]:
    return [plain(e) for e in result.events if e.kind is kind]


@sf.requires_simpy
class TraceStructureTest(unittest.TestCase):
    def test_order_payloads_and_counts(self) -> None:
        bundle = synthetic_wildfire()
        for policy in demo.baseline_policies():
            result = run_episode(
                bundle.scenario, bundle.schedule, demo.illustrative_config(), policy, seed=1
            )
            with self.subTest(policy=policy.name):
                check_event_order(result.events)
                for event in result.events:
                    validate_payload(event)
                self.assertIs(result.events[0].kind, EventKind.SCENARIO_STARTED)
                self.assertIs(result.events[-1].kind, EventKind.SCENARIO_ENDED)
                self.assertEqual(len(result.snapshots), 41)  # epochs at 0, 30, ..., 1200 s
                ended = payloads(result, EventKind.SCENARIO_ENDED)[0]
                self.assertEqual((ended["epochs"], ended["decisions"]), (41, 40))  # 30 s delay

    def test_capacity_conservation_in_every_snapshot(self) -> None:
        bundle = synthetic_wildfire()
        config = demo.illustrative_config()
        for policy in demo.baseline_policies():
            result = run_episode(bundle.scenario, bundle.schedule, config, policy, seed=2)
            for snapshot in result.snapshots:
                for station in snapshot.state.base_stations:
                    carried = sum(
                        f.throughput_mbps
                        for f in snapshot.state.flows
                        if f.serving_station_id == station.station_id
                    )
                    cap = effective_capacity_mbps(station, station.status, config.network)
                    self.assertLessEqual(carried, cap * (1 + 1e-9))


@sf.requires_simpy
class DeterminismTest(unittest.TestCase):
    def test_same_seed_identical_trace_and_truth(self) -> None:
        a, b = demo.run_demo(seed=7), demo.run_demo(seed=7)
        for x, y in zip(a, b, strict=True):
            self.assertEqual(x.trace_fingerprint, y.trace_fingerprint)
            self.assertEqual(x.events, y.events)
            self.assertEqual([s.state for s in x.snapshots], [s.state for s in y.snapshots])

    def test_seed_changes_noise_not_exogenous_inputs(self) -> None:
        bundle = synthetic_wildfire()
        config = demo.illustrative_config()
        a = run_episode(bundle.scenario, bundle.schedule, config, NoOpPolicy(), seed=1)
        b = run_episode(bundle.scenario, bundle.schedule, config, NoOpPolicy(), seed=2)
        self.assertNotEqual(a.trace_fingerprint, b.trace_fingerprint)  # observation noise differs
        # NoOp ignores observations, so ground truth is seed-independent.
        self.assertEqual([s.state for s in a.snapshots], [s.state for s in b.snapshots])

    def test_policies_receive_equivalent_exogenous_inputs(self) -> None:
        results = demo.run_demo(seed=3)
        site_events = [
            [
                (e.time_s, e.entity_id, e.payload)
                for e in r.events
                if e.kind is EventKind.SITE_STATUS_CHANGED
            ]
            for r in results
        ]
        self.assertEqual(site_events[0], site_events[1])
        self.assertEqual(site_events[0], site_events[2])
        # Common random numbers: position noise does not depend on the policy.
        positions = [
            [
                (f.flow_id, f.approximate_position)
                for e in r.events
                if e.kind is EventKind.OBSERVATION_EMITTED
                for f in from_envelope(plain(e)["observation"], Observation).flows
            ]
            for r in results
        ]
        self.assertEqual(positions[0], positions[1])
        self.assertEqual(positions[0], positions[2])


@sf.requires_simpy
class TimingTest(unittest.TestCase):
    def test_incident_detected_after_onset_and_delay(self) -> None:
        policy = ScriptedPolicy(lambda obs: ())
        result = run_small(policy, incident_detection_delay_s=15.0, measurement_delay_s=10.0)
        detected = [e for e in result.events if e.kind is EventKind.INCIDENT_DETECTED]
        self.assertEqual(len(detected), 1)
        # onset 20 s + detection 15 s = 35 s; measurements arrive 10 s late -> decision at 50 s
        self.assertEqual(detected[0].time_s, 50.0)
        for obs in policy.seen:
            assert isinstance(obs, Observation)
            self.assertEqual(obs.incident is not None, obs.measured_at_s >= 35.0)

    def test_no_future_information_and_late_first_decision(self) -> None:
        policy = ScriptedPolicy(lambda obs: ())
        run_small(policy, measurement_delay_s=20.0)
        times = [(o.time_s, o.measured_at_s) for o in policy.seen]  # type: ignore[attr-defined]
        self.assertEqual(times[0], (20.0, 0.0))  # not consulted before data arrives
        self.assertTrue(all(measured <= t - 20.0 for t, measured in times))

    def test_failed_site_visible_in_truth_now_and_to_policy_later(self) -> None:
        schedule = ExogenousSchedule(
            site_changes=(
                SiteStatusChange(
                    time_s=25.0,
                    site_kind=SiteKind.BASE_STATION,
                    site_id="bs-b",
                    status=SiteStatus.FAILED,
                ),
            )
        )
        policy = ScriptedPolicy(lambda obs: ())
        result = run_small(policy, schedule=schedule, measurement_delay_s=10.0)
        for snapshot in result.snapshots:
            failed = snapshot.state.time_s >= 25.0
            self.assertEqual(
                next(s.status for s in snapshot.state.base_stations if s.station_id == "bs-b")
                is SiteStatus.FAILED,
                failed,
            )
            if failed:
                self.assertNotIn("bs-b", {f.serving_station_id for f in snapshot.state.flows})
        for obs in policy.seen:
            assert isinstance(obs, Observation)
            seen_failed = (
                next(s.status for s in obs.stations if s.station_id == "bs-b") is SiteStatus.FAILED
            )
            self.assertEqual(seen_failed, obs.measured_at_s >= 25.0)


@sf.requires_simpy
class ActionEffectTest(unittest.TestCase):
    def test_priority_hold_applies_next_epoch_then_expires(self) -> None:
        action = PrioritizeFlow(flow_id="near-a", priority=Priority.HIGH, duration_s=15.0)
        result = run_small(ScriptedPolicy(once(10.0, action)))
        priority_at = {
            s.state.time_s: next(f.priority for f in s.state.flows if f.flow_id == "near-a")
            for s in result.snapshots
        }
        self.assertEqual(priority_at[10.0], Priority.STANDARD)  # visible from the next epoch
        self.assertEqual(priority_at[20.0], Priority.HIGH)
        self.assertEqual(priority_at[30.0], Priority.STANDARD)  # expired at 25 s -> epoch 30 s
        expiries = [
            e
            for e in result.events
            if e.kind is EventKind.ACTION_APPLIED and plain(e)["origin"] == "expiry"
        ]
        self.assertEqual([(e.time_s, e.entity_id) for e in expiries], [(30.0, "near-a")])

    def test_edge_capacity_and_failure_release(self) -> None:
        assign = [AssignEdgeServer(flow_id=f, server_id="edge-x") for f in ("near-a", "overlap")]
        small = replace(
            SMALL,
            initial_state=replace(
                SMALL.initial_state, edge_servers=(sf.edge("edge-x", 750, 0, max_sessions=1),)
            ),
        )
        schedule = ExogenousSchedule(
            site_changes=(
                SiteStatusChange(
                    time_s=35.0,
                    site_kind=SiteKind.EDGE_SERVER,
                    site_id="edge-x",
                    status=SiteStatus.FAILED,
                ),
            )
        )
        result = run_episode(
            small, schedule, sf.env_config(), ScriptedPolicy(once(10.0, *assign)), seed=0
        )
        rejected = payloads(result, EventKind.ACTION_REJECTED)
        self.assertEqual([p["reason"] for p in rejected], ["edge_capacity_exceeded"])
        change = payloads(result, EventKind.SITE_STATUS_CHANGED)[0]
        self.assertEqual(change["released_flow_ids"], ["near-a"])
        last = result.snapshots[-1].state
        self.assertTrue(all(f.edge_server_id is None for f in last.flows))

    def test_unobserved_and_unknown_references_are_rejected(self) -> None:
        policy = ScriptedPolicy(
            once(10.0, ReleaseFlowPriority(flow_id="ghost"), ReleaseFlowPriority(flow_id="near-a"))
        )
        reasons = [p["reason"] for p in payloads(run_small(policy), EventKind.ACTION_REJECTED)]
        self.assertEqual(reasons, ["unobserved_reference", "no_active_priority"])

    def test_missing_observations_suppress_v1_qod(self) -> None:
        policy = RuleBasedV1Policy(RuleBasedV1Config(hold_s=30.0))
        silent = run_small(policy, missing_probability=1.0)
        self.assertEqual(payloads(silent, EventKind.ACTION_REQUESTED), [])
        active = run_small(policy)  # 40 ms floor > V1's 20 ms threshold
        self.assertGreater(len(payloads(active, EventKind.ACTION_REQUESTED)), 0)


@sf.requires_simpy
class IsolationAndContractTest(unittest.TestCase):
    def test_policy_receives_only_observations(self) -> None:
        policy = ScriptedPolicy(lambda obs: ())
        run_small(policy)
        self.assertTrue(policy.seen)
        self.assertTrue(all(type(o) is Observation for o in policy.seen))

    def test_contract_violations_raise(self) -> None:
        for bad in (lambda obs: {ReleaseFlowPriority(flow_id="near-a")}, lambda obs: ("action",)):
            with self.subTest(), self.assertRaises(TypeError):
                run_small(ScriptedPolicy(bad))  # type: ignore[arg-type]

    def test_demo_runs_and_labels_its_output(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            demo.main(["--seed", "0"])
        text = buffer.getvalue()
        self.assertIn("illustrative parameters", text)
        self.assertIn("not a result", text)
        self.assertEqual(text.count("policy="), 3)


if __name__ == "__main__":
    unittest.main()
