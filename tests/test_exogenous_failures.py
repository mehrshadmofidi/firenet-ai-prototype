"""Stochastic site failure/repair and exogenous realizations (Phase 2B, simulation layer).

Statistical checks use FIXED seeds, so they are deterministic: each either
always passes or always fails. Their tolerances are derived from the model
(stated next to each check) rather than tuned to the observed values, so a
failure merits investigation, including the possibility of sampling variation. No SimPy is needed.
"""

import math
import random
import unittest

from firenet.core import (
    RandomStreams,
    SiteStatus,
    ValidationError,
    derive_seed,
    dumps,
    fingerprint,
    loads,
)
from firenet.core._checks import check_identifier
from firenet.simulation import (
    PROCESSES,
    EquipmentFailureModel,
    ExogenousMode,
    ExogenousModel,
    ExogenousRealization,
    ExogenousSchedule,
    FailureGroup,
    ParameterBasis,
    PowerInterruptionModel,
    SiteKind,
    SiteStatusChange,
    entity_stream,
    exponential_duration,
    generate_realization,
    synthetic_wildfire,
)
from firenet.simulation import failures as f
from firenet.simulation.clock import to_ticks

ILL = ParameterBasis.ILLUSTRATIVE
OP, DEG, FAILED = SiteStatus.OPERATIONAL, SiteStatus.DEGRADED, SiteStatus.FAILED


def equipment(mttf: float = 200.0, mttr: float = 60.0) -> EquipmentFailureModel:
    return EquipmentFailureModel(mean_time_to_failure_s=mttf, mean_time_to_repair_s=mttr, basis=ILL)


def power(
    between: float = 300.0,
    duration: float = 120.0,
    autonomy: float = 60.0,
    status: SiteStatus = DEG,
) -> PowerInterruptionModel:
    return PowerInterruptionModel(
        mean_time_between_interruptions_s=between,
        mean_interruption_duration_s=duration,
        battery_autonomy_s=autonomy,
        battery_status=status,
        basis=ILL,
    )


def group(
    sites: tuple[str, ...] = ("bs-south",),
    *,
    kind: SiteKind = SiteKind.BASE_STATION,
    eq: EquipmentFailureModel | None = None,
    pw: PowerInterruptionModel | None = None,
    group_id: str = "g",
) -> FailureGroup:
    return FailureGroup(group_id=group_id, site_kind=kind, site_ids=sites, equipment=eq, power=pw)


def model(*groups: FailureGroup) -> ExogenousModel:
    return ExogenousModel(failure_groups=groups)


BUNDLE = synthetic_wildfire()
EMPTY = ExogenousSchedule(site_changes=())
BOTH = model(group(eq=equipment(), pw=power()))


def realize(
    m: ExogenousModel, seed: int = 42, schedule: ExogenousSchedule = EMPTY
) -> ExogenousRealization:
    return generate_realization(BUNDLE.scenario, schedule, m, replication=0, seed=seed)


class ExponentialSamplingTest(unittest.TestCase):
    def test_inversion_uses_exactly_one_uniform(self) -> None:
        rng, twin = random.Random(7), random.Random(7)
        value = exponential_duration(rng, 50.0)
        self.assertEqual(value, -50.0 * math.log(1.0 - twin.random()))
        self.assertEqual(rng.random(), twin.random())  # the streams are still in step

    def test_mean_and_distribution_match_the_exponential_law(self) -> None:
        # n = 20 000 draws with mean m: the sample mean has SD m / sqrt(n) (0.71 % of m);
        # the check allows 4 SD. The Kolmogorov-Smirnov statistic is compared with the
        # asymptotic 0.1 % critical value 1.949 / sqrt(n).
        n, mean = 20_000, 50.0
        rng = random.Random(20_260_101)
        draws = sorted(exponential_duration(rng, mean) for _ in range(n))
        self.assertLess(abs(math.fsum(draws) / n - mean), 4 * mean / math.sqrt(n))
        ks = max(
            max(abs((i + 1) / n - cdf), abs(i / n - cdf))
            for i, cdf in enumerate(1.0 - math.exp(-x / mean) for x in draws)
        )
        self.assertLess(ks, 1.949 / math.sqrt(n))

    def test_rejects_non_positive_mean(self) -> None:
        for mean in (0.0, -1.0, math.inf):
            with self.subTest(mean=mean), self.assertRaises(ValidationError):
                exponential_duration(random.Random(1), mean)


class AnalyticalExpectationTest(unittest.TestCase):
    """Long-run behaviour against closed forms (fixed seeds, derived tolerances)."""

    def test_long_run_unavailability(self) -> None:
        # Exponential up/down times make the down indicator a two-state Markov chain
        # with rates a = 1/MTTF and b = 1/MTTR: stationary unavailability
        # U = a / (a + b) = MTTR / (MTTF + MTTR), and the time average over T has
        # asymptotic variance 2ab / ((a + b)^3 T). Tolerance: 4 SD.
        mttf, mttr, horizon_s = 1_000.0, 100.0, 20_000_000.0
        up, down = random.Random(11), random.Random(12)
        intervals = f.alternating_renewal(
            lambda: exponential_duration(up, mttf),
            lambda: exponential_duration(down, mttr),
            to_ticks(horizon_s, owner="t", field="h"),
        )
        down_ms = sum(
            (i.end if i.end is not None else horizon_s * 1000) - i.start for i in intervals
        )
        a, b = 1 / mttf, 1 / mttr
        sd = math.sqrt(2 * a * b / ((a + b) ** 3 * horizon_s))
        self.assertLess(abs(down_ms / 1000 / horizon_s - a / (a + b)), 4 * sd)
        # Mean number of cycles: T / (MTTF + MTTR); a Poisson-like count, 4 SD = 4 sqrt(n).
        expected = horizon_s / (mttf + mttr)
        self.assertLess(abs(len(intervals) - expected), 4 * math.sqrt(expected))

    def test_long_run_empty_battery_fraction(self) -> None:
        # Renewal reward CLT: C = on + X, Y = (X-A)+, q = E[Y]/E[C].
        # Cov(Y,C) = E[Y] (A+D) by exponential memorylessness.
        m, d, autonomy = 100.0, 50.0, 30.0
        horizon_s = 6_000_000
        horizon = horizon_s * 1000
        on, off = random.Random(31), random.Random(32)
        outages = f.alternating_renewal(
            lambda: exponential_duration(on, m), lambda: exponential_duration(off, d), horizon
        )
        empty = f.battery_depletions(outages, autonomy, horizon)
        ticks = sum((horizon if end is None else end) - start for start, end in empty)
        reward = d * math.exp(-autonomy / d)
        q = reward / (m + d)
        variance = (
            2 * d * reward - reward**2 + q**2 * (m**2 + d**2) - 2 * q * reward * (autonomy + d)
        )
        sd = math.sqrt(variance / ((m + d) * horizon_s))
        # Rounding both endpoints up changes each interval length by at most one tick.
        self.assertLess(abs(ticks / horizon - q), 4 * sd + len(outages) / horizon)

    def test_battery_depletion_probability(self) -> None:
        # An interruption outlasts a battery of autonomy A with probability exp(-A / D)
        # for exponential durations with mean D. Binomial SD, tolerance 4 SD.
        between, duration, autonomy, horizon_s = 100.0, 50.0, 30.0, 4_000_000.0
        on, off = random.Random(21), random.Random(22)
        horizon = to_ticks(horizon_s, owner="t", field="h")
        drawn = f.alternating_renewal(
            lambda: exponential_duration(on, between),
            lambda: exponential_duration(off, duration),
            horizon,
        )
        depleted = f.battery_depletions(drawn, autonomy, horizon)
        n, p = len(drawn), math.exp(-autonomy / duration)
        self.assertGreater(n, 20_000)
        self.assertLess(abs(len(depleted) / n - p), 4 * math.sqrt(p * (1 - p) / n))


class AlternatingRenewalTest(unittest.TestCase):
    def run_scripted(self, ups: list[float], downs: list[float], horizon: int) -> list[object]:
        up, down = iter(ups), iter(downs)
        return [
            (i.start, i.end)
            for i in f.alternating_renewal(lambda: next(up), lambda: next(down), horizon)
        ]

    def test_hand_timeline_and_rounding_up_to_the_tick_grid(self) -> None:
        got = self.run_scripted([10.0, 5.0004, 100.0], [2.5, 1.0], 60_000)
        self.assertEqual(got, [(10_000, 12_500), (17_501, 18_501)])  # 17.5004 s -> 17.501 s

    def test_horizon_boundaries(self) -> None:
        # a failure exactly at the horizon is recorded and censored
        self.assertEqual(self.run_scripted([60.0], [5.0], 60_000), [(60_000, None)])
        # a failure after the horizon is not recorded
        self.assertEqual(self.run_scripted([60.001], [5.0], 60_000), [])
        # a repair exactly at the horizon ends there; one later is censored
        self.assertEqual(self.run_scripted([50.0, 99.0], [10.0], 60_000), [(50_000, 60_000)])
        self.assertEqual(self.run_scripted([50.0], [10.001], 60_000), [(50_000, None)])

    def test_decimal_boundaries_and_sub_tick_outages(self) -> None:
        self.assertEqual(f.to_tick_ceil(math.nextafter(2.007, math.inf)), 2008)
        self.assertEqual(self.run_scripted([2.007], [1.0], 2007), [(2007, None)])
        self.assertEqual(self.run_scripted([0.1, 1.0], [0.2], 300), [(100, 300)])
        self.assertEqual(self.run_scripted([0.0009, 1.0], [0.0002], 2), [(1, 2)])
        self.assertEqual(self.run_scripted([0.0], [1.0], 2), [(1, None)])
        self.assertEqual(self.run_scripted([1e308], [], 2), [])
        self.assertEqual(
            f.battery_depletions([f.DrawnInterval(0.1, 100, None)], 0.2, 300), [(300, None)]
        )

    def test_interval_limit_includes_last_completed_repair(self) -> None:
        from unittest.mock import patch

        with patch.object(f, "MAX_INTERVALS_PER_PROCESS", 1):
            self.assertEqual(self.run_scripted([1.0, 1.0], [1.0], 2000), [(1000, 2000)])
            with self.assertRaises(ValidationError):
                self.run_scripted([1.0, 1.0], [1.0, 1.0], 3000)

    def test_guard_against_runaway_interval_counts(self) -> None:
        with self.assertRaisesRegex(ValidationError, "intervals"):
            f.alternating_renewal(lambda: 0.001, lambda: 0.001, 10**9)

    def test_battery_depletion_cases(self) -> None:
        drawn = [
            f.DrawnInterval(10.0, 10_000, 20_000),  # 10 s outage < 30 s autonomy: no depletion
            f.DrawnInterval(100.0, 100_000, 200_000),  # depleted from 130 s
            f.DrawnInterval(250.0, 250_000, None),  # censored: depleted from 280 s to the end
            f.DrawnInterval(295.0, 295_000, None),  # depletion would start after the horizon
        ]
        self.assertEqual(
            f.battery_depletions(drawn, 30.0, 300_000), [(130_000, 200_000), (280_000, None)]
        )
        # zero autonomy: the whole interruption is a depletion
        self.assertEqual(
            f.battery_depletions(drawn[:2], 0.0, 300_000), [(10_000, 20_000), (100_000, 200_000)]
        )
        # an interruption of exactly the autonomy never depletes (half-open interval)
        self.assertEqual(f.battery_depletions([f.DrawnInterval(0.5, 500, 30_500)], 30.0, 10**6), [])


class StatusTimelineTest(unittest.TestCase):
    def changes(self, **kwargs: object) -> list[tuple[int, SiteStatus]]:
        args: dict[str, object] = {
            "base_status": OP,
            "repairs": [],
            "interruptions": [],
            "depletions": [],
            "battery_status": DEG,
            "horizon_ticks": 1_000,
        }
        args.update(kwargs)
        return f.status_changes(**args)  # type: ignore[arg-type]

    def test_competing_failures_need_both_causes_cleared(self) -> None:
        # repair [100, 300) overlaps depletion [200, 400): failed from 100 until 400
        got = self.changes(
            repairs=[(100, 300)], interruptions=[(150, 400)], depletions=[(200, 400)]
        )
        self.assertEqual(got, [(100, FAILED), (400, OP)])
        # depletion first, then the repair outlasts power restoration
        got = self.changes(
            repairs=[(250, 500)], interruptions=[(100, 300)], depletions=[(200, 300)]
        )
        self.assertEqual(got, [(100, DEG), (200, FAILED), (500, OP)])

    def test_battery_status_and_base_status(self) -> None:
        self.assertEqual(self.changes(interruptions=[(10, 20)]), [(10, DEG), (20, OP)])
        self.assertEqual(self.changes(interruptions=[(10, 20)], battery_status=OP), [])
        self.assertEqual(self.changes(base_status=DEG, interruptions=[(10, 20)]), [])
        self.assertEqual(
            self.changes(base_status=DEG, repairs=[(10, 20)]), [(10, FAILED), (20, DEG)]
        )

    def test_horizon_censoring_zero_length_and_adjacent_intervals(self) -> None:
        self.assertEqual(self.changes(repairs=[(1_000, None)]), [(1_000, FAILED)])
        self.assertEqual(self.changes(repairs=[(990, None)]), [(990, FAILED)])
        self.assertEqual(self.changes(repairs=[(5, 5)]), [])  # shorter than 1 ms: no flap
        self.assertEqual(self.changes(repairs=[(5, 10), (10, 20)]), [(5, FAILED), (20, OP)])
        with self.assertRaises(ValidationError):
            self.changes(repairs=[(1_001, None)])
        with self.assertRaises(ValidationError):
            self.changes(base_status=FAILED)


class ModelValidationTest(unittest.TestCase):
    def test_parameter_models(self) -> None:
        for bad in (
            lambda: equipment(mttf=0.0),
            lambda: equipment(mttr=-1.0),
            lambda: power(between=0.0),
            lambda: power(duration=math.nan),
            lambda: power(autonomy=-1.0),
            lambda: power(status=FAILED),
            lambda: EquipmentFailureModel(
                mean_time_to_failure_s=1.0,
                mean_time_to_repair_s=1.0,
                basis="illustrative",  # type: ignore[arg-type]
            ),
        ):
            with self.subTest(), self.assertRaises(ValidationError):
                bad()
        self.assertEqual(power(autonomy=0.0).battery_autonomy_s, 0.0)

    def test_groups_and_model(self) -> None:
        for bad in (
            lambda: group(),  # no process enabled
            lambda: group((), eq=equipment()),
            lambda: group(("a", "a"), eq=equipment()),
            lambda: group(("bad/id",), eq=equipment()),
            lambda: model(group(eq=equipment()), group(eq=equipment())),  # duplicate group id
            lambda: model(group(eq=equipment()), group(eq=equipment(), group_id="h")),
        ):
            with self.subTest(), self.assertRaises(ValidationError):
                bad()
        # the same id may exist as a station and as an edge server in different groups
        model(
            group(("x",), eq=equipment()),
            group(("x",), kind=SiteKind.EDGE_SERVER, eq=equipment(), group_id="h"),
        )

    def test_checked_against_scenario_and_schedule(self) -> None:
        cases = {
            "unknown": model(group(("nowhere",), eq=equipment())),
            "kind": model(group(("bs-south",), kind=SiteKind.EDGE_SERVER, eq=equipment())),
            "scripted": model(group(("bs-north",), eq=equipment())),
        }
        for name, bad in cases.items():
            with self.subTest(name), self.assertRaises(ValidationError):
                generate_realization(BUNDLE.scenario, BUNDLE.schedule, bad, replication=0, seed=1)

    def test_site_that_starts_failed_is_rejected(self) -> None:
        from dataclasses import replace

        state = BUNDLE.scenario.initial_state
        stations = tuple(
            replace(s, status=FAILED) if s.station_id == "bs-south" else s
            for s in state.base_stations
        )
        flows = tuple(replace(fl, serving_station_id=None) for fl in state.flows)
        scenario = replace(
            BUNDLE.scenario, initial_state=replace(state, base_stations=stations, flows=flows)
        )
        with self.assertRaisesRegex(ValidationError, "starts failed"):
            generate_realization(scenario, EMPTY, BOTH, replication=0, seed=1)

    def test_realization_invariants(self) -> None:
        good = realize(BOTH)
        from dataclasses import replace

        changes: tuple[dict[str, object], ...] = (
            {"realization_version": 2},
            {"realization_version": True},
            {"mode": ExogenousMode.SCHEDULE},  # schedule mode with histories
            {"horizon_s": 1.0005},
            {"replication": -1},
        )
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValidationError):
                replace(good, **change)  # type: ignore[arg-type]


class StreamTest(unittest.TestCase):
    def test_names_pass_core_validation_and_avoid_reserved_namespaces(self) -> None:
        for process in PROCESSES:
            for kind in SiteKind:
                name = f"exogenous.{process}.{kind.value}"
                check_identifier("test", "name", name)
                self.assertNotIn("/", name)
                self.assertFalse(name.startswith("replication"))
        with self.assertRaises(ValidationError):
            entity_stream(1, "fire", SiteKind.BASE_STATION, "bs-south")
        with self.assertRaises(ValidationError):
            entity_stream(1, "equipment-failure", SiteKind.BASE_STATION, "bad/id")

    def test_derivation_known_answers(self) -> None:
        # Pinned: changing the derivation invalidates every recorded stochastic run.
        rng = entity_stream(42, "equipment-failure", SiteKind.BASE_STATION, "bs-south")
        twin = RandomStreams(derive_seed(42, "exogenous.equipment-failure.base_station"))
        self.assertEqual(rng.random(), 0.7838403238356675)
        self.assertEqual(twin.stream("bs-south").random(), 0.7838403238356675)
        edge = entity_stream(42, "power-restoration", SiteKind.EDGE_SERVER, "edge-central")
        self.assertEqual(edge.random(), 0.5522480064323174)
        # distinct from the observation stream of the same replication seed
        self.assertNotEqual(RandomStreams(42).stream("observation").random(), 0.7838403238356675)

    def test_per_entity_isolation(self) -> None:
        def history(m: ExogenousModel, site: str = "bs-south") -> object:
            return next(h for h in realize(m).site_histories if h.site_id == site)

        alone = history(model(group(eq=equipment(), pw=power())))
        # adding another site, in the same or another group, leaves bs-south's draws alone
        with_north = history(model(group(("bs-north", "bs-south"), eq=equipment(), pw=power())))
        with_edge = history(
            model(
                group(eq=equipment(), pw=power()),
                group(
                    ("edge-central",),
                    kind=SiteKind.EDGE_SERVER,
                    eq=equipment(1.0, 1.0),
                    group_id="e",
                ),
            )
        )
        self.assertEqual(alone, with_north)
        self.assertEqual(alone, with_edge)
        # enabling the power process does not move equipment intervals, and vice versa
        eq_only = history(model(group(eq=equipment())))
        pw_only = history(model(group(pw=power())))
        self.assertEqual(eq_only.equipment_repairs, alone.equipment_repairs)  # type: ignore[attr-defined]
        self.assertEqual(pw_only.power_interruptions, alone.power_interruptions)  # type: ignore[attr-defined]
        # a different repair mean keeps the first failure time (separate failure stream)
        slower = history(model(group(eq=equipment(mttr=600.0))))
        self.assertEqual(
            slower.equipment_repairs[0].start_s,  # type: ignore[attr-defined]
            eq_only.equipment_repairs[0].start_s,  # type: ignore[attr-defined]
        )


class RealizationTest(unittest.TestCase):
    def test_deterministic_and_seed_dependent(self) -> None:
        self.assertEqual(realize(BOTH, seed=5), realize(BOTH, seed=5))
        self.assertEqual(fingerprint(realize(BOTH, seed=5)), fingerprint(realize(BOTH, seed=5)))
        fingerprints = {fingerprint(realize(BOTH, seed=s).schedule()) for s in range(10)}
        self.assertEqual(len(fingerprints), 10)

    def test_schedule_mode_is_the_scripted_schedule(self) -> None:
        r = generate_realization(BUNDLE.scenario, BUNDLE.schedule, model(), replication=3, seed=9)
        self.assertIs(r.mode, ExogenousMode.SCHEDULE)
        self.assertEqual((r.replication, r.seed, r.site_histories), (3, 9, ()))
        self.assertEqual(r.schedule(), BUNDLE.schedule)
        self.assertEqual(fingerprint(r.schedule()), fingerprint(BUNDLE.schedule))
        other = generate_realization(
            BUNDLE.scenario, BUNDLE.schedule, model(), replication=4, seed=10
        )
        self.assertEqual(other.site_changes, r.site_changes)

    def test_changes_are_ordered_valid_and_consistent_with_histories(self) -> None:
        m = model(
            group(("bs-south",), eq=equipment(150.0, 40.0), pw=power(200.0, 90.0, 30.0)),
            group(
                ("edge-central",),
                kind=SiteKind.EDGE_SERVER,
                eq=equipment(150.0, 40.0),
                group_id="e",
            ),
        )
        for seed in range(25):
            r = realize(m, seed=seed, schedule=BUNDLE.schedule)
            r.schedule().check_against(BUNDLE.scenario)
            ticks = [to_ticks(c.time_s, owner="c", field="t") for c in r.site_changes]
            self.assertEqual(ticks, sorted(ticks))
            self.assertTrue(all(0 < t <= 1_200_000 for t in ticks))
            # scripted changes are kept verbatim
            scripted = [c for c in r.site_changes if c.site_id == "bs-north"]
            self.assertEqual(tuple(scripted), BUNDLE.schedule.site_changes)
            # replaying the changes gives no repeated status per site
            last: dict[str, SiteStatus] = {"bs-south": OP, "edge-central": OP}
            for change in r.site_changes:
                if change.site_id in last:
                    self.assertIsNot(change.status, last[change.site_id])
                    last[change.site_id] = change.status
            for history in r.site_histories:
                for interval in (*history.equipment_repairs, *history.battery_depletions):
                    status = self.status_at(r, history.site_id, interval.start_s)
                    self.assertIs(status, FAILED)

    def status_at(self, r: ExogenousRealization, site: str, time_s: float) -> SiteStatus:
        status = OP
        for change in r.site_changes:
            if change.site_id == site and change.time_s <= time_s:
                status = change.status
        return status

    def test_scripted_changes_precede_generated_ones_at_the_same_instant(self) -> None:
        r = realize(model(group(eq=equipment())), seed=0)
        first = r.site_changes[0]
        clash = ExogenousSchedule(
            site_changes=(
                SiteStatusChange(
                    time_s=first.time_s,
                    site_kind=SiteKind.BASE_STATION,
                    site_id="bs-north",
                    status=DEG,
                ),
            )
        )
        merged = realize(model(group(eq=equipment())), seed=0, schedule=clash)
        self.assertEqual(merged.site_changes[0], clash.site_changes[0])
        self.assertEqual(merged.site_changes[1], first)

    def test_serialization_round_trip(self) -> None:
        r = realize(BOTH, seed=3)
        self.assertEqual(loads(dumps(r), ExogenousRealization), r)


if __name__ == "__main__":
    unittest.main()
