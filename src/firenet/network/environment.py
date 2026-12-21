"""Headless network environment: one closed-loop episode on a SimPy clock.

Timeline (every instant is a multiple of 1 ms, see ``simulation.clock``):

1. ``scenario_started`` at t = 0.
2. Exogenous site-status changes at their scheduled times (rank 0).
3. Decision epochs at ``t_k = k * decision_interval_s`` for
   ``t_k <= duration_s`` (rank 1). At each epoch:

   a. expire priority holds with ``expires_at_s <= t_k``;
   b. evaluate the network model -> ground-truth snapshot at ``t_k``;
   c. if a snapshot sampled at or before ``t_k - measurement_delay_s``
      exists, build an observation from the newest such snapshot, call the
      policy, and execute its actions in the order returned.

4. ``scenario_ended`` at ``duration_s`` (rank 2).

Actions taken at ``t_k`` change control state immediately and are visible
in ground truth from ``t_{k+1}``. Exogenous inputs (scenario, schedule,
observation-noise draw sequence) do not depend on the policy, so baselines
compared on the same scenario and seed receive equivalent inputs.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from typing import Final

from firenet.core import (
    ACTION_TYPES,
    EmergencyScenario,
    EventKind,
    NetworkAction,
    Observation,
    Policy,
    RandomStreams,
    ReleaseFlowPriority,
    SimulationEvent,
    SiteStatus,
    ValidationError,
    check_action_references,
    fingerprint,
    to_json_dict,
)
from firenet.core._checks import check_identifier, check_instance, check_real
from firenet.network.executor import ActionExecutor, ActionOutcome, RejectionReason
from firenet.network.model import NetworkModelParameters, NetworkSnapshot, evaluate_network
from firenet.network.observation_model import ObservationModel, ObservationModelParameters
from firenet.network.trace import (
    ActionOrigin,
    action_payload,
    observation_payload,
    payload,
    trace_fingerprint,
)
from firenet.simulation import ExogenousSchedule, SiteKind, SiteStatusChange
from firenet.simulation.clock import TimelineItem, run_timeline, to_ticks

_RANK_START: Final = -1
_RANK_EXOGENOUS: Final = 0
_RANK_EPOCH: Final = 1
_RANK_END: Final = 2


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvironmentConfig:
    """Everything that parameterises an episode apart from scenario, schedule, policy and seed."""

    decision_interval_s: float
    network: NetworkModelParameters
    observation: ObservationModelParameters

    def __post_init__(self) -> None:
        owner = "EnvironmentConfig"
        check_real(
            owner,
            "decision_interval_s",
            self.decision_interval_s,
            minimum=0.0,
            exclusive_minimum=True,
        )
        check_instance(owner, "network", self.network, NetworkModelParameters)
        check_instance(owner, "observation", self.observation, ObservationModelParameters)
        to_ticks(self.decision_interval_s, owner=owner, field="decision_interval_s")
        to_ticks(self.observation.measurement_delay_s, owner=owner, field="measurement_delay_s")


@dataclass(frozen=True, slots=True)
class EpisodeResult:
    """Trace events and ground-truth snapshots of one episode (one per epoch)."""

    policy_name: str
    seed: int
    events: tuple[SimulationEvent, ...]
    snapshots: tuple[NetworkSnapshot, ...]

    @property
    def trace_fingerprint(self) -> str:
        return trace_fingerprint(self.events)


class _Episode:
    def __init__(
        self,
        scenario: EmergencyScenario,
        schedule: ExogenousSchedule,
        config: EnvironmentConfig,
        policy: Policy,
        seed: int,
    ) -> None:
        check_instance("run_episode", "scenario", scenario, EmergencyScenario)
        check_instance("run_episode", "schedule", schedule, ExogenousSchedule)
        check_instance("run_episode", "config", config, EnvironmentConfig)
        check_identifier("run_episode", "policy.name", policy.name)
        schedule.check_against(scenario)
        self.scenario, self.schedule, self.config = scenario, schedule, config
        self.policy, self.seed = policy, seed
        streams = RandomStreams(seed)
        self.observer = ObservationModel(config.observation, scenario, streams)
        template = scenario.initial_state
        self.executor = ActionExecutor(template)
        self.station_status = {s.station_id: s.status for s in template.base_stations}
        self.edge_status = {e.server_id: e.status for e in template.edge_servers}
        # Initial reservations come from served flows in the template. The core
        # NetworkState invariant already forbids a reservation on a failed edge server.
        self.events: list[SimulationEvent] = []
        self.snapshots: list[NetworkSnapshot] = []
        self.snapshot_ticks: list[int] = []
        self.epoch = 0
        self.decisions = 0
        self.incident_reported = False
        self.delay_ticks = to_ticks(
            config.observation.measurement_delay_s, owner="EnvironmentConfig", field="delay"
        )

    # -- trace ---------------------------------------------------------------
    def emit(self, time_s: float, kind: EventKind, entity_id: str | None, **fields: object) -> None:
        self.events.append(
            SimulationEvent(
                sequence=len(self.events),
                time_s=time_s,
                kind=kind,
                entity_id=entity_id,
                payload=payload(**fields),
            )
        )

    # -- timeline actions ----------------------------------------------------
    def start(self, time_s: float) -> None:
        self.emit(
            time_s,
            EventKind.SCENARIO_STARTED,
            self.scenario.scenario_id,
            scenario_id=self.scenario.scenario_id,
            scenario_fingerprint=fingerprint(self.scenario),
            schedule_fingerprint=fingerprint(self.schedule),
            config_fingerprint=fingerprint(self.config),
            config=to_json_dict(self.config),
            seed=self.seed,
            policy=self.policy.name,
        )

    def site_change(self, change: SiteStatusChange, time_s: float) -> None:
        statuses = (
            self.station_status if change.site_kind is SiteKind.BASE_STATION else self.edge_status
        )
        previous = statuses[change.site_id]
        statuses[change.site_id] = change.status
        released: tuple[str, ...] = ()
        if change.site_kind is SiteKind.EDGE_SERVER and change.status is SiteStatus.FAILED:
            released = self.executor.release_edge_server(change.site_id)
        self.emit(
            time_s,
            EventKind.SITE_STATUS_CHANGED,
            change.site_id,
            site_kind=change.site_kind,
            previous_status=previous,
            status=change.status,
            released_flow_ids=list(released),
        )

    def decision_epoch(self, time_s: float) -> None:
        epoch = self.epoch
        self.epoch += 1
        before = self.executor.effective_priorities()
        expired = self.executor.expire(time_s)
        effective = self.executor.effective_priorities()
        for flow_id in expired:
            self.emit(
                time_s,
                EventKind.ACTION_APPLIED,
                flow_id,
                epoch=epoch,
                origin=ActionOrigin.EXPIRY,
                action=action_payload(ReleaseFlowPriority(flow_id=flow_id)),
                changed=before[flow_id] != effective[flow_id],
                expires_at_s=None,
            )
        snapshot = evaluate_network(
            self.scenario.initial_state,
            time_s=time_s,
            station_status=self.station_status,
            edge_status=self.edge_status,
            priorities=effective,
            edge_assignments=self.executor.edge_assignments(),
            params=self.config.network,
        )
        now_tick = to_ticks(time_s, owner="epoch", field="time_s")
        self.snapshots.append(snapshot)
        self.snapshot_ticks.append(now_tick)

        delivered = self._delivered_snapshot(now_tick)
        if delivered is None:
            return  # no measurement has arrived yet; the policy is not consulted
        observation = self.observer.observe(time_s, delivered)
        if observation.incident is not None and not self.incident_reported:
            self.incident_reported = True
            self.emit(
                time_s,
                EventKind.INCIDENT_DETECTED,
                None,
                reported_start_s=float(observation.incident.start_s),
                measured_at_s=observation.measured_at_s,
            )
        self.emit(
            time_s,
            EventKind.OBSERVATION_EMITTED,
            None,
            epoch=epoch,
            observation=observation_payload(observation),
        )
        self.decisions += 1
        for action in self._decide(observation):
            self._execute(action, observation, snapshot, epoch, time_s)

    def end(self, time_s: float) -> None:
        self.emit(
            time_s,
            EventKind.SCENARIO_ENDED,
            self.scenario.scenario_id,
            epochs=self.epoch,
            decisions=self.decisions,
        )

    # -- helpers -------------------------------------------------------------
    def _delivered_snapshot(self, now_tick: int) -> NetworkSnapshot | None:
        cutoff = now_tick - self.delay_ticks
        delivered = None
        for tick, snapshot in zip(self.snapshot_ticks, self.snapshots, strict=True):
            if tick <= cutoff:
                delivered = snapshot
        return delivered

    def _decide(self, observation: Observation) -> Sequence[NetworkAction]:
        actions = self.policy.decide(observation)
        if type(actions) not in (tuple, list):
            raise TypeError(f"policy {self.policy.name!r} must return a tuple or list of actions")
        for action in actions:
            if type(action) not in ACTION_TYPES:
                raise TypeError(
                    f"policy {self.policy.name!r} returned {type(action).__name__}, "
                    "not a network action"
                )
        return actions

    def _execute(
        self,
        action: NetworkAction,
        observation: Observation,
        snapshot: NetworkSnapshot,
        epoch: int,
        time_s: float,
    ) -> None:
        envelope = action_payload(action)
        self.emit(time_s, EventKind.ACTION_REQUESTED, action.flow_id, epoch=epoch, action=envelope)
        try:
            check_action_references(action, observation)
        except ValidationError:
            outcome = ActionOutcome.rejected(RejectionReason.UNOBSERVED_REFERENCE)
        else:
            outcome = self.executor.apply(
                action, time_s=time_s, truth=snapshot.state, edge_status=self.edge_status
            )
        if outcome.applied:
            self.emit(
                time_s,
                EventKind.ACTION_APPLIED,
                action.flow_id,
                epoch=epoch,
                origin=ActionOrigin.POLICY,
                action=envelope,
                changed=outcome.changed,
                expires_at_s=outcome.expires_at_s,
            )
        else:
            self.emit(
                time_s,
                EventKind.ACTION_REJECTED,
                action.flow_id,
                epoch=epoch,
                action=envelope,
                reason=outcome.reason,
            )


def run_episode(
    scenario: EmergencyScenario,
    schedule: ExogenousSchedule,
    config: EnvironmentConfig,
    policy: Policy,
    *,
    seed: int,
) -> EpisodeResult:
    """Run one closed-loop episode and return its trace and ground truth."""
    episode = _Episode(scenario, schedule, config, policy, seed)
    duration_ticks = to_ticks(scenario.duration_s, owner="EmergencyScenario", field="duration_s")
    interval_ticks = to_ticks(
        config.decision_interval_s, owner="EnvironmentConfig", field="decision_interval_s"
    )
    items = [TimelineItem(0, _RANK_START, 0, episode.start)]
    for order, change in enumerate(schedule.site_changes):
        tick = to_ticks(change.time_s, owner="SiteStatusChange", field="time_s")
        items.append(
            TimelineItem(tick, _RANK_EXOGENOUS, order, partial(episode.site_change, change))
        )
    items += [
        TimelineItem(k * interval_ticks, _RANK_EPOCH, k, episode.decision_epoch)
        for k in range(duration_ticks // interval_ticks + 1)
    ]
    items.append(TimelineItem(duration_ticks, _RANK_END, 0, episode.end))
    run_timeline(items)
    return EpisodeResult(
        policy_name=policy.name,
        seed=seed,
        events=tuple(episode.events),
        snapshots=tuple(episode.snapshots),
    )
