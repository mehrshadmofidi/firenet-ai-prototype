"""Strict TOML experiment configuration: validation, normalization and hashing."""

import tempfile
import tomllib
import unittest
from pathlib import Path

from firenet.experiments import demo
from firenet.experiments.config import (
    ConfigError,
    RuleBasedV1Spec,
    StaticPrioritySpec,
    build_policy,
    config_sha256,
    load_config,
    normalized_config,
    parse_config,
)
from firenet.simulation import synthetic_wildfire
from tests._paths import REPO_ROOT

EXAMPLE = REPO_ROOT / "configs" / "synthetic_wildfire_smoke.toml"
TEXT = EXAMPLE.read_text(encoding="utf-8")


def parse(text: str) -> object:
    return parse_config(tomllib.loads(text), source="test")


def edited(old: str, new: str, text: str = TEXT) -> str:
    assert text.count(old) >= 1, old
    return text.replace(old, new, 1)


class ExampleConfigTest(unittest.TestCase):
    def test_example_restates_the_synthetic_scenario_exactly(self) -> None:
        config = load_config(EXAMPLE)
        bundle = synthetic_wildfire()
        self.assertEqual(config.scenario, bundle.scenario)
        self.assertEqual(config.schedule, bundle.schedule)
        self.assertEqual(config.environment, demo.illustrative_config())
        self.assertEqual(config.policy_names, ("no-op", "static-priority", "rule-based-v1"))
        self.assertEqual(
            [p.name for p in demo.baseline_policies()],
            [build_policy(spec).name for spec in config.policies],
        )

    def test_policy_specs_build_fresh_configured_instances(self) -> None:
        config = load_config(EXAMPLE)
        static = next(s for s in config.policies if isinstance(s, StaticPrioritySpec))
        rule = next(s for s in config.policies if isinstance(s, RuleBasedV1Spec))
        self.assertIsNot(build_policy(static), build_policy(static))
        self.assertEqual(
            dict(build_policy(static).class_priorities),  # type: ignore[attr-defined]
            dict(demo.baseline_policies()[1].class_priorities),  # type: ignore[attr-defined]
        )
        self.assertEqual(build_policy(rule).config, demo.baseline_policies()[2].config)  # type: ignore[attr-defined]


class HashTest(unittest.TestCase):
    def test_hash_ignores_formatting(self) -> None:
        base = config_sha256(load_config(EXAMPLE))
        reformatted = edited("capacity_mbps = 150.0", "capacity_mbps = 150   # same value")
        reformatted = edited("replications = 3", "replications = 3\n# a comment", reformatted)
        reordered = edited(
            "config_version = 1\nexperiment_id",
            'experiment_id = "synthetic-wildfire-smoke"\nconfig_version = 1\n#',
            reformatted,
        )
        self.assertEqual(config_sha256(parse(reordered)), base)  # type: ignore[arg-type]

    def test_hash_covers_every_section(self) -> None:
        base = config_sha256(load_config(EXAMPLE))
        changes = [
            ("replications = 3", "replications = 4"),
            ("confidence_level = 0.95", "confidence_level = 0.9"),
            ("demand_mbps = 90.0", "demand_mbps = 91.0"),
            ("time_s = 600.0", "time_s = 630.0"),
            ("missing_probability = 0.05", "missing_probability = 0.06"),
            ("hold_s = 90.0                    # no V1", "hold_s = 60.0 #"),
            ("Smoke test of the experiment pipeline", "Smoke test of the pipeline"),
        ]
        for old, new in changes:
            with self.subTest(change=new):
                self.assertNotEqual(config_sha256(parse(edited(old, new))), base)  # type: ignore[arg-type]

    def test_normalized_config_is_plain_json(self) -> None:
        normalized = normalized_config(load_config(EXAMPLE))
        self.assertEqual(
            sorted(normalized),
            [
                "assumptions",
                "config_version",
                "description",
                "environment",
                "experiment_id",
                "policies",
                "run",
                "scenario",
                "schedule",
            ],
        )


class StrictValidationTest(unittest.TestCase):
    # (name, old text, new text, expected fragment of the error message)
    CASES = (
        ("unknown root key", "config_version = 1", "config_version = 1\nseed = 3", "['seed']"),
        (
            "unknown nested key",
            "decision_interval_s = 30.0",
            "decision_interval_s = 30.0\nfoo = 1",
            "environment: unknown key(s) ['foo']",
        ),
        (
            "unknown inline-table key",
            "radius_m = 1000.0,",
            "radius_m = 1000.0, z_m = 1.0,",
            "incident: unknown key(s) ['z_m']",
        ),
        (
            "unknown array-item key",
            'station_id = "bs-north"',
            'station_id = "bs-north"\nheight_m = 30.0',
            "base_stations[0]: unknown key(s)",
        ),
        (
            "unknown policy key",
            'kind = "no-op"',
            'kind = "no-op"\nhold_s = 1.0',
            "policies[0]: unknown key(s) ['hold_s']",
        ),
        ("missing key", "population_at_risk = 1240\n", "", "population_at_risk: missing"),
        ("missing table", "[run]\n", "[runs]\n", "run: missing"),
        (
            "boolean for a number",
            "capacity_mbps = 150.0",
            "capacity_mbps = true",
            "expected a number",
        ),
        (
            "string for a number",
            "capacity_mbps = 150.0",
            'capacity_mbps = "150"',
            "expected a number",
        ),
        ("float for an integer", "max_sessions = 3", "max_sessions = 3.0", "expected an integer"),
        ("nan", "capacity_mbps = 150.0", "capacity_mbps = nan", "must be finite"),
        ("infinity", "capacity_mbps = 150.0", "capacity_mbps = inf", "must be finite"),
        ("config version", "config_version = 1", "config_version = 3", "only [1, 2] supported"),
        ("unknown enum value", 'status = "operational"', 'status = "on_fire"', "'on_fire' is not"),
        (
            "unknown priority",
            'base_priority = "STANDARD"',
            'base_priority = "standard"',
            "'standard' is not",
        ),
        (
            "unknown traffic class",
            'traffic_class = "responder_video"',
            'traffic_class = "drone"',
            "'drone' is not",
        ),
        ("unknown policy kind", 'kind = "no-op"', 'kind = "random"', "'random' is not"),
        (
            "duplicate policy",
            'edge_classes = ["responder_video"]',
            'edge_classes = ["responder_video"]\n\n[[policies]]\nkind = "no-op"',
            "each kind at most once",
        ),
        (
            "reference not configured",
            'reference_policy = "no-op"',
            'reference_policy = "x"',
            "test: run.reference_policy",
        ),
        ("zero replications", "replications = 3", "replications = 0", "run.replications"),
        (
            "confidence of 1",
            "confidence_level = 0.95",
            "confidence_level = 1.0",
            "run.confidence_level",
        ),
        (
            "no assumptions",
            'assumptions = [\n    "Smoke',
            'assumptions = []\nx = [\n    "Smoke',
            "at least one assumption",
        ),
        (
            "domain invariant",
            "capacity_mbps = 150.0",
            "capacity_mbps = -1.0",
            "base_stations[0]: BaseStation.capacity_mbps",
        ),
        ("schedule beyond horizon", "time_s = 600.0", "time_s = 1300.0", "after the end"),
        ("schedule unknown site", 'site_id = "bs-north"', 'site_id = "bs-west"', "'bs-west'"),
        (
            "unknown class in map",
            'responder_voice = "MISSION',
            'drones = "HIGH", responder_voice = "MISSION',
            "class_priorities: unknown key(s)",
        ),
        (
            "duplicate class list",
            '["responder_video"]',
            '["responder_video", "responder_video"]',
            "duplicate traffic class",
        ),
        (
            "bad experiment id",
            'experiment_id = "synthetic-wildfire-smoke"',
            'experiment_id = "a b"',
            "experiment_id",
        ),
        (
            "non-ms interval",
            "decision_interval_s = 30.0",
            "decision_interval_s = 30.0005",
            "not a multiple of 1 ms",
        ),
        (
            "bad hold",
            "hold_s = 90.0\n# Illustrative",
            "hold_s = 0.0\n# Illustrative",
            "policies[1]: StaticPriorityPolicy.hold_s",
        ),
    )

    def test_every_violation_is_rejected_with_a_path(self) -> None:
        for name, old, new, fragment in self.CASES:
            with self.subTest(case=name):
                with self.assertRaises(ConfigError) as caught:
                    parse(edited(old, new))
                self.assertIn(fragment, str(caught.exception))

    def test_toml_level_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (
                ("invalid.toml", "config_version = = 1"),
                ("duplicate.toml", "a = 1\na = 2\n"),
            ):
                path = Path(tmp) / name
                path.write_text(text, encoding="utf-8")
                with self.subTest(file=name), self.assertRaises(ConfigError):
                    load_config(path)
            with self.assertRaises(ConfigError):
                load_config(Path(tmp) / "missing.toml")
            binary = Path(tmp) / "binary.toml"
            binary.write_bytes(b"\xff\xfe")
            with self.assertRaises(ConfigError):
                load_config(binary)

    def test_error_names_the_location(self) -> None:
        with self.assertRaises(ConfigError) as caught:
            parse(edited("capacity_mbps = 150.0", "capacity_mbps = -1.0"))
        self.assertIn("scenario.base_stations[0]", str(caught.exception))
        with self.assertRaises(ConfigError) as caught:
            parse(edited("decision_interval_s = 30.0", "decision_interval_s = 30.0\nfoo = 1"))
        self.assertIn("environment", str(caught.exception))
        self.assertIn("foo", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
