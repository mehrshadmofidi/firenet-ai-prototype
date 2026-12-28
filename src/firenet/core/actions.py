"""Network actions a policy may request.

Actions are technology-neutral intents. Mapping them to concrete CAMARA
calls (for example a Quality-on-Demand session) is the job of the
``camara`` layer in Phase 3; nothing here claims conformance to a CAMARA
specification.

The environment decides whether and how an action takes effect. An action
is a request, not a state change.
"""

from dataclasses import dataclass
from typing import Final

from firenet.core._checks import check_identifier, check_instance, check_real, fail
from firenet.core.enums import Priority
from firenet.core.observation import Observation


@dataclass(frozen=True, slots=True, kw_only=True)
class PrioritizeFlow:
    """Raise or lower a flow's priority for ``duration_s`` seconds."""

    flow_id: str
    priority: Priority
    duration_s: float

    def __post_init__(self) -> None:
        check_identifier("PrioritizeFlow", "flow_id", self.flow_id)
        check_instance("PrioritizeFlow", "priority", self.priority, Priority)
        check_real(
            "PrioritizeFlow", "duration_s", self.duration_s, minimum=0.0, exclusive_minimum=True
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ReleaseFlowPriority:
    """End an earlier ``PrioritizeFlow`` before it expires."""

    flow_id: str

    def __post_init__(self) -> None:
        check_identifier("ReleaseFlowPriority", "flow_id", self.flow_id)


@dataclass(frozen=True, slots=True, kw_only=True)
class AssignEdgeServer:
    """Move a flow's processing to an edge server."""

    flow_id: str
    server_id: str

    def __post_init__(self) -> None:
        check_identifier("AssignEdgeServer", "flow_id", self.flow_id)
        check_identifier("AssignEdgeServer", "server_id", self.server_id)


type NetworkAction = PrioritizeFlow | ReleaseFlowPriority | AssignEdgeServer

ACTION_TYPES: Final = (PrioritizeFlow, ReleaseFlowPriority, AssignEdgeServer)


def check_action_references(action: NetworkAction, observation: Observation) -> None:
    """Reject actions that name entities the policy cannot observe.

    This is a leakage guard: a policy that targets an identifier absent from
    its observation must have obtained it some other way.
    """
    if type(action) not in ACTION_TYPES or type(observation) is not Observation:
        raise fail("check_action_references", "inputs", "expected a network action and Observation")
    if action.flow_id not in observation.flow_ids:
        raise fail(type(action).__name__, "flow_id", f"{action.flow_id!r} is not observed")
    if isinstance(action, AssignEdgeServer) and action.server_id not in observation.edge_server_ids:
        raise fail("AssignEdgeServer", "server_id", f"{action.server_id!r} is not observed")
