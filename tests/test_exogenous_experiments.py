"""Phase 2B at the experiment level: config v2, shared realizations, artifacts, compatibility.

All experiments here are small smoke runs with illustrative parameters.
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

from firenet.core import EventKind, fingerprint
from firenet.experiments import __main__ as cli
from firenet.experiments import runner
from firenet.experiments.artifacts import (
    EXOGENOUS,
    LAYOUTS,
    MANIFEST,
    VerificationError,
    build_manifest,
    render_artifacts,
    strict_json,
    verify_run,
    write_run,
)
from firenet.experiments.config import (
    ConfigError,
    canonical_json,
    config_sha256,
    load_config,
    normalized_config,
    parse_config,
)
from firenet.network import run_episode
from firenet.simulation import ExogenousMode, ExogenousSchedule
from tests import sim_fixtures as sf
from tests._paths import REPO_ROOT, SRC_DIR
from tests.test_experiments import PROVENANCE, small_toml

V1_EXAMPLE = REPO_ROOT / "configs" / "synthetic_wildfire_smoke.toml"
V2_EXAMPLE = REPO_ROOT / "configs" / "synthetic_wildfire_failures_smoke.toml"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "phase1d_run"


def small_v2_toml(duration_s: str = "120.0", replications: int = 2) -> str:
    """The failures example, shortened, with illustrative means short enough to act in it."""
    text = V2_EXAMPLE.read_text(encoding="utf-8")
    for old, new in (
        ("duration_s = 1200.0", f"duration_s = {duration_s}"),
        ("time_s = 360.0", "time_s = 30.0"),
        ("time_s = 600.0", "time_s = 45.0"),
        ("start_s = 300.0", "start_s = 20.0"),
        ("replications = 3", f"replications = {replications}"),
        ("mean_time_to_failure_s = 1800.0", "mean_time_to_failure_s = 40.0"),
        ("mean_time_to_repair_s = 300.0", "mean_time_to_repair_s = 20.0"),
        ("mean_time_between_interruptions_s = 900.0", "mean_time_between_interruptions_s = 30.0"),
        ("mean_interruption_duration_s = 600.0", "mean_interruption_duration_s = 30.0"),
        ("battery_autonomy_s = 300.0", "battery_autonomy_s = 15.0"),
    ):
        assert old in text, old
        text = text.replace(old, new, 1)
    return text


def parse(text: str) -> Any:
    return parse_config(tomllib.loads(text), source="t")


class ConfigVersionTwoTest(unittest.TestCase):
    def test_examples_share_everything_but_the_exogenous_model(self) -> None:
        v1, v2 = load_config(V1_EXAMPLE), load_config(V2_EXAMPLE)
        self.assertEqual((v1.config_version, v2.config_version), (1, 2))
        for field in ("scenario", "schedule", "environment", "policies", "replications"):
            self.assertEqual(getattr(v1, field), getattr(v2, field), field)
        self.assertIs(v1.exogenous.mode, ExogenousMode.SCHEDULE)
        self.assertIs(v2.exogenous.mode, ExogenousMode.STOCHASTIC)
        self.assertNotIn("exogenous", normalized_config(v1))
        self.assertIn("exogenous", normalized_config(v2))

    def test_version_one_hash_is_the_phase_1d_hash(self) -> None:
        manifest = json.loads((FIXTURE / MANIFEST).read_text(encoding="utf-8"))
        stored = (FIXTURE / "config.json").read_bytes()
        config = parse_config(strict_json(stored.decode("utf-8")), normalized=True)
        self.assertEqual(canonical_json(normalized_config(config)).encode(), stored)
        self.assertEqual(config_sha256(config), manifest["config_sha256"])

    def test_normalized_round_trip_with_a_disabled_process(self) -> None:
        config = load_config(V2_EXAMPLE)
        normalized: Any = normalized_config(config)
        edge = normalized["exogenous"]["failure_groups"][1]
        self.assertIsNone(edge["power"])
        again = parse_config(
            strict_json(canonical_json(normalized_config(config))), normalized=True
        )
        self.assertEqual(again, config)

    def test_exogenous_config_hash(self) -> None:
        text = small_v2_toml()
        original = config_sha256(parse(text))
        key = "battery_autonomy_s = "
        for value in ("15", "16"):
            changed = parse(text.replace(key + "15.0", key + value))
            self.assertEqual(config_sha256(changed) == original, value == "15")

    def test_strict_exogenous_validation(self) -> None:
        base = small_v2_toml()
        equipment = "[exogenous.failure_groups.equipment]\n"
        cases = (
            (
                "unknown group key",
                'group_id = "edge"\n',
                'group_id = "edge"\ncolour = "red"\n',
                "colour",
            ),
            ("unknown process key", equipment, equipment + "shape = 2.0\n", "shape"),
            ("missing basis", 'basis = "illustrative"\n\n[[', "\n\n[[", "basis"),
            (
                "calibrated basis",
                'basis = "illustrative"\n\n[[',
                'basis = "calibrated"\n\n[[',
                "calibrated",
            ),
            (
                "failed battery",
                'battery_status = "degraded"',
                'battery_status = "failed"',
                "battery_status",
            ),
            ("scripted overlap", 'site_ids = ["bs-south"]', 'site_ids = ["bs-north"]', "disjoint"),
            ("unknown site", 'site_ids = ["bs-south"]', 'site_ids = ["bs-west"]', "unknown"),
            (
                "bad mean",
                "mean_time_to_repair_s = 20.0",
                "mean_time_to_repair_s = 0.0",
                "mean_time",
            ),
        )
        edge_head = 'site_ids = ["edge-central"]\n'
        no_process = base.partition(edge_head)[0] + edge_head
        with self.assertRaisesRegex(ConfigError, "enable equipment failures"):
            parse(no_process)
        for name, old, new, fragment in cases:
            with self.subTest(name):
                self.assertIn(old, base)
                with self.assertRaisesRegex(ConfigError, fragment):
                    parse(base.replace(old, new, 1))

    def test_version_and_section_must_agree(self) -> None:
        v2 = small_v2_toml()
        with self.assertRaisesRegex(ConfigError, "exogenous"):  # v1 file with [exogenous]
            parse(v2.replace("config_version = 2", "config_version = 1", 1))
        head, _, _ = v2.partition("# -- stochastic exogenous processes")
        with self.assertRaisesRegex(ConfigError, r"exogenous: missing required key"):
            parse(head)
        empty = head + "[exogenous]\nfailure_groups = []\n"
        self.assertIs(parse(empty).exogenous.mode, ExogenousMode.SCHEDULE)


@sf.requires_simpy
class SharedRealizationTest(unittest.TestCase):
    def test_every_policy_of_a_replication_consumes_the_same_realization(self) -> None:
        config = parse(small_v2_toml(replications=3))
        seen: list[tuple[int, str, ExogenousSchedule]] = []

        def spy(*args: Any, **kwargs: Any) -> Any:
            seen.append((kwargs["seed"], args[3].name, args[1]))
            return run_episode(*args, **kwargs)

        with mock.patch.object(runner, "run_episode", side_effect=spy):
            run = runner.run_experiment(config, 5)
        self.assertEqual(len(seen), 9)
        for r, (seed, realization) in enumerate(
            zip(run.replication_seeds, run.realizations, strict=True)
        ):
            schedules = [s for sd, _, s in seen if sd == seed]
            self.assertEqual(tuple(name for sd, name, _ in seen if sd == seed), config.policy_names)
            for episode in run.episodes:
                if episode.replication == r:
                    actual = [
                        (e.time_s, e.payload["site_kind"], e.entity_id, e.payload["status"])
                        for e in episode.result.events
                        if e.kind is EventKind.SITE_STATUS_CHANGED
                    ]
                    self.assertEqual(
                        actual,
                        [
                            (c.time_s, c.site_kind, c.site_id, c.status)
                            for c in realization.site_changes
                        ],
                    )
            self.assertTrue(all(s == realization.schedule() for s in schedules))
            self.assertEqual((realization.replication, realization.seed), (r, seed))
        prints = {fingerprint(r.schedule()) for r in run.realizations}
        self.assertEqual(len(prints), 3)  # replications differ
        self.assertTrue(any(r.site_histories[0].equipment_repairs for r in run.realizations))
        again = runner.run_experiment(config, 5)
        self.assertEqual(again.realizations, run.realizations)
        other = runner.run_experiment(config, 6)
        self.assertNotEqual(other.realizations, run.realizations)

    def test_realizations_do_not_depend_on_the_policy_set(self) -> None:
        config = parse(small_v2_toml(replications=2))
        from dataclasses import replace

        alone = replace(config, policies=config.policies[:1], reference_policy="no-op")
        self.assertEqual(
            runner.realizations_for(alone, runner.replication_seeds(5, 2)),
            runner.run_experiment(config, 5).realizations,
        )


@sf.requires_simpy
class ExogenousArtifactTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = parse(small_v2_toml())
        self.run_data = runner.run_experiment(self.config, 7)
        self.out = write_run(self.run_data, self.tmp / "run", PROVENANCE)

    def rewrite(self, name: str, data: bytes) -> None:
        (self.out / name).write_bytes(data)
        manifest = strict_json((self.out / MANIFEST).read_text(encoding="utf-8"))
        import hashlib

        manifest["artifacts"][name] = {
            "sha256": "sha256:" + hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
        }
        (self.out / MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")

    def test_layout_and_verification(self) -> None:
        self.assertEqual({p.name for p in self.out.iterdir()}, {*LAYOUTS[2], MANIFEST})
        self.assertEqual(verify_run(self.out), [])
        lines = (self.out / EXOGENOUS).read_text(encoding="utf-8").splitlines()
        header = json.loads(lines[0])
        self.assertEqual((header["mode"], header["exogenous_artifact_version"]), ("stochastic", 1))
        self.assertIn("illustrative", header["parameter_basis"])
        for line, realization in zip(lines[1:], self.run_data.realizations, strict=True):
            record = json.loads(line)
            self.assertEqual(record["realization_fingerprint"], fingerprint(realization))
        manifest = strict_json((self.out / MANIFEST).read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 2)
        self.assertEqual(manifest["exogenous_mode"], "stochastic")
        self.assertEqual(manifest["format_versions"]["realization_version"], 1)
        self.assertEqual(
            render_artifacts(runner.run_experiment(self.config, 7)), render_artifacts(self.run_data)
        )

    def test_rehashed_trace_with_duplicate_policy_start(self) -> None:
        lines = (self.out / "trace.jsonl").read_bytes().splitlines()
        starts = [i for i, line in enumerate(lines) if b'"scenario_started"' in line]
        lines[starts[1]] = lines[starts[0]]
        self.rewrite("trace.jsonl", b"\n".join(lines) + b"\n")
        self.assertIn("episode policy", verify_run(self.out)[0])

    def test_tampered_realization_is_detected_even_with_consistent_hashes(self) -> None:
        lines = (self.out / EXOGENOUS).read_text(encoding="utf-8").splitlines()
        record = json.loads(lines[1])
        changes = record["realization"]["data"]["site_changes"]
        stochastic = next(c for c in changes if c["site_id"] != "bs-north")
        stochastic["time_s"] = round(stochastic["time_s"] + 0.001, 3)
        from firenet.core import from_envelope
        from firenet.simulation import ExogenousRealization

        record["realization_fingerprint"] = fingerprint(
            from_envelope(record["realization"], ExogenousRealization)
        )
        lines[1] = canonical_json(record)
        self.rewrite(EXOGENOUS, ("\n".join(lines) + "\n").encode())
        problems = verify_run(self.out)
        self.assertEqual(len(problems), 1)
        self.assertIn("differs from regeneration", problems[0])

    def test_fingerprint_mismatch_and_removed_file(self) -> None:
        lines = (self.out / EXOGENOUS).read_text(encoding="utf-8").splitlines()
        record = json.loads(lines[1])
        record["realization_fingerprint"] = "sha256:" + "0" * 64
        lines[1] = canonical_json(record)
        self.rewrite(EXOGENOUS, ("\n".join(lines) + "\n").encode())
        self.assertIn("fingerprint", verify_run(self.out)[0])
        (self.out / EXOGENOUS).unlink()
        self.assertIn("file set", verify_run(self.out)[0])

    def test_manifest_version_checks(self) -> None:
        manifest = strict_json((self.out / MANIFEST).read_text(encoding="utf-8"))
        for version in (3, "2", None):
            manifest["manifest_version"] = version
            (self.out / MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
            with self.subTest(version=version):
                self.assertIn("unsupported manifest_version", verify_run(self.out)[0])
        manifest["manifest_version"] = 1  # a v1 manifest cannot own exogenous.jsonl
        (self.out / MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
        self.assertIn("file set", verify_run(self.out)[0])
        with self.assertRaisesRegex(VerificationError, "version 1"):
            render_artifacts(self.run_data, manifest_version=1)
        with self.assertRaisesRegex(VerificationError, "unsupported"):
            build_manifest(self.run_data, {}, PROVENANCE, manifest_version=0)


@sf.requires_simpy
class PhaseOneDCompatibilityTest(unittest.TestCase):
    """A genuine run directory written by commit 58769dd still verifies.

    Only its ``manifest.json`` and ``config.json`` are stored (the manifest
    pins the SHA-256 and size of every other file); the other files are
    rebuilt by the current code in the version 1 layout. Verification passes
    only if today's code reproduces the Phase 1D bytes exactly.
    """

    def test_phase_1d_run_verifies(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        manifest = json.loads((FIXTURE / MANIFEST).read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 1)
        config = parse_config(
            strict_json((FIXTURE / "config.json").read_text(encoding="utf-8")), normalized=True
        )
        run = runner.run_experiment(config, manifest["root_seed"])
        legacy = render_artifacts(run, manifest_version=1)
        self.assertEqual(set(legacy), set(LAYOUTS[1]))
        self.assertEqual(legacy["config.json"], (FIXTURE / "config.json").read_bytes())
        out = tmp / "phase1d"
        out.mkdir()
        for name, data in legacy.items():
            (out / name).write_bytes(data)
        shutil.copyfile(FIXTURE / MANIFEST, out / MANIFEST)
        self.assertEqual(verify_run(out), [])
        # the version 2 layout of the same run differs only by the added realization file
        current = render_artifacts(run)
        self.assertEqual(set(current) - set(legacy), {EXOGENOUS})
        for name, data in legacy.items():
            self.assertEqual(current[name], data, name)
        (out / "summary.json").write_bytes(legacy["summary.json"] + b" ")
        self.assertIn("summary.json", verify_run(out)[0])

    def test_new_runs_of_version_one_configs_use_schedule_mode(self) -> None:
        config = parse_config(tomllib.loads(small_toml(duration_s="60.0", replications=2)))
        run = runner.run_experiment(config, 1)
        self.assertTrue(all(r.mode is ExogenousMode.SCHEDULE for r in run.realizations))
        self.assertTrue(all(r.schedule() == config.schedule for r in run.realizations))


@sf.requires_simpy
class ExogenousProcessTest(unittest.TestCase):
    def test_cross_process_determinism_and_cli(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = tmp / "small.toml"
        config.write_text(small_v2_toml(replications=1), encoding="utf-8")
        outputs = []
        for hash_seed in ("0", "999"):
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
            self.assertIn("exogenous mode: stochastic", completed.stdout)
            outputs.append(out)
        for name in LAYOUTS[2]:
            with self.subTest(artifact=name):
                self.assertEqual((outputs[0] / name).read_bytes(), (outputs[1] / name).read_bytes())
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cli.main(["verify", str(outputs[0])])
        self.assertEqual(code, 0, stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
