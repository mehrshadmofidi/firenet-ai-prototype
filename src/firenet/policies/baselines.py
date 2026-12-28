"""Baseline policies that do not react to network measurements."""

from collections.abc import Mapping
from types import MappingProxyType

from firenet.core import NetworkAction, Observation, PrioritizeFlow, Priority, TrafficClass
from firenet.core._checks import check_real  # internal helper shared within firenet


class NoOpPolicy:
    """Never acts. The reference for "no network control"."""

    name = "no-op"

    def decide(self, observation: Observation) -> tuple[NetworkAction, ...]:
        del observation
        return ()


class StaticPriorityPolicy:
    """Fixed class-to-priority mapping, refreshed at every decision.

    For each observed flow whose traffic class is in ``class_priorities``
    (in flow-id order), it requests that priority for ``hold_s`` seconds.
    Refreshing every epoch keeps the hold alive as long as ``hold_s``
    exceeds the decision interval. The mapping and ``hold_s`` are
    configuration, not learned or measured values. The policy ignores all
    performance measurements.
    """

    name = "static-priority"

    def __init__(self, class_priorities: Mapping[TrafficClass, Priority], hold_s: float) -> None:
        for traffic_class, priority in class_priorities.items():
            if type(traffic_class) is not TrafficClass or type(priority) is not Priority:
                raise TypeError("class_priorities must map TrafficClass to Priority")
        check_real("StaticPriorityPolicy", "hold_s", hold_s, minimum=0.0, exclusive_minimum=True)
        self.class_priorities = MappingProxyType(dict(class_priorities))
        self.hold_s = hold_s

    def decide(self, observation: Observation) -> tuple[NetworkAction, ...]:
        return tuple(
            PrioritizeFlow(
                flow_id=flow.flow_id,
                priority=self.class_priorities[flow.traffic_class],
                duration_s=self.hold_s,
            )
            for flow in sorted(observation.flows, key=lambda f: f.flow_id)
            if flow.traffic_class in self.class_priorities
        )
