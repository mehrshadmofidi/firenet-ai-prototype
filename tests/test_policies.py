"""Baseline policies, RuleBasedV1 mapping and ground-truth isolation."""

import ast
import unittest

from firenet.core import (
    AssignEdgeServer,
    Observation,
    ObservedEdgeServer,
    ObservedStation,
    Policy,
    Position,
    PrioritizeFlow,
    Priority,
    SiteStatus,
    TrafficClass,
)
from firenet.policies import (
    LEGACY_INTENT_SUPPORT,
    IntentSupport,
    LegacyApi,
    LegacyCondition,
    LegacyIntentPlan,
    NoOpPolicy,
    RuleBasedV1Config,
    RuleBasedV1Policy,
    StaticPriorityPolicy,
    actions_for_plan,
    legacy_inputs_from_observation,
)
from tests import core_fixtures as fx
from tests._paths import PACKAGE_DIR

GROUND_TRUTH_NAMES = {
    "NetworkState",
    "EmergencyScenario",
    "BaseStation",
    "EdgeServer",
    "TrafficFlow",
}
GROUND_TRUTH_MODULES = {
    "firenet.core.state",
    "firenet.core.scenario",
    "firenet.network",
    "firenet.simulation",
}


def observation(**overrides: object) -> Observation:
    return fx.observation(**overrides)


def video(flow_id: str, latency: float | None, **overrides: object) -> object:
    return fx.observed_flow(flow_id=flow_id, latency_ms=latency, **overrides)


class BaselineTest(unittest.TestCase):
    def test_policies_satisfy_the_protocol(self) -> None:
        policies: tuple[Policy, ...] = (
            NoOpPolicy(),
            StaticPriorityPolicy({TrafficClass.RESPONDER_VIDEO: Priority.HIGH}, hold_s=60.0),
            RuleBasedV1Policy(RuleBasedV1Config(hold_s=60.0)),
        )
        self.assertEqual([p.name for p in policies], ["no-op", "static-priority", "rule-based-v1"])

    def test_no_op(self) -> None:
        self.assertEqual(NoOpPolicy().decide(observation()), ())

    def test_static_priority_ignores_measurements(self) -> None:
        policy = StaticPriorityPolicy(
            {TrafficClass.RESPONDER_VIDEO: Priority.MISSION_CRITICAL}, 45.0
        )
        flows = (
            fx.observed_flow(flow_id="v2"),
            fx.observed_flow(flow_id="v1", latency_ms=None),
            fx.observed_flow(flow_id="alert", traffic_class=TrafficClass.CIVILIAN_ALERT),
        )
        actions = policy.decide(observation(flows=flows))
        self.assertEqual(
            actions,
            (
                PrioritizeFlow(flow_id="v1", priority=Priority.MISSION_CRITICAL, duration_s=45.0),
                PrioritizeFlow(flow_id="v2", priority=Priority.MISSION_CRITICAL, duration_s=45.0),
            ),
        )
        degraded = observation(flows=flows, estimated_population_at_risk=None, incident=None)
        self.assertEqual(policy.decide(degraded), actions)

    def test_static_priority_validation(self) -> None:
        with self.assertRaises(TypeError):
            StaticPriorityPolicy({"responder_video": Priority.HIGH}, 10.0)  # type: ignore[dict-item]
        with self.assertRaises(ValueError):
            StaticPriorityPolicy({}, 0.0)


class RuleBasedV1Test(unittest.TestCase):
    policy = RuleBasedV1Policy(RuleBasedV1Config(hold_s=60.0))

    def test_input_mapping(self) -> None:
        obs = observation(
            flows=(
                video("v1", 15.0),
                video("v2", 35.0),
                fx.observed_flow(
                    flow_id="voice", latency_ms=99.0, traffic_class=TrafficClass.RESPONDER_VOICE
                ),
            )
        )
        inputs = legacy_inputs_from_observation(obs)
        self.assertEqual(inputs.latency_ms, 35.0)  # worst video flow only
        self.assertEqual(round(inputs.congestion_percent or 0.0, 9), 6.0)  # 100 x load_ratio 0.06
        self.assertIsNone(inputs.coverage_percent)  # never invented
        self.assertEqual(inputs.civilians, 1_100)

    def test_coverage_rule_is_always_unevaluated(self) -> None:
        plan = self.policy.plan(observation())
        self.assertIn(LegacyCondition.WEAK_COVERAGE, plan.unevaluated)
        self.assertFalse(plan.complete)

    def test_high_latency_prioritizes_v1_qod_classes(self) -> None:
        flows = (
            video("v1", 25.0),
            fx.observed_flow(flow_id="voice", traffic_class=TrafficClass.RESPONDER_VOICE),
            fx.observed_flow(flow_id="civ", traffic_class=TrafficClass.CIVILIAN_BEST_EFFORT),
        )
        self.assertEqual(
            self.policy.decide(observation(flows=flows)),
            (
                PrioritizeFlow(flow_id="v1", priority=Priority.MISSION_CRITICAL, duration_s=60.0),
                PrioritizeFlow(
                    flow_id="voice", priority=Priority.MISSION_CRITICAL, duration_s=60.0
                ),
            ),
        )

    def test_threshold_boundary_and_missing_latency(self) -> None:
        self.assertEqual(self.policy.decide(observation(flows=(video("v1", 20.0),))), ())
        missing = observation(flows=(video("v1", None),))
        self.assertEqual(self.policy.decide(missing), ())
        self.assertIn(LegacyCondition.HIGH_LATENCY, self.policy.plan(missing).unevaluated)

    def test_information_intents_produce_no_actions(self) -> None:
        plan = LegacyIntentPlan(
            apis=(LegacyApi.CONNECTIVITY_INSIGHTS, LegacyApi.DEVICE_LOCATION),
            triggered=(),
            unevaluated=(),
        )
        self.assertEqual(actions_for_plan(plan, observation(), self.policy.config), ())
        self.assertEqual(
            LEGACY_INTENT_SUPPORT[LegacyApi.DEVICE_LOCATION], IntentSupport.INFORMATIONAL
        )

    def test_edge_site_selection_mapping(self) -> None:
        plan = LegacyIntentPlan(apis=(LegacyApi.EDGE_SITE_SELECTION,), triggered=(), unevaluated=())
        station = ObservedStation(
            station_id="bs-1",
            position=Position(x_m=0, y_m=0),
            status=SiteStatus.OPERATIONAL,
            load_ratio=None,
        )
        edges = (
            ObservedEdgeServer(
                server_id="near-failed",
                position=Position(x_m=1, y_m=0),
                status=SiteStatus.FAILED,
                utilization_ratio=None,
            ),
            ObservedEdgeServer(
                server_id="mid",
                position=Position(x_m=50, y_m=0),
                status=SiteStatus.DEGRADED,
                utilization_ratio=None,
            ),
            ObservedEdgeServer(
                server_id="far",
                position=Position(x_m=900, y_m=0),
                status=SiteStatus.OPERATIONAL,
                utilization_ratio=None,
            ),
        )
        flows = (
            video("a", 30.0, edge_server_id=None),
            video("b", 30.0, edge_server_id="mid"),  # already there: no repeat
            video("c", None, serving_station_id=None, edge_server_id=None),  # unserved
            fx.observed_flow(
                flow_id="voice", traffic_class=TrafficClass.RESPONDER_VOICE, edge_server_id=None
            ),
        )
        obs = observation(stations=(station,), edge_servers=edges, flows=flows)
        self.assertEqual(
            actions_for_plan(plan, obs, self.policy.config),
            (AssignEdgeServer(flow_id="a", server_id="mid"),),
        )
        no_edges = observation(
            stations=(station,),
            edge_servers=edges[:1],
            flows=(video("a", 30.0, edge_server_id=None),),
        )
        self.assertEqual(actions_for_plan(plan, no_edges, self.policy.config), ())

    def test_config_validation(self) -> None:
        with self.assertRaises(ValueError):
            RuleBasedV1Config(hold_s=0.0)
        with self.assertRaises(TypeError):
            RuleBasedV1Policy(object())  # type: ignore[arg-type]


class GroundTruthIsolationTest(unittest.TestCase):
    def test_policy_modules_never_import_ground_truth(self) -> None:
        for path in sorted((PACKAGE_DIR / "policies").glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            modules: set[str] = set()
            names: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module:
                    modules.add(node.module)
                    names.update(alias.name for alias in node.names)
                elif isinstance(node, ast.Import):
                    modules.update(alias.name for alias in node.names)
            with self.subTest(module=path.name):
                self.assertEqual(
                    {m for m in modules if m.startswith(tuple(GROUND_TRUTH_MODULES))}, set()
                )
                self.assertEqual(names & GROUND_TRUTH_NAMES, set())


if __name__ == "__main__":
    unittest.main()
