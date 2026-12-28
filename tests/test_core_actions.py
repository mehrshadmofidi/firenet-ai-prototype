"""Network actions and the observation-reference guard."""

import unittest

from firenet.core import (
    AssignEdgeServer,
    PrioritizeFlow,
    Priority,
    ReleaseFlowPriority,
    ValidationError,
    check_action_references,
)
from tests import core_fixtures as fx


class ActionTest(unittest.TestCase):
    def test_valid_actions(self) -> None:
        PrioritizeFlow(flow_id="f1", priority=Priority.MISSION_CRITICAL, duration_s=0.001)
        ReleaseFlowPriority(flow_id="f1")
        AssignEdgeServer(flow_id="f1", server_id="edge-1")

    def test_prioritize_requires_positive_duration_and_enum_priority(self) -> None:
        with self.assertRaises(ValidationError):
            PrioritizeFlow(flow_id="f1", priority=Priority.HIGH, duration_s=0.0)
        with self.assertRaises(ValidationError):
            PrioritizeFlow(flow_id="f1", priority=3, duration_s=1.0)  # type: ignore[arg-type]

    def test_identifiers_are_validated(self) -> None:
        with self.assertRaises(ValidationError):
            AssignEdgeServer(flow_id="f1", server_id="")

    def test_references_must_be_observed(self) -> None:
        observation = fx.observation()
        check_action_references(ReleaseFlowPriority(flow_id="drone-video-1"), observation)
        check_action_references(
            AssignEdgeServer(flow_id="drone-video-1", server_id="edge-1"), observation
        )
        with self.assertRaisesRegex(ValidationError, "not observed"):
            check_action_references(ReleaseFlowPriority(flow_id="alert-1"), observation)
        with self.assertRaisesRegex(ValidationError, "server_id"):
            check_action_references(
                AssignEdgeServer(flow_id="drone-video-1", server_id="edge-2"), observation
            )


if __name__ == "__main__":
    unittest.main()
