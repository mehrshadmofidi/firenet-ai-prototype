"""Action executor: validates network actions and applies their effects.

The executor holds **control state**: priority holds (a priority with an
expiry time) and edge-server reservations. It never computes performance.
Effects reach the ground truth only through
:func:`firenet.network.model.evaluate_network`, which reads the effective
priorities and reservations.

Rules:

- ``PrioritizeFlow`` sets a hold until ``time + duration_s``. Repeating it
  replaces the earlier hold: the last request wins, for both level and expiry.
- ``ReleaseFlowPriority`` removes an active hold. Without one it is rejected.
- A hold expires at the first decision epoch whose time is ``>= expiry``
  (epoch granularity, see ``docs/simulation_model.md``).
- ``AssignEdgeServer`` reserves a session on a non-failed edge server for
  a currently served flow. Moving to another server frees the old session.
  Assigning the same server again is accepted with ``changed = False``.
  A full server (``max_sessions`` reservations by other flows) rejects it.
- When an edge server fails, all its reservations are released.
- Actions take effect immediately for control state. The ground truth
  reflects them from the next state evaluation.
"""

from dataclasses import dataclass
from enum import StrEnum

from firenet.core import (
    ACTION_TYPES,
    AssignEdgeServer,
    NetworkAction,
    NetworkState,
    PrioritizeFlow,
    Priority,
    ReleaseFlowPriority,
    SiteStatus,
)
from firenet.core._checks import check_real
from firenet.simulation.clock import deadline_s


class RejectionReason(StrEnum):
    UNOBSERVED_REFERENCE = "unobserved_reference"
    UNKNOWN_FLOW = "unknown_flow"
    UNKNOWN_EDGE_SERVER = "unknown_edge_server"
    NO_ACTIVE_PRIORITY = "no_active_priority"
    EDGE_SERVER_FAILED = "edge_server_failed"
    EDGE_CAPACITY_EXCEEDED = "edge_capacity_exceeded"
    FLOW_NOT_SERVED = "flow_not_served"


@dataclass(frozen=True, slots=True)
class PriorityHold:
    priority: Priority
    expires_at_s: float


@dataclass(frozen=True, slots=True)
class ActionOutcome:
    """Result of one action.

    ``changed`` is true when the flow's effective priority or edge
    reservation changed. ``expires_at_s`` is the hold expiry for an applied
    ``PrioritizeFlow`` and ``None`` otherwise.
    """

    applied: bool
    changed: bool
    reason: RejectionReason | None
    expires_at_s: float | None

    @classmethod
    def rejected(cls, reason: RejectionReason) -> "ActionOutcome":
        return cls(applied=False, changed=False, reason=reason, expires_at_s=None)


class ActionExecutor:
    """Control state for one episode. Iteration orders are sorted by id."""

    __slots__ = ("_assignments", "_base_priority", "_holds", "_max_sessions")

    def __init__(self, template: NetworkState) -> None:
        self._base_priority = {f.flow_id: f.priority for f in template.flows}
        self._max_sessions = {e.server_id: e.max_sessions for e in template.edge_servers}
        self._holds: dict[str, PriorityHold] = {}
        self._assignments: dict[str, str] = {
            f.flow_id: f.edge_server_id for f in template.flows if f.edge_server_id is not None
        }

    def effective_priorities(self) -> dict[str, Priority]:
        return {
            flow_id: hold.priority if (hold := self._holds.get(flow_id)) else base
            for flow_id, base in sorted(self._base_priority.items())
        }

    def edge_assignments(self) -> dict[str, str]:
        return dict(sorted(self._assignments.items()))

    def holds(self) -> dict[str, PriorityHold]:
        return dict(sorted(self._holds.items()))

    def expire(self, time_s: float) -> tuple[str, ...]:
        """Remove holds with ``expires_at_s <= time_s``; return their flow ids, sorted."""
        check_real("expire", "time_s", time_s, minimum=0.0)
        expired = tuple(sorted(f for f, h in self._holds.items() if h.expires_at_s <= time_s))
        for flow_id in expired:
            del self._holds[flow_id]
        return expired

    def release_edge_server(self, server_id: str) -> tuple[str, ...]:
        """Drop all reservations on ``server_id``; return their flow ids, sorted."""
        released = tuple(sorted(f for f, s in self._assignments.items() if s == server_id))
        for flow_id in released:
            del self._assignments[flow_id]
        return released

    def apply(
        self,
        action: NetworkAction,
        *,
        time_s: float,
        truth: NetworkState,
        edge_status: dict[str, SiteStatus],
    ) -> ActionOutcome:
        """Validate ``action`` against ground truth at ``time_s`` and apply it."""
        check_real("apply", "time_s", time_s, minimum=0.0)
        if type(action) not in ACTION_TYPES:
            raise TypeError(f"not a network action: {type(action).__name__}")
        if action.flow_id not in self._base_priority:
            return ActionOutcome.rejected(RejectionReason.UNKNOWN_FLOW)
        before = self.effective_priorities()[action.flow_id]

        if isinstance(action, PrioritizeFlow):
            expires = deadline_s(time_s, action.duration_s)
            self._holds[action.flow_id] = PriorityHold(action.priority, expires)
            changed = self.effective_priorities()[action.flow_id] != before
            return ActionOutcome(applied=True, changed=changed, reason=None, expires_at_s=expires)

        if isinstance(action, ReleaseFlowPriority):
            if action.flow_id not in self._holds:
                return ActionOutcome.rejected(RejectionReason.NO_ACTIVE_PRIORITY)
            del self._holds[action.flow_id]
            changed = self.effective_priorities()[action.flow_id] != before
            return ActionOutcome(applied=True, changed=changed, reason=None, expires_at_s=None)

        return self._assign(action, truth=truth, edge_status=edge_status)

    def _assign(
        self, action: AssignEdgeServer, *, truth: NetworkState, edge_status: dict[str, SiteStatus]
    ) -> ActionOutcome:
        server_id = action.server_id
        if server_id not in self._max_sessions:
            return ActionOutcome.rejected(RejectionReason.UNKNOWN_EDGE_SERVER)
        if edge_status[server_id] is SiteStatus.FAILED:
            return ActionOutcome.rejected(RejectionReason.EDGE_SERVER_FAILED)
        flow = next(f for f in truth.flows if f.flow_id == action.flow_id)
        if flow.serving_station_id is None:
            return ActionOutcome.rejected(RejectionReason.FLOW_NOT_SERVED)
        if self._assignments.get(action.flow_id) == server_id:
            return ActionOutcome(applied=True, changed=False, reason=None, expires_at_s=None)
        others = sum(
            1 for f, s in self._assignments.items() if s == server_id and f != action.flow_id
        )
        if others >= self._max_sessions[server_id]:
            return ActionOutcome.rejected(RejectionReason.EDGE_CAPACITY_EXCEEDED)
        self._assignments[action.flow_id] = server_id
        return ActionOutcome(applied=True, changed=True, reason=None, expires_at_s=None)
