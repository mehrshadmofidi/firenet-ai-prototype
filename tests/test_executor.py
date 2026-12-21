"""Action executor: effects, rejections, repetition, expiry and edge limits."""

import unittest

from firenet.core import (
    AssignEdgeServer,
    NetworkState,
    PrioritizeFlow,
    Priority,
    ReleaseFlowPriority,
    SiteStatus,
)
from firenet.network import ActionExecutor, RejectionReason
from tests import sim_fixtures as sf


def setup(max_sessions: int = 2) -> tuple[ActionExecutor, NetworkState]:
    state = sf.template(
        [sf.station("bs", 0, 0)],
        [sf.flow(f"f{i}", 10 * i, 0, 1.0) for i in range(4)] + [sf.flow("far", 4_000, 0, 1.0)],
        [sf.edge("e1", 100, 0, max_sessions=max_sessions), sf.edge("e2", 200, 0)],
    )
    return ActionExecutor(state), sf.evaluate(state).state


OK = {"e1": SiteStatus.OPERATIONAL, "e2": SiteStatus.OPERATIONAL}


class PriorityActionTest(unittest.TestCase):
    def test_prioritize_sets_a_hold_with_expiry(self) -> None:
        ex, truth = setup()
        out = ex.apply(
            PrioritizeFlow(flow_id="f0", priority=Priority.HIGH, duration_s=30.0),
            time_s=10.0,
            truth=truth,
            edge_status=OK,
        )
        self.assertEqual((out.applied, out.changed, out.expires_at_s), (True, True, 40.0))
        self.assertEqual(ex.effective_priorities()["f0"], Priority.HIGH)

    def test_repeat_refreshes_last_request_wins(self) -> None:
        ex, truth = setup()
        ex.apply(
            PrioritizeFlow(flow_id="f0", priority=Priority.HIGH, duration_s=30.0),
            time_s=0.0,
            truth=truth,
            edge_status=OK,
        )
        again = ex.apply(
            PrioritizeFlow(flow_id="f0", priority=Priority.HIGH, duration_s=30.0),
            time_s=20.0,
            truth=truth,
            edge_status=OK,
        )
        self.assertEqual((again.changed, again.expires_at_s), (False, 50.0))
        lower = ex.apply(
            PrioritizeFlow(flow_id="f0", priority=Priority.BACKGROUND, duration_s=5.0),
            time_s=21.0,
            truth=truth,
            edge_status=OK,
        )
        self.assertTrue(lower.changed)
        self.assertEqual(ex.holds()["f0"].expires_at_s, 26.0)

    def test_expiry_boundary_and_reversion(self) -> None:
        ex, truth = setup()
        ex.apply(
            PrioritizeFlow(flow_id="f1", priority=Priority.HIGH, duration_s=30.0),
            time_s=0.0,
            truth=truth,
            edge_status=OK,
        )
        self.assertEqual(ex.expire(29.999), ())
        self.assertEqual(ex.expire(30.0), ("f1",))
        self.assertEqual(ex.effective_priorities()["f1"], Priority.STANDARD)
        self.assertEqual(ex.expire(31.0), ())

    def test_release(self) -> None:
        ex, truth = setup()
        rejected = ex.apply(
            ReleaseFlowPriority(flow_id="f0"), time_s=0.0, truth=truth, edge_status=OK
        )
        self.assertEqual(rejected.reason, RejectionReason.NO_ACTIVE_PRIORITY)
        ex.apply(
            PrioritizeFlow(flow_id="f0", priority=Priority.HIGH, duration_s=30.0),
            time_s=0.0,
            truth=truth,
            edge_status=OK,
        )
        released = ex.apply(
            ReleaseFlowPriority(flow_id="f0"), time_s=1.0, truth=truth, edge_status=OK
        )
        self.assertEqual((released.applied, released.changed), (True, True))
        self.assertEqual(ex.holds(), {})

    def test_unknown_flow(self) -> None:
        ex, truth = setup()
        out = ex.apply(
            ReleaseFlowPriority(flow_id="ghost"), time_s=0.0, truth=truth, edge_status=OK
        )
        self.assertEqual(out.reason, RejectionReason.UNKNOWN_FLOW)
        with self.assertRaises(TypeError):
            ex.apply("not an action", time_s=0.0, truth=truth, edge_status=OK)  # type: ignore[arg-type]


class EdgeActionTest(unittest.TestCase):
    def test_capacity_limit_and_move(self) -> None:
        ex, truth = setup(max_sessions=2)
        for flow_id in ("f0", "f1"):
            self.assertTrue(
                ex.apply(
                    AssignEdgeServer(flow_id=flow_id, server_id="e1"),
                    time_s=0.0,
                    truth=truth,
                    edge_status=OK,
                ).applied
            )
        full = ex.apply(
            AssignEdgeServer(flow_id="f2", server_id="e1"), time_s=0.0, truth=truth, edge_status=OK
        )
        self.assertEqual(full.reason, RejectionReason.EDGE_CAPACITY_EXCEEDED)
        same = ex.apply(
            AssignEdgeServer(flow_id="f1", server_id="e1"), time_s=0.0, truth=truth, edge_status=OK
        )
        self.assertEqual((same.applied, same.changed), (True, False))  # repeat is a no-op
        moved = ex.apply(
            AssignEdgeServer(flow_id="f1", server_id="e2"), time_s=0.0, truth=truth, edge_status=OK
        )
        self.assertTrue(moved.changed)
        freed = ex.apply(
            AssignEdgeServer(flow_id="f2", server_id="e1"), time_s=0.0, truth=truth, edge_status=OK
        )
        self.assertTrue(freed.applied)
        self.assertEqual(ex.edge_assignments(), {"f0": "e1", "f1": "e2", "f2": "e1"})

    def test_rejections(self) -> None:
        ex, truth = setup()
        cases = [
            (
                AssignEdgeServer(flow_id="f0", server_id="e9"),
                OK,
                RejectionReason.UNKNOWN_EDGE_SERVER,
            ),
            (
                AssignEdgeServer(flow_id="f0", server_id="e1"),
                {**OK, "e1": SiteStatus.FAILED},
                RejectionReason.EDGE_SERVER_FAILED,
            ),
            (AssignEdgeServer(flow_id="far", server_id="e1"), OK, RejectionReason.FLOW_NOT_SERVED),
        ]
        for action, status, reason in cases:
            with self.subTest(reason=reason):
                out = ex.apply(action, time_s=0.0, truth=truth, edge_status=status)
                self.assertEqual((out.applied, out.reason), (False, reason))

    def test_degraded_edge_accepts(self) -> None:
        ex, truth = setup()
        out = ex.apply(
            AssignEdgeServer(flow_id="f0", server_id="e1"),
            time_s=0.0,
            truth=truth,
            edge_status={**OK, "e1": SiteStatus.DEGRADED},
        )
        self.assertTrue(out.applied)

    def test_failure_releases_reservations(self) -> None:
        ex, truth = setup()
        for flow_id, server in (("f0", "e1"), ("f1", "e1"), ("f2", "e2")):
            ex.apply(
                AssignEdgeServer(flow_id=flow_id, server_id=server),
                time_s=0.0,
                truth=truth,
                edge_status=OK,
            )
        self.assertEqual(ex.release_edge_server("e1"), ("f0", "f1"))
        self.assertEqual(ex.edge_assignments(), {"f2": "e2"})

    def test_initial_assignments_come_from_the_template(self) -> None:
        state = sf.two_cell_template()
        served = sf.evaluate(state, assignments={"near-a": "edge-x"}).state
        self.assertEqual(ActionExecutor(served).edge_assignments(), {"near-a": "edge-x"})


if __name__ == "__main__":
    unittest.main()
