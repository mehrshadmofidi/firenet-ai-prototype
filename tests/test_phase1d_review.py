"""Small independent checks of measurement, inference, and replay contracts."""

import json
import math
import subprocess
import tempfile
import tomllib
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

from firenet.core import Priority, SiteStatus, ValidationError
from firenet.experiments import artifacts as art
from firenet.experiments import runner
from firenet.experiments.config import ConfigError, parse_config
from firenet.experiments.provenance import collect_provenance, validate_provenance
from firenet.metrics import MetricValue, Scope, describe, episode_metrics, jain_index, to_ms
from firenet.network import FlowService
from tests import sim_fixtures as sf
from tests._paths import REPO_ROOT
from tests.test_experiments import PROVENANCE, small_config, small_toml
from tests.test_metrics import BASE, fixture_samples


class ReviewTests(unittest.TestCase):
    def test_git_hygiene(self) -> None:
        if not (REPO_ROOT / ".git").exists():
            self.skipTest("source archive without git metadata")
        files = (
            subprocess.check_output(["git", "ls-files", "-z"], cwd=REPO_ROOT).decode().split("\0")
        )
        for name in files:
            path = Path(name)
            self.assertFalse(
                set(path.parts)
                & {
                    ".venv",
                    "__pycache__",
                    ".pytest_cache",
                    ".mypy_cache",
                    ".ruff_cache",
                    "htmlcov",
                },
                name,
            )
            self.assertFalse(name.startswith(("results/", "outputs/", "runs/")), name)
            self.assertFalse(
                path.name in {".env", "id_rsa", "id_ed25519", "coverage.xml", "coverage.json"}
                or path.name.startswith((".env.", ".coverage"))
                or path.suffix in {".key", ".pem", ".p12"},
                name,
            )

    def test_jain_scale_and_tails(self) -> None:
        for unit in (1e-250, 1.0, 1e250):
            self.assertEqual(jain_index([unit, unit]), 1)
            self.assertEqual(jain_index([unit, 0]), 0.5)
        for confidence in (1e-10, 0.95, math.nextafter(1.0, 0.0)):
            # df=1, symmetric values with mean 0 and SEM 1
            q = describe([-1, 1], confidence).ci_high
            expected = (
                math.tan(math.pi * confidence / 2)
                if confidence < 0.5
                else 1 / math.tan(math.pi * (1 - confidence) / 2)
            )
            self.assertTrue(q is not None and math.isclose(q, expected, rel_tol=1e-12))
        self.assertGreater(describe([0, 1e-200], 0.95).sd or 0, 0)
        with self.assertRaises(ValidationError):
            describe([True], 0.95)

    def test_pairing_order_and_missing_reference(self) -> None:
        def row(policy: str, i: int, v: int | None) -> art.EpisodeMetrics:
            metric = MetricValue(
                Scope.TRAFFIC_CLASS, "all", "mean_latency_ms", v, "unserved" if v is None else None
            )
            return art.EpisodeMetrics(policy, i, i + 4, (metric,))

        episodes = [row("a", 0, None), row("a", 1, 5), row("b", 1, 6), row("b", 0, 10)]

        def summarize() -> str:
            return json.dumps(
                art.build_summary(
                    experiment_id="a",
                    config_hash="test",
                    root_seed=1,
                    seeds=[4, 5],
                    policies=["a", "b"],
                    reference_policy="a",
                    confidence_level=0.95,
                    episodes=episodes,
                )
            )

        result = json.loads(summarize())["paired_differences"]["comparisons"]["b"][0]
        self.assertEqual(
            (result["mean"], result["n_missing"], result["missing_reasons"]), (1, 1, ["unserved"])
        )
        episodes[-1] = episodes[-2]
        with self.assertRaises(art.VerificationError):
            summarize()

    def test_service_classification(self) -> None:
        flows = [
            sf.flow("x", 0, 0, 10, priority=Priority.HIGH),
            sf.flow("y", 0, 0, 2),
            sf.flow("z", 0, 0, 0),
            sf.flow("w", 2000, 0, 1),
        ]
        state = sf.template([sf.station("s", 0, 0, capacity_mbps=10)], flows)
        snap = sf.evaluate(state)
        self.assertEqual(
            dict(snap.flow_service),
            {
                "x": FlowService.SERVED,
                "y": FlowService.BLOCKED,
                "z": FlowService.SERVED,
                "w": FlowService.DISCONNECTED,
            },
        )
        failed = sf.evaluate(state, station_status={"s": SiteStatus.FAILED})
        self.assertEqual(set(failed.flow_service.values()), {FlowService.DISCONNECTED})
        samples = runner.samples_from_snapshots([snap], 1)
        rows = {
            v.metric: v.value
            for v in episode_metrics(
                samples, [], base_priorities={f.flow_id: f.priority for f in flows}
            )
            if v.scope_id == "all"
        }
        self.assertEqual(rows["sla_violation_ratio"], 1)
        self.assertEqual(rows["starvation_ratio"], 1 / 3)
        self.assertEqual(rows["disconnection_ratio"], 1 / 3)
        self.assertEqual(rows["delivery_ratio"], 10 / 13)
        self.assertEqual(rows["jain_fairness_index"], 1 / 3)

    def test_latency_at_budget_is_compliant(self) -> None:
        samples = fixture_samples()
        first = samples[0].state
        a = first.flows[0]
        samples[0] = replace(
            samples[0],
            state=replace(
                first, flows=(replace(a, latency_ms=a.latency_budget_ms), *first.flows[1:])
            ),
        )
        rows = {
            v.metric: v.value
            for v in episode_metrics(samples, [], base_priorities=BASE)
            if v.scope_id == "responder_video"
        }
        self.assertEqual(rows["sla_violation_ratio"], 2 / 3)
        self.assertEqual(rows["latency_budget_exceedance_ratio"], 2 / 3)

    def test_static_attributes_and_times(self) -> None:
        samples = fixture_samples()
        state = samples[-1].state
        changed = replace(state.flows[0], latency_budget_ms=500)
        samples[-1] = replace(samples[-1], state=replace(state, flows=(changed, *state.flows[1:])))
        with self.assertRaises(ValidationError):
            episode_metrics(samples, [], base_priorities=BASE)
        for t in (1e-12, 1e308):
            with self.assertRaises(ValidationError):
                to_ms(t, where="test")

    def test_provenance_contract(self) -> None:
        git: dict[str, Any] = {
            "available": True,
            "commit": "a" * 40,
            "branch": "research/v2",
            "dirty": False,
            "changed_paths": 0,
            "untracked_paths": 0,
            "tracked_diff_sha256": "sha256:" + "b" * 64,
        }
        validate_provenance({**PROVENANCE, "git": git})
        for key, bad in (
            ("created_utc", "2026-01-01T10:00:00"),
            ("command", ["/private/a"]),
            ("python", {}),
            ("platform", False),
            ("git", {"available": 1}),
            ("git", {"available": False}),
            ("git", {**git, "commit": "unknown"}),
            ("git", {**git, "untracked_paths": 2}),
            ("git", {**git, "tracked_diff_sha256": "wrong"}),
            ("uv_lock_sha256", "short"),
        ):
            with self.subTest(field=key), self.assertRaises(ValueError):
                record: dict[str, Any] = {**PROVENANCE, key: bad}
                validate_provenance(record)

    def test_malformed_records(self) -> None:
        for bad in ('{"x":0,"x":1}', "NaN", "-Infinity", "1e999"):
            with self.assertRaises(art.VerificationError):
                art.strict_json(bad)
        for key, value in (
            ("scenario", []),
            ("experiment_id", 1),
            ("assumptions", [42]),
            ("policies", {}),
        ):
            data = tomllib.loads(small_toml())
            data[key] = value
            with self.assertRaisesRegex(ConfigError, key):
                parse_config(data)

    def test_lossy_toml_numbers(self) -> None:
        for value in (2**53 + 1, 10**400):
            with self.assertRaisesRegex(ConfigError, "capacity_mbps"):
                parse_config(
                    tomllib.loads(
                        small_toml().replace("capacity_mbps = 150.0", f"capacity_mbps = {value}", 1)
                    )
                )
        with self.assertRaises(art.VerificationError):
            art.strict_json("1e999")
        record = collect_provenance(["run", "/private/folder/example.toml"])
        self.assertNotIn("/private/", json.dumps(record))


@sf.requires_simpy
class IntegrityTest(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.run_data = runner.run_experiment(small_config(duration_s="60", replications=1), 9)
        self.out = self.folder / "run"

    def test_consistent_edit(self) -> None:
        # Regenerate metrics, summary and every hash after falsifying utilization.
        run = self.run_data
        ep = run.episodes[0]
        sample = ep.samples[0]
        forged = replace(sample, station_utilization={k: 0.0 for k in sample.station_utilization})
        samples = (forged, *ep.samples[1:])
        metrics = episode_metrics(
            samples, ep.result.events, base_priorities=runner.base_priorities(run.config)
        )
        self.assertNotEqual(metrics, ep.metrics)
        edited = replace(ep, samples=samples, metrics=metrics)
        art.write_run(replace(run, episodes=(edited, *run.episodes[1:])), self.out, PROVENANCE)
        self.assertIn("ground_truth.jsonl differs", str(art.verify_run(self.out)))

    def test_manifest_and_links(self) -> None:
        art.write_run(self.run_data, self.out, PROVENANCE)
        self.assertEqual(art.verify_run(self.out), [])
        path = self.out / art.MANIFEST
        original = path.read_bytes()
        for key, value in (
            ("replications", True),
            ("policies", []),
            ("format_versions", {}),
            ("provenance", {}),
        ):
            path.write_text(json.dumps({**json.loads(original), key: value}), encoding="utf-8")
            self.assertTrue(art.verify_run(self.out))
        path.write_text("[]", encoding="utf-8")
        self.assertTrue(art.verify_run(self.out))
        path.write_bytes(original)
        real = path.rename(self.folder / "outside")
        path.symlink_to(real)
        self.assertTrue(art.verify_run(self.out))
        with self.assertRaises(ValueError):
            art.write_run(self.run_data, self.folder / ".." / "never", PROVENANCE)
        alias = self.folder / "alias"
        alias.symlink_to(self.out, target_is_directory=True)
        with self.assertRaises(ValueError):
            art.write_run(self.run_data, alias / "other", PROVENANCE)

    def test_empty_destination_race(self) -> None:
        publish = art._publish

        def race(source: Path, target: Path) -> None:
            target.mkdir()
            publish(source, target)

        with patch.object(art, "_publish", race), self.assertRaises(FileExistsError):
            art.write_run(self.run_data, self.out, PROVENANCE)
        self.assertEqual(list(self.out.iterdir()), [])
        self.assertEqual(list(self.folder.iterdir()), [self.out])
