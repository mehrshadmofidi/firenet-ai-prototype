"""RuleBasedV1: the V1 threshold rules as a closed-loop V2 baseline.

Two separate steps:

1. ``observation -> LegacyV1Inputs -> LegacyIntentPlan`` (V1 API names),
   via :func:`firenet.policies.legacy_v1.evaluate_legacy_v1`. This step is
   exactly V1 for the conditions that can be evaluated.
2. ``LegacyIntentPlan -> V2 network actions``. This mapping is **partial**:
   V1 named information APIs and an alerting outcome that the V2 action
   vocabulary does not express.

Input mapping (observation -> V1 slider quantities):

======================  ======================================================
V1 input                V2 source
======================  ======================================================
Drone Video Latency     max observed ``latency_ms`` over RESPONDER_VIDEO flows
                        (worst case; ``None`` if no video latency is observed)
Network Congestion (%)  100 x max observed station ``load_ratio`` (a
                        utilization proxy for congestion; ``None`` if none)
Coverage Quality (%)    **not observable**: always ``None``, so the V1
                        coverage rule is never evaluated
Civilians Near Danger   ``estimated_population_at_risk`` (``None`` before
                        the incident is reported or when missing)
======================  ======================================================

Plan mapping (V1 API -> V2 action), also in :data:`LEGACY_INTENT_SUPPORT`:

- Quality on Demand -> ``PrioritizeFlow(priority=qod_priority,
  duration_s=hold_s)`` for every observed flow in ``qod_classes``. V1 asked
  for priority "critical" for drone video and firefighter voice.
- Edge Site Selection -> ``AssignEdgeServer`` of each served flow in
  ``edge_classes`` to the observed non-failed edge server nearest its
  serving station. Reachable only through the coverage rule, which is
  never evaluable, so it does not trigger in Phase 1C.
- Connectivity Insights, Device Location -> no action. These are
  information-retrieval intents; V2 policies already receive measurements
  and approximate positions through the observation model.
- V1's evacuation-alert outcome (``civilians > 500``) has no V2 action.

This is therefore **not full operational parity with V1**. It is V1's
decision logic connected to the subset of V1 intents that V2 can execute.
"""

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from firenet.core import (
    AssignEdgeServer,
    NetworkAction,
    Observation,
    PrioritizeFlow,
    Priority,
    SiteStatus,
    TrafficClass,
)
from firenet.core._checks import (  # internal helper shared within firenet
    check_instance,
    check_real,
    check_tuple_of,
)
from firenet.policies.legacy_v1 import (
    LegacyApi,
    LegacyIntentPlan,
    LegacyV1Inputs,
    evaluate_legacy_v1,
)


class IntentSupport(StrEnum):
    EXECUTABLE = "executable"
    INFORMATIONAL = "informational, satisfied by the observation model"
    UNSUPPORTED = "unsupported"


LEGACY_INTENT_SUPPORT: Final = MappingProxyType(
    {
        LegacyApi.QUALITY_ON_DEMAND: IntentSupport.EXECUTABLE,
        LegacyApi.EDGE_SITE_SELECTION: IntentSupport.EXECUTABLE,
        LegacyApi.CONNECTIVITY_INSIGHTS: IntentSupport.INFORMATIONAL,
        LegacyApi.DEVICE_LOCATION: IntentSupport.INFORMATIONAL,
    }
)
UNSUPPORTED_V1_OUTCOMES: Final = (
    "Evacuation alerts to civilians (V1: civilians > 500): no alerting action in V2.",
    "Coverage-quality rule (V1: coverage < 70): no coverage metric is observable in V2.",
)

# From the V1 scenario's QoD payload (app.py:174):
# {"priority": "critical", "traffic": ["drone_video", "firefighter_voice"]}.
V1_QOD_PRIORITY: Final = Priority.MISSION_CRITICAL
V1_QOD_CLASSES: Final = (TrafficClass.RESPONDER_VIDEO, TrafficClass.RESPONDER_VOICE)
# V1 edge selection aimed to "reduce AI processing delay" for drone streams (app.py:181).
V1_EDGE_CLASSES: Final = (TrafficClass.RESPONDER_VIDEO,)


@dataclass(frozen=True, slots=True, kw_only=True)
class RuleBasedV1Config:
    """``hold_s`` has no V1 counterpart: V1 actions had no duration."""

    hold_s: float
    qod_priority: Priority = V1_QOD_PRIORITY
    qod_classes: tuple[TrafficClass, ...] = V1_QOD_CLASSES
    edge_classes: tuple[TrafficClass, ...] = V1_EDGE_CLASSES

    def __post_init__(self) -> None:
        check_instance("RuleBasedV1Config", "qod_priority", self.qod_priority, Priority)
        check_tuple_of("RuleBasedV1Config", "qod_classes", self.qod_classes, TrafficClass)
        check_tuple_of("RuleBasedV1Config", "edge_classes", self.edge_classes, TrafficClass)
        check_real("RuleBasedV1Config", "hold_s", self.hold_s, minimum=0.0, exclusive_minimum=True)


def legacy_inputs_from_observation(observation: Observation) -> LegacyV1Inputs:
    """Map an observation onto the V1 slider quantities (see module docstring)."""
    video_latencies = [
        f.latency_ms
        for f in observation.flows
        if f.traffic_class is TrafficClass.RESPONDER_VIDEO and f.latency_ms is not None
    ]
    loads = [s.load_ratio for s in observation.stations if s.load_ratio is not None]
    population = observation.estimated_population_at_risk
    return LegacyV1Inputs(
        latency_ms=max(video_latencies) if video_latencies else None,
        congestion_percent=100.0 * max(loads) if loads else None,
        coverage_percent=None,
        civilians=population,
    )


def actions_for_plan(
    plan: LegacyIntentPlan, observation: Observation, config: RuleBasedV1Config
) -> tuple[NetworkAction, ...]:
    """Translate the executable part of a legacy plan into V2 network actions."""
    flows = sorted(observation.flows, key=lambda f: f.flow_id)
    actions: list[NetworkAction] = []
    if LegacyApi.QUALITY_ON_DEMAND in plan.apis:
        actions += [
            PrioritizeFlow(
                flow_id=f.flow_id, priority=config.qod_priority, duration_s=config.hold_s
            )
            for f in flows
            if f.traffic_class in config.qod_classes
        ]
    if LegacyApi.EDGE_SITE_SELECTION in plan.apis:
        stations = {s.station_id: s for s in observation.stations}
        edges = sorted(
            (e for e in observation.edge_servers if e.status is not SiteStatus.FAILED),
            key=lambda e: e.server_id,
        )
        for flow in flows:
            if flow.traffic_class not in config.edge_classes or flow.serving_station_id is None:
                continue
            if not edges:
                break
            anchor = stations[flow.serving_station_id].position
            nearest = min(edges, key=lambda e: (anchor.distance_to(e.position), e.server_id))
            if flow.edge_server_id != nearest.server_id:
                actions.append(AssignEdgeServer(flow_id=flow.flow_id, server_id=nearest.server_id))
    return tuple(actions)


class RuleBasedV1Policy:
    """V1 decision logic (exact where evaluable) with a partial action mapping."""

    name = "rule-based-v1"

    def __init__(self, config: RuleBasedV1Config) -> None:
        if type(config) is not RuleBasedV1Config:
            raise TypeError("config must be a RuleBasedV1Config")
        self.config = config

    def plan(self, observation: Observation) -> LegacyIntentPlan:
        """The legacy intent plan (V1 API names) for one observation."""
        return evaluate_legacy_v1(legacy_inputs_from_observation(observation))

    def decide(self, observation: Observation) -> tuple[NetworkAction, ...]:
        return actions_for_plan(self.plan(observation), observation, self.config)
