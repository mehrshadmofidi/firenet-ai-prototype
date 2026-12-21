"""Minimal headless demonstration (Phase 1C). NOT the Phase 1D experiment runner.

Runs the three baseline policies on the synthetic wildfire scenario with
one seed and prints raw facts from each episode: action counts, the trace
fingerprint and the ground truth of the responder flows at the final
epoch. There is no KPI aggregation, no replication and no statistics.

ALL PARAMETERS BELOW ARE ILLUSTRATIVE (see ``ILLUSTRATIVE_PARAMETER_NOTES``).
Output describes this model under these assumptions, not a real network.

Run with: ``uv run python -m firenet.experiments.demo [--seed N]``
"""

import argparse
from collections import Counter
from typing import Final

from firenet.core import EventKind, Policy, Priority, TrafficClass
from firenet.network import (
    EnvironmentConfig,
    EpisodeResult,
    NetworkModelParameters,
    ObservationModelParameters,
    run_episode,
)
from firenet.policies import (
    NoOpPolicy,
    RuleBasedV1Config,
    RuleBasedV1Policy,
    StaticPriorityPolicy,
)
from firenet.simulation import ScenarioBundle, synthetic_wildfire

ILLUSTRATIVE_PARAMETER_NOTES: Final = (
    "mean_packet_size_bits=12000: 1500-byte packets (a common Ethernet MTU); real traffic "
    "mixes are smaller on average.",
    "radio_access_delay_ms=10: an illustrative order of magnitude for cellular user-plane "
    "access; not a 3GPP requirement.",
    "buffer_delay_limit_ms=200: illustrative buffer sizing (200 ms of queued traffic).",
    "remote_server_delay_ms=30: illustrative one-way delay to a distant data centre.",
    "degraded_capacity_factor=0.5: a degraded site keeps half its capacity; illustrative.",
    "measurement_delay_s=30 and incident_detection_delay_s=60: illustrative reporting lags.",
    "Noise (latency sigma 0.10, throughput sigma 0.05, ratio sd 0.02, position 50 m, "
    "population sigma 0.20) and missing_probability=0.05: illustrative.",
    "decision_interval_s=30 and hold_s=90: illustrative; holds outlast two decision epochs.",
    "StaticPriority mapping (voice/video -> MISSION_CRITICAL, data/alerts -> HIGH): an "
    "illustrative operator configuration.",
)


def illustrative_config() -> EnvironmentConfig:
    return EnvironmentConfig(
        decision_interval_s=30.0,
        network=NetworkModelParameters(
            mean_packet_size_bits=12_000.0,
            radio_access_delay_ms=10.0,
            buffer_delay_limit_ms=200.0,
            remote_server_delay_ms=30.0,
            degraded_capacity_factor=0.5,
        ),
        observation=ObservationModelParameters(
            measurement_delay_s=30.0,
            incident_detection_delay_s=60.0,
            latency_noise_sigma=0.10,
            throughput_noise_sigma=0.05,
            ratio_noise_sd=0.02,
            position_noise_m=50.0,
            population_noise_sigma=0.20,
            missing_probability=0.05,
        ),
    )


def baseline_policies(hold_s: float = 90.0) -> tuple[Policy, ...]:
    return (
        NoOpPolicy(),
        StaticPriorityPolicy(
            {
                TrafficClass.RESPONDER_VOICE: Priority.MISSION_CRITICAL,
                TrafficClass.RESPONDER_VIDEO: Priority.MISSION_CRITICAL,
                TrafficClass.RESPONDER_DATA: Priority.HIGH,
                TrafficClass.CIVILIAN_ALERT: Priority.HIGH,
            },
            hold_s=hold_s,
        ),
        RuleBasedV1Policy(RuleBasedV1Config(hold_s=hold_s)),
    )


def run_demo(seed: int, bundle: ScenarioBundle | None = None) -> tuple[EpisodeResult, ...]:
    bundle = bundle or synthetic_wildfire()
    config = illustrative_config()
    return tuple(
        run_episode(bundle.scenario, bundle.schedule, config, policy, seed=seed)
        for policy in baseline_policies()
    )


def _describe(result: EpisodeResult) -> list[str]:
    kinds = Counter(event.kind for event in result.events)
    final = result.snapshots[-1].state
    expiries = sum(e.payload.get("origin") == "expiry" for e in result.events)
    lines = [
        f"policy={result.policy_name} seed={result.seed} trace={result.trace_fingerprint[:23]}...",
        f"  events={len(result.events)} requested={kinds[EventKind.ACTION_REQUESTED]} "
        f"applied={kinds[EventKind.ACTION_APPLIED] - expiries} expired={expiries} "
        f"rejected={kinds[EventKind.ACTION_REJECTED]}",
        f"  final ground truth at t={final.time_s:.0f} s (responder flows):",
    ]
    for flow in final.flows:
        if flow.traffic_class.value.startswith("responder"):
            latency = "unserved" if flow.latency_ms is None else f"{flow.latency_ms:7.2f} ms"
            lines.append(
                f"    {flow.flow_id:15} priority={flow.priority.name:16} latency={latency:>10} "
                f"throughput={flow.throughput_mbps:6.2f}/{flow.demand_mbps:g} Mbps"
            )
    return lines


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=0, help="root seed (default 0)")
    args = parser.parse_args(argv)
    print("FireNet AI V2, Phase 1C demonstration: synthetic scenario, illustrative parameters.")
    print("Model output under stated assumptions; not a result about any real network.\n")
    for result in run_demo(args.seed):
        print("\n".join(_describe(result)), end="\n\n")


if __name__ == "__main__":
    main()
