"""Replicated experiment runs: the composition of scenario, environment, policies and metrics.

For each replication ``r`` (0-based) the replication seed is
``RandomStreams(root_seed).replication(r).root_seed`` (SHA-256 derivation,
``core.rng``). **Every policy runs with the same replication seed**, so all
policies in a replication see the same exogenous inputs and the same
observation-noise draws (common random numbers). The replication's
exogenous realization (``simulation.realization``) is generated **once,
before any episode**, from the configuration and the replication seed, and
the same object drives every policy's episode. Each episode gets a
**fresh** policy instance built from the configuration, so no state leaks
between episodes.

Ground truth stays here: the network layer's snapshots are adapted into
``metrics.StateSample`` objects, and policies only ever receive
observations inside ``network.run_episode``.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from firenet.core import Priority, RandomStreams
from firenet.experiments.config import ExperimentConfig, build_policy
from firenet.metrics import MetricValue, ServiceClass, StateSample, episode_metrics, validity_ends
from firenet.network import EpisodeResult, NetworkSnapshot, run_episode
from firenet.simulation import ExogenousRealization, generate_realization


@dataclass(frozen=True, slots=True)
class EpisodeRecord:
    """One episode: a policy on one replication seed, with its samples and metrics."""

    policy: str
    replication: int
    seed: int
    result: EpisodeResult
    samples: tuple[StateSample, ...]
    metrics: tuple[MetricValue, ...]


@dataclass(frozen=True, slots=True)
class ExperimentRun:
    config: ExperimentConfig
    root_seed: int
    replication_seeds: tuple[int, ...]
    realizations: tuple[ExogenousRealization, ...]  # one per replication
    episodes: tuple[EpisodeRecord, ...]  # replication-major, then config policy order


def replication_seeds(root_seed: int, replications: int) -> tuple[int, ...]:
    streams = RandomStreams(root_seed)
    return tuple(streams.replication(r).root_seed for r in range(replications))


def samples_from_snapshots(
    snapshots: Sequence[NetworkSnapshot], horizon_s: float
) -> tuple[StateSample, ...]:
    """Adapt network snapshots into metric samples with validity intervals.

    Sample ``k`` holds from its own time until the next sample, and the last
    one until the horizon (a zero-length, terminal interval when it is taken
    at the horizon; a partial one otherwise).
    """
    ends = validity_ends([s.state.time_s for s in snapshots], horizon_s)
    return tuple(
        StateSample(
            state=snapshot.state,
            valid_until_s=end,
            station_utilization=snapshot.station_utilization,
            edge_utilization=snapshot.edge_utilization,
            flow_service={k: ServiceClass(v.value) for k, v in snapshot.flow_service.items()},
        )
        for snapshot, end in zip(snapshots, ends, strict=True)
    )


def base_priorities(config: ExperimentConfig) -> dict[str, Priority]:
    return {f.flow_id: f.priority for f in config.scenario.initial_state.flows}


def realizations_for(
    config: ExperimentConfig, seeds: Sequence[int]
) -> tuple[ExogenousRealization, ...]:
    """The exogenous realization of every replication, from configuration and seeds alone."""
    return tuple(
        generate_realization(
            config.scenario, config.schedule, config.exogenous, replication=r, seed=seed
        )
        for r, seed in enumerate(seeds)
    )


def run_experiment(config: ExperimentConfig, root_seed: int) -> ExperimentRun:
    """Run every configured policy on every replication seed."""
    seeds = replication_seeds(root_seed, config.replications)
    realizations = realizations_for(config, seeds)
    priorities = base_priorities(config)
    episodes = []
    for replication, seed in enumerate(seeds):
        schedule = realizations[replication].schedule()
        for spec in config.policies:
            result = run_episode(
                config.scenario,
                schedule,
                config.environment,
                build_policy(spec),
                seed=seed,
            )
            samples = samples_from_snapshots(result.snapshots, config.scenario.duration_s)
            episodes.append(
                EpisodeRecord(
                    policy=spec.kind,
                    replication=replication,
                    seed=seed,
                    result=result,
                    samples=samples,
                    metrics=episode_metrics(samples, result.events, base_priorities=priorities),
                )
            )
    return ExperimentRun(
        config=config,
        root_seed=root_seed,
        replication_seeds=seeds,
        realizations=realizations,
        episodes=tuple(episodes),
    )
