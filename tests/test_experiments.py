"""Experiment runner, artifacts, integrity verification and CLI (small smoke runs)."""

import csv
import hashlib
import io
import json
import math
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

from firenet.core import EventKind, Observation, RandomStreams, fingerprint, from_envelope
from firenet.core.serialization import normalize_json
from firenet.experiments import __main__ as cli
from firenet.experiments import runner
from firenet.experiments.artifacts import (
    DETERMINISTIC_ARTIFACTS,
    MANIFEST,
    render_artifacts,
    strict_json,
    verify_run,
    write_run,
)
from firenet.experiments.config import ExperimentConfig, config_sha256, parse_config
from firenet.experiments.provenance import collect_provenance, git_info
from firenet.metrics import ServiceClass
from firenet.network import FlowService, run_episode
from tests import sim_fixtures as sf
from tests._paths import REPO_ROOT, SRC_DIR

EXAMPLE = REPO_ROOT / "configs" / "synthetic_wildfire_smoke.toml"


def small_toml(duration_s: str = "670.0", replications: int = 2) -> str:
    """The example config shortened (670 s ends with a partial 10 s interval).

    Short horizons move the scripted site changes and the incident onset inside them.
    """
    text = EXAMPLE.read_text(encoding="utf-8")
    text = text.replace("duration_s = 1200.0", f"duration_s = {duration_s}", 1)
    if float(duration_s) < 600.0:  # keep the scripted degradation and failure inside the horizon
        text = text.replace("time_s = 360.0", "time_s = 30.0", 1)
        text = text.replace("time_s = 600.0", "time_s = 45.0", 1)
    if float(duration_s) < 300.0:  # and the incident onset
        text = text.replace("start_s = 300.0", "start_s = 20.0", 1)
    return text.replace("replications = 3", f"replications = {replications}", 1)


def small_config(**kwargs: Any) -> ExperimentConfig:
    return parse_config(tomllib.loads(small_toml(**kwargs)), source="small")


PROVENANCE: dict[str, Any] = {
    "created_utc": "2026-01-01T00:00:00+00:00",
    "command": ["test"],
    "python": {"version": "3.12", "implementation": "CPython"},
    "platform": "test",
    "packages": {"firenet": "test", "simpy": "test"},
    "uv_lock_sha256": None,
    "git": {"available": False, "reason": "fixture"},
}


@sf.requires_simpy
class RunnerTest(unittest.TestCase):
    def test_replication_seeds_follow_core_derivation(self) -> None:
        seeds = runner.replication_seeds(11, 4)
        self.assertEqual(seeds, tuple(RandomStreams(11).replication(r).root_seed for r in range(4)))
        self.assertEqual(len(set(seeds)), 4)
        self.assertEqual(
            runner.replication_seeds(11, 2), seeds[:2]
        )  # adding replications is stable

    def test_matched_replications_and_fresh_policies(self) -> None:
        config = small_config()
        used: list[object] = []

        def spy(*args: Any, **kwargs: Any) -> Any:
            used.append(args[3])  # the policy instance the episode actually runs
            return run_episode(*args, **kwargs)

        with mock.patch.object(runner, "run_episode", spy):
            run = runner.run_experiment(config, 5)
        self.assertEqual(len(used), 6)
        self.assertEqual(len({id(p) for p in used}), 6)  # a fresh instance per episode
        order = [(e.replication, e.policy) for e in run.episodes]
        self.assertEqual(
            order, [(r, p) for r in range(2) for p in ("no-op", "static-priority", "rule-based-v1")]
        )
        for replication in range(2):
            episodes = [e for e in run.episodes if e.replication == replication]
            self.assertEqual({e.seed for e in episodes}, {run.replication_seeds[replication]})
            for episode in episodes:
                self.assertEqual(episode.result.seed, episode.seed)
                self.assertEqual(episode.result.events[0].payload["seed"], episode.seed)
            # Check actual position variates at each delivered epoch as well as site changes.
            positions = [
                [
                    [
                        (f.flow_id, f.approximate_position)
                        for f in from_envelope(
                            normalize_json(e.payload["observation"]), Observation
                        ).flows
                    ]
                    for e in ep.result.events
                    if e.kind is EventKind.OBSERVATION_EMITTED
                ]
                for ep in episodes
            ]
            self.assertTrue(positions[0])
            self.assertTrue(all(values == positions[0] for values in positions))
            sites = [
                [
                    (e.time_s, e.payload)
                    for e in ep.result.events
                    if e.kind is EventKind.SITE_STATUS_CHANGED
                ]
                for ep in episodes
            ]
            self.assertTrue(all(s == sites[0] for s in sites))

    def test_samples_partition_the_horizon(self) -> None:
        for duration, last_kind_weight in (("670.0", 10_000), ("660.0", 0)):
            config = small_config(duration_s=duration, replications=1)
            run = runner.run_experiment(config, 1)
            for episode in run.episodes:
                weights = [s.weight_ms for s in episode.samples]
                self.assertEqual(sum(weights), round(float(duration) * 1000))
                self.assertEqual(weights[-1], last_kind_weight)
                self.assertEqual(len(episode.samples), len(episode.result.snapshots))

    def test_service_vocabularies_match(self) -> None:
        self.assertEqual({m.value for m in FlowService}, {m.value for m in ServiceClass})

    def test_policies_only_see_observations(self) -> None:
        seen: list[type] = []

        class Spy:
            name = "spy"

            def decide(self, observation: Observation) -> tuple[()]:
                seen.append(type(observation))
                return ()

        config = small_config(replications=1)
        with mock.patch.object(runner, "build_policy", return_value=Spy()):
            runner.run_experiment(config, 3)
        self.assertTrue(seen)
        self.assertEqual(set(seen), {Observation})


@sf.requires_simpy
class ArtifactTest(unittest.TestCase):
    config: ExperimentConfig
    experiment: runner.ExperimentRun
    files: dict[str, bytes]
    tmp: tempfile.TemporaryDirectory[str]
    out: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.config = small_config()
        cls.experiment = runner.run_experiment(cls.config, 7)
        cls.files = render_artifacts(cls.experiment)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = write_run(cls.experiment, Path(cls.tmp.name) / "run", PROVENANCE)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def copy_run(self) -> Path:
        target = Path(self.enterContext(tempfile.TemporaryDirectory())) / "copy"
        target.mkdir()
        for path in self.out.iterdir():
            (target / path.name).write_bytes(path.read_bytes())
        return target

    def test_files_and_verification(self) -> None:
        self.assertEqual(
            sorted(p.name for p in self.out.iterdir()), sorted([*DETERMINISTIC_ARTIFACTS, MANIFEST])
        )
        self.assertEqual(verify_run(self.out), [])
        self.assertEqual(list(Path(self.tmp.name).glob(".*partial*")), [])

    def test_rendering_is_deterministic_in_process(self) -> None:
        again = render_artifacts(runner.run_experiment(self.config, 7))
        self.assertEqual(again, self.files)
        other = render_artifacts(runner.run_experiment(self.config, 8))
        for name in ("config.json", "scenario.json", "schedule.json"):
            self.assertEqual(other[name], self.files[name])
        self.assertNotEqual(other["trace.jsonl"], self.files["trace.jsonl"])

    def test_hash_relations(self) -> None:
        manifest = strict_json((self.out / MANIFEST).read_text(encoding="utf-8"))
        digest = "sha256:" + hashlib.sha256(self.files["config.json"]).hexdigest()
        self.assertEqual(digest, config_sha256(self.config))
        self.assertEqual(digest, manifest["config_sha256"])
        scenario_digest = "sha256:" + hashlib.sha256(self.files["scenario.json"]).hexdigest()
        self.assertEqual(scenario_digest, fingerprint(self.config.scenario))
        self.assertEqual(manifest["determinism"]["excluded"], [MANIFEST])
        self.assertEqual(manifest["provenance"], PROVENANCE)
        self.assertEqual(manifest["replication_seeds"], list(self.experiment.replication_seeds))

    def test_no_non_finite_numbers_anywhere(self) -> None:
        for name in ("config.json", "summary.json", MANIFEST):
            strict_json((self.out / name).read_text(encoding="utf-8"))
        for name in ("trace.jsonl", "ground_truth.jsonl"):
            for line in (self.out / name).read_text(encoding="utf-8").splitlines():
                strict_json(line)
        rows = list(csv.DictReader(io.StringIO(self.files["metrics.csv"].decode())))
        self.assertTrue(rows)
        for row in rows:
            if row["value"] == "":
                self.assertTrue(row["missing_reason"])
            else:
                self.assertEqual(row["missing_reason"], "")
                self.assertTrue(math.isfinite(float(row["value"])))
        for token in (b"NaN", b"Infinity"):
            for data in self.files.values():
                self.assertNotIn(token, data)

    def test_ground_truth_intervals(self) -> None:
        lines = self.files["ground_truth.jsonl"].decode().splitlines()
        header, records = json.loads(lines[0]), [json.loads(x) for x in lines[1:]]
        self.assertEqual(header["ground_truth_version"], 1)
        first = [r for r in records if (r["policy"], r["replication"]) == ("no-op", 0)]
        self.assertEqual(math.fsum(r["weight_s"] for r in first), 670.0)
        self.assertEqual([r["interval_kind"] for r in first][-2:], ["full", "partial"])
        self.assertEqual(first[-1]["valid_until_s"], 670.0)
        self.assertEqual(first[0]["state"]["type"], "NetworkState")

    def test_summary_statistics_and_paired_differences(self) -> None:
        summary = json.loads(self.files["summary.json"])
        self.assertEqual(summary["replications"], 2)
        self.assertIn("No significance test", summary["interpretation"])
        comparisons = summary["paired_differences"]["comparisons"]
        self.assertEqual(sorted(comparisons), ["rule-based-v1", "static-priority"])
        decisions = next(
            row for row in summary["statistics"]["no-op"] if row["metric"] == "decisions"
        )
        self.assertEqual((decisions["n"], decisions["n_missing"]), (2, 0))
        rate = next(
            row for row in summary["statistics"]["no-op"] if row["metric"] == "rejection_rate"
        )
        self.assertEqual(
            (rate["n"], rate["mean"], rate["missing_reasons"]), (0, None, ["no actions requested"])
        )
        # A paired difference is reproduced from metrics.csv.
        rows = list(csv.DictReader(io.StringIO(self.files["metrics.csv"].decode())))

        def values(policy: str) -> list[float]:
            return [
                float(r["value"])
                for r in rows
                if r["policy"] == policy
                and r["scope_id"] == "all"
                and r["metric"] == "mean_latency_ms"
            ]

        diffs = [a - b for a, b in zip(values("static-priority"), values("no-op"), strict=True)]
        row = next(
            r
            for r in comparisons["static-priority"]
            if (r["scope_id"], r["metric"]) == ("all", "mean_latency_ms")
        )
        self.assertAlmostEqual(row["mean"], math.fsum(diffs) / 2)
        self.assertEqual(row["n"], 2)

    def test_refuses_to_overwrite(self) -> None:
        with self.assertRaises(FileExistsError):
            write_run(self.experiment, self.out, PROVENANCE)
        empty = Path(self.enterContext(tempfile.TemporaryDirectory())) / "empty"
        empty.mkdir()
        with self.assertRaises(FileExistsError):
            write_run(self.experiment, empty, PROVENANCE)

    def test_failed_write_leaves_no_partial_directory(self) -> None:
        parent = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with (
            mock.patch(
                "firenet.experiments.artifacts.build_manifest", side_effect=RuntimeError("boom")
            ),
            self.assertRaises(RuntimeError),
        ):
            write_run(self.experiment, parent / "run", PROVENANCE)
        self.assertEqual(list(parent.iterdir()), [])

    def test_tampering_is_detected(self) -> None:
        def tamper_byte(d: Path) -> None:
            data = bytearray((d / "metrics.csv").read_bytes())
            data[-2] = ord("9") if data[-2] != ord("9") else ord("8")
            (d / "metrics.csv").write_bytes(bytes(data))

        def tamper_consistently(d: Path) -> None:
            """Change a metric and update the manifest hash: only recomputation catches it."""
            text = (d / "metrics.csv").read_text(encoding="utf-8")
            text = text.replace(",decisions,count,22,", ",decisions,count,23,", 1)
            (d / "metrics.csv").write_text(text, encoding="utf-8")
            manifest = json.loads((d / MANIFEST).read_text(encoding="utf-8"))
            data = (d / "metrics.csv").read_bytes()
            manifest["artifacts"]["metrics.csv"] = {
                "sha256": "sha256:" + hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
            }
            (d / MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")

        cases = {
            "byte flip": (tamper_byte, "metrics.csv: hash"),
            "consistent edit": (tamper_consistently, "metrics.csv differs from recomputation"),
            "deleted file": (lambda d: (d / "summary.json").unlink(), "file set differs"),
            "extra file": (lambda d: (d / "notes.txt").write_text("x"), "file set differs"),
            "corrupt manifest": (lambda d: (d / MANIFEST).write_text("{"), "unreadable"),
        }
        for name, (tamper, fragment) in cases.items():
            with self.subTest(case=name):
                target = self.copy_run()
                tamper(target)
                problems = verify_run(target)
                self.assertTrue(problems)
                self.assertTrue(any(fragment in p for p in problems), problems)


@sf.requires_simpy
class CrossProcessDeterminismTest(unittest.TestCase):
    def test_separate_processes_produce_identical_artifacts(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = tmp / "small.toml"
        config.write_text(small_toml(duration_s="300.0"), encoding="utf-8")
        outputs = []
        for hash_seed in ("0", "12345"):
            out = tmp / f"run-{hash_seed}"
            env = {**os.environ, "PYTHONPATH": str(SRC_DIR), "PYTHONHASHSEED": hash_seed}
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "firenet.experiments",
                    "run",
                    str(config),
                    "--seed",
                    "3",
                    "--output",
                    str(out),
                ],
                capture_output=True,
                text=True,
                env=env,
                cwd=tmp,
                timeout=300,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            outputs.append(out)
        for name in DETERMINISTIC_ARTIFACTS:
            with self.subTest(artifact=name):
                self.assertEqual((outputs[0] / name).read_bytes(), (outputs[1] / name).read_bytes())
        manifests = [strict_json((o / MANIFEST).read_text(encoding="utf-8")) for o in outputs]
        self.assertEqual(manifests[0]["artifacts"], manifests[1]["artifacts"])
        self.assertEqual(verify_run(outputs[0]), [])


@sf.requires_simpy
class CliTest(unittest.TestCase):
    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except SystemExit as exc:
                code = int(exc.code or 0)
        return code, out.getvalue(), err.getvalue()

    def test_run_verify_and_refusals(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = tmp / "small.toml"
        config.write_text(small_toml(duration_s="120.0", replications=1), encoding="utf-8")
        out = tmp / "out"
        with mock.patch.object(
            cli, "collect_provenance", lambda command: {**PROVENANCE, "command": command}
        ):
            code, stdout, _ = self.run_cli("run", str(config), "--seed", "4", "--output", str(out))
        self.assertEqual(code, 0)
        self.assertIn("not measurements of, or claims about, any real network", stdout)
        self.assertEqual(self.run_cli("verify", str(out))[0], 0)
        code, _, stderr = self.run_cli("run", str(config), "--seed", "4", "--output", str(out))
        self.assertEqual(code, 2)
        self.assertIn("refusing to overwrite", stderr)
        (out / "summary.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.run_cli("verify", str(out))[0], 1)

    def test_default_output_location(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = tmp / "small.toml"
        config.write_text(small_toml(duration_s="60.0", replications=1), encoding="utf-8")
        cwd = os.getcwd()
        os.chdir(tmp)
        try:
            with mock.patch.object(cli, "collect_provenance", return_value=PROVENANCE):
                self.assertEqual(self.run_cli("run", str(config), "--seed", "9")[0], 0)
        finally:
            os.chdir(cwd)
        self.assertTrue(
            (tmp / "results" / "synthetic-wildfire-smoke" / "seed-9" / MANIFEST).is_file()
        )

    def test_argument_and_config_errors(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bad = tmp / "bad.toml"
        bad.write_text("config_version = 1\n", encoding="utf-8")
        self.assertEqual(self.run_cli("run", str(bad), "--seed", "1")[0], 2)
        for seed in ("-1", "x", str(2**64)):
            self.assertEqual(self.run_cli("run", str(EXAMPLE), "--seed", seed)[0], 2)
        self.assertEqual(self.run_cli("verify", str(tmp))[0], 1)


class ProvenanceTest(unittest.TestCase):
    def test_git_info_of_this_repository(self) -> None:
        info = git_info(REPO_ROOT)
        if not info.get("available"):
            self.skipTest("git is not available")
        self.assertRegex(str(info["commit"]), r"^[0-9a-f]{40}$")
        self.assertIsInstance(info["dirty"], bool)
        self.assertTrue(str(info["tracked_diff_sha256"]).startswith("sha256:"))

    def test_git_info_outside_a_repository(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assertEqual(git_info(tmp)["available"], False)

    def test_collect_provenance_records_environment_without_paths(self) -> None:
        record = collect_provenance(["run", "x.toml"])
        self.assertEqual(
            sorted(record),
            sorted(
                [
                    "created_utc",
                    "command",
                    "python",
                    "packages",
                    "platform",
                    "uv_lock_sha256",
                    "git",
                ]
            ),
        )
        python = record["python"]
        assert isinstance(python, dict)
        self.assertTrue(str(python["version"]).startswith("3.12"))
        self.assertNotIn(str(Path.home()), json.dumps(record))


if __name__ == "__main__":
    unittest.main()
