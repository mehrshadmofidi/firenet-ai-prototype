"""Observation model: what a policy can measure about the ground truth.

:meth:`ObservationModel.observe` turns one *delivered* ground-truth
snapshot into an :class:`~firenet.core.Observation`:

- **Delay.** The environment passes the newest snapshot sampled at or
  before ``decision_time - measurement_delay_s``, so ``measured_at_s`` is
  the snapshot time and nothing from the future is visible.
- **Noise.** Latency and throughput get multiplicative log-normal noise
  ``x * exp(sigma * z)`` (positive, no clipping). Ratios (station load,
  edge utilization, loss) get additive Gaussian noise clipped to [0, 1].
  Positions get isotropic Gaussian noise in metres. The population estimate
  is ``round(N * exp(sigma * z))``.
- **Missing data.** Each measured value is independently replaced by
  ``None`` with probability ``missing_probability``.
- **Hidden.** Demand, capacities, coverage radii, edge limits and delays,
  and exact positions are never copied into an observation.
- **Incident.** The incident is reported once
  ``start_s + incident_detection_delay_s <= measured_at_s``, and so is the
  noisy population estimate. The reported geometry is exact in Phase 1C.

**Common random numbers.** Every call draws the same number of uniforms
in a fixed order (population, then stations, edge servers and flows sorted
by id, with a fixed number of draws per field), whether or not a value is
present, missing or needed. The draw sequence therefore depends only on
the scenario structure and the observation times, never on what a policy
did, so different policies see identical noise realisations.

Normal variates come from the Box-Muller transform on ``random()``,
because only ``random()`` is guaranteed stable across Python versions.
"""

import math
import random
from dataclasses import dataclass
from typing import Final

from firenet.core import (
    EmergencyScenario,
    Observation,
    ObservedEdgeServer,
    ObservedFlow,
    ObservedStation,
    Position,
    RandomStreams,
)
from firenet.core._checks import check_real  # internal helper shared within firenet
from firenet.network.model import NetworkSnapshot
from firenet.simulation.clock import deadline_s

OBSERVATION_STREAM: Final = "observation"
# Sanity bound on log-normal sigmas. It keeps exp(sigma * z) finite
# (|z| < 8.6 for 53-bit uniforms) and is not a research parameter.
MAX_LOG_SIGMA: Final = 10.0


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationModelParameters:
    """There are no defaults: each value is an explicit modelling choice."""

    measurement_delay_s: float
    incident_detection_delay_s: float
    latency_noise_sigma: float
    throughput_noise_sigma: float
    ratio_noise_sd: float
    position_noise_m: float
    population_noise_sigma: float
    missing_probability: float

    def __post_init__(self) -> None:
        owner = "ObservationModelParameters"
        check_real(owner, "measurement_delay_s", self.measurement_delay_s, minimum=0.0)
        check_real(
            owner, "incident_detection_delay_s", self.incident_detection_delay_s, minimum=0.0
        )
        for name in ("latency_noise_sigma", "throughput_noise_sigma", "population_noise_sigma"):
            check_real(owner, name, getattr(self, name), minimum=0.0, maximum=MAX_LOG_SIGMA)
        check_real(owner, "ratio_noise_sd", self.ratio_noise_sd, minimum=0.0, maximum=1.0)
        # Positive by design: exact device positions are ground truth.
        check_real(
            owner, "position_noise_m", self.position_noise_m, minimum=0.0, exclusive_minimum=True
        )
        check_real(owner, "missing_probability", self.missing_probability, minimum=0.0, maximum=1.0)


class _Draws:
    """Fixed-count draws from one generator, using ``random()`` only."""

    __slots__ = ("_rng",)

    def __init__(self, rng: random.Random) -> None:
        self._rng = rng

    def missing(self, probability: float) -> bool:
        return self._rng.random() < probability  # exactly 1 draw

    def normal(self) -> float:
        """Standard normal by Box-Muller: exactly 2 draws."""
        u1 = 1.0 - self._rng.random()  # in (0, 1], so log() is finite
        u2 = self._rng.random()
        return math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)


def _log_normal(value: float, sigma: float, z: float) -> float:
    return value * math.exp(sigma * z)


def _clip_ratio(value: float) -> float:
    return min(max(value, 0.0), 1.0)


class ObservationModel:
    """Builds policy observations from delivered ground-truth snapshots."""

    __slots__ = ("_draws", "_params", "_scenario")

    def __init__(
        self,
        params: ObservationModelParameters,
        scenario: EmergencyScenario,
        streams: RandomStreams,
    ) -> None:
        self._params = params
        self._scenario = scenario
        self._draws = _Draws(streams.stream(OBSERVATION_STREAM))

    def observe(self, decision_time_s: float, snapshot: NetworkSnapshot) -> Observation:
        """Observation at ``decision_time_s`` built from ``snapshot`` alone."""
        p, d = self._params, self._draws
        state = snapshot.state
        measured_at = state.time_s
        check_real("observe", "decision_time_s", decision_time_s, minimum=0.0)
        if measured_at > decision_time_s:
            raise ValueError("ObservationModel.observe: snapshot is from the future")

        if deadline_s(measured_at, p.measurement_delay_s) > decision_time_s + 1e-9:
            raise ValueError("ObservationModel.observe: snapshot has not arrived")
        incident = self._scenario.incident
        detected = deadline_s(incident.start_s, p.incident_detection_delay_s) <= measured_at
        population_missing = d.missing(p.missing_probability)
        population_z = d.normal()
        population = None
        if detected and not population_missing:
            noisy = _log_normal(
                self._scenario.population_at_risk, p.population_noise_sigma, population_z
            )
            population = max(round(noisy), 0)

        stations = []
        for station in sorted(state.base_stations, key=lambda s: s.station_id):
            missing, z = d.missing(p.missing_probability), d.normal()
            true_load = snapshot.station_utilization[station.station_id]
            load = (
                None
                if missing or true_load is None
                else _clip_ratio(true_load + p.ratio_noise_sd * z)
            )
            stations.append(
                ObservedStation(
                    station_id=station.station_id,
                    position=station.position,  # fixed infrastructure location, public
                    status=station.status,
                    load_ratio=load,
                )
            )

        edges = []
        for server in sorted(state.edge_servers, key=lambda e: e.server_id):
            missing, z = d.missing(p.missing_probability), d.normal()
            true_use = snapshot.edge_utilization[server.server_id]
            use = (
                None
                if missing or true_use is None
                else _clip_ratio(true_use + p.ratio_noise_sd * z)
            )
            edges.append(
                ObservedEdgeServer(
                    server_id=server.server_id,
                    position=server.position,
                    status=server.status,
                    utilization_ratio=use,
                )
            )

        flows = []
        for flow in sorted(state.flows, key=lambda f: f.flow_id):
            latency_missing, latency_z = d.missing(p.missing_probability), d.normal()
            throughput_missing, throughput_z = d.missing(p.missing_probability), d.normal()
            loss_missing, loss_z = d.missing(p.missing_probability), d.normal()
            dx, dy = d.normal(), d.normal()
            served = flow.serving_station_id is not None
            flows.append(
                ObservedFlow(
                    flow_id=flow.flow_id,
                    traffic_class=flow.traffic_class,
                    priority=flow.priority,
                    latency_budget_ms=flow.latency_budget_ms,
                    serving_station_id=flow.serving_station_id,
                    edge_server_id=flow.edge_server_id,
                    latency_ms=(
                        _log_normal(flow.latency_ms, p.latency_noise_sigma, latency_z)
                        if served and flow.latency_ms is not None and not latency_missing
                        else None
                    ),
                    throughput_mbps=(
                        None
                        if throughput_missing
                        else _log_normal(
                            flow.throughput_mbps, p.throughput_noise_sigma, throughput_z
                        )
                    ),
                    loss_ratio=(
                        None
                        if loss_missing
                        else _clip_ratio(flow.loss_ratio + p.ratio_noise_sd * loss_z)
                    ),
                    approximate_position=Position(
                        x_m=flow.source_position.x_m + p.position_noise_m * dx,
                        y_m=flow.source_position.y_m + p.position_noise_m * dy,
                    ),
                )
            )

        return Observation(
            time_s=decision_time_s,
            measured_at_s=measured_at,
            incident=incident if detected else None,
            estimated_population_at_risk=population,
            stations=tuple(stations),
            edge_servers=tuple(edges),
            flows=tuple(flows),
        )


DRAWS_PER_OBSERVATION_FIXED: Final = 3  # population: missing + normal
DRAWS_PER_STATION: Final = 3
DRAWS_PER_EDGE_SERVER: Final = 3
DRAWS_PER_FLOW: Final = 13  # 3 x (missing + normal) + 2 position normals


def draws_per_observation(n_stations: int, n_edge_servers: int, n_flows: int) -> int:
    """Number of ``random()`` calls one :meth:`ObservationModel.observe` makes."""
    return (
        DRAWS_PER_OBSERVATION_FIXED
        + DRAWS_PER_STATION * n_stations
        + DRAWS_PER_EDGE_SERVER * n_edge_servers
        + DRAWS_PER_FLOW * n_flows
    )
