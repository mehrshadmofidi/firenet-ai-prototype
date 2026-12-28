"""Run artifacts: deterministic rendering, safe writing and integrity verification.

A run directory contains:

=====================  =========================================================
``config.json``        normalized configuration (canonical JSON; its SHA-256 is
                       the config hash)
``scenario.json``      core envelope of the scenario (``core.dumps``; its
                       SHA-256 is the scenario fingerprint)
``schedule.json``      core envelope of the *scripted* exogenous schedule
``exogenous.jsonl``    header line, then the exogenous realization of each
                       replication with its fingerprint (manifest version 2)
``trace.jsonl``        header line, then one line per event per episode
``ground_truth.jsonl`` header line, then one line per ground-truth sample
``metrics.csv``        one row per episode and metric (long format)
``summary.json``       replication statistics and paired differences
``manifest.json``      hashes of the files above, format versions, provenance
=====================  =========================================================

Every file except ``manifest.json`` is **byte-identical** for the same
configuration, root seed, source tree and Python/dependency environment.
``manifest.json`` adds a timestamp and machine details and is excluded from
that guarantee. Formats are specified in ``docs/experiment_protocol.md``.

**Versions.** New runs are written with manifest version 2. Manifest version
1 (Phase 1D, no ``exogenous.jsonl``) is still verified: :func:`verify_run`
reads the manifest version first and replays the run in that layout, which
is defined only for version 1 configurations (schedule mode).
"""

import csv
import ctypes
import hashlib
import io
import json
import math
import os
import shutil
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, cast

from firenet.core import (
    SCHEMA_VERSION,
    EventKind,
    JSONObject,
    JSONValue,
    check_event_order,
    dumps,
    fingerprint,
    from_envelope,
    to_envelope,
)
from firenet.experiments.config import canonical_json, normalized_config, parse_config, sha256_text
from firenet.experiments.provenance import validate_provenance
from firenet.experiments.runner import ExperimentRun, run_experiment
from firenet.metrics import (
    METRICS_VERSION,
    MetricValue,
    StateSample,
    check_episode,
    describe,
    paired_differences,
    to_ms,
)
from firenet.metrics.statistics import STATISTICS_METHOD, Description
from firenet.network import PAYLOAD_VERSION, validate_payload
from firenet.simulation import REALIZATION_VERSION, ExogenousMode, ExogenousRealization

MANIFEST_VERSION: Final = 2  # written by this version; 1 is still verified
SUPPORTED_MANIFEST_VERSIONS: Final = (1, 2)
EXOGENOUS_ARTIFACT_VERSION: Final = 1
TRACE_ARTIFACT_VERSION: Final = 1
GROUND_TRUTH_VERSION: Final = 1
METRICS_CSV_VERSION: Final = 1
SUMMARY_VERSION: Final = 1

MANIFEST: Final = "manifest.json"
EXOGENOUS: Final = "exogenous.jsonl"
_LAYOUT_V1: Final = (
    "config.json",
    "scenario.json",
    "schedule.json",
    "trace.jsonl",
    "ground_truth.jsonl",
    "metrics.csv",
    "summary.json",
)
#: Deterministic files per manifest version.
LAYOUTS: Final[dict[int, tuple[str, ...]]] = {
    1: _LAYOUT_V1,
    2: (*_LAYOUT_V1[:3], EXOGENOUS, *_LAYOUT_V1[3:]),
}
DETERMINISTIC_ARTIFACTS: Final = LAYOUTS[MANIFEST_VERSION]
STREAM_DERIVATION: Final = (
    "per site and process: RandomStreams(derive_seed(replication_seed, "
    "'exogenous.<process>.<site_kind>')).stream(site_id); processes: equipment-failure, "
    "equipment-repair, power-interruption, power-restoration"
)
METRICS_CSV_COLUMNS: Final = (
    "policy",
    "replication",
    "seed",
    "scope",
    "scope_id",
    "metric",
    "unit",
    "value",
    "missing_reason",
)
DISCLAIMER: Final = (
    "Outputs describe the FireNet simulation model under illustrative, uncalibrated "
    "assumptions. They are not measurements of, or claims about, any real network, and are "
    "not operational emergency guidance."
)
TIME_SEMANTICS: Final = (
    "sample-and-hold: each sample's state holds on [valid_from_s, valid_until_s); the "
    "last interval ends at the scenario horizon (partial if shorter than the decision "
    "interval, terminal with zero weight if the sample is taken at the horizon)"
)


@dataclass(frozen=True, slots=True)
class EpisodeMetrics:
    policy: str
    replication: int
    seed: int
    values: tuple[MetricValue, ...]


class VerificationError(Exception):
    """An artifact is missing, altered or internally inconsistent."""


# -- rendering ----------------------------------------------------------------


def _jsonl(records: Sequence[JSONObject]) -> str:
    return "".join(canonical_json(record) + "\n" for record in records)


def _pretty_json(value: JSONValue) -> str:
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"


def _format_value(value: float | int | None) -> str:
    if value is None:
        return ""
    return str(value) if type(value) is int else repr(float(value))


def render_metrics_csv(episodes: Sequence[EpisodeMetrics]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(METRICS_CSV_COLUMNS)
    for episode in episodes:
        for value in episode.values:
            writer.writerow(
                [
                    episode.policy,
                    episode.replication,
                    episode.seed,
                    value.scope.value,
                    value.scope_id,
                    value.metric,
                    value.unit,
                    _format_value(value.value),
                    value.missing_reason or "",
                ]
            )
    return buffer.getvalue()


def _description_json(description: Description) -> JSONObject:
    return {
        "n_total": description.n_total,
        "n": description.n,
        "n_missing": description.n_missing,
        "mean": description.mean,
        "sd": description.sd,
        "sem": description.sem,
        "ci_low": description.ci_low,
        "ci_high": description.ci_high,
        "min": description.minimum,
        "max": description.maximum,
        "note": description.note,
    }


def build_summary(
    *,
    experiment_id: str,
    config_hash: str,
    root_seed: int,
    seeds: Sequence[int],
    policies: Sequence[str],
    reference_policy: str,
    confidence_level: float,
    episodes: Sequence[EpisodeMetrics],
) -> JSONObject:
    """Per-policy replication statistics and paired differences against the reference."""
    table: dict[tuple[str, tuple[str, str, str]], list[MetricValue]] = {}
    keys: list[tuple[str, str, str]] = []
    units: dict[tuple[str, str, str], str] = {}
    expected = {(policy, r) for policy in policies for r in range(len(seeds))}
    seen: set[tuple[str, int]] = set()
    for episode in sorted(episodes, key=lambda e: e.replication):
        pair = episode.policy, episode.replication
        if pair not in expected or pair in seen or seeds[episode.replication] != episode.seed:
            raise VerificationError("duplicate or unmatched episode")
        seen.add(pair)
        if len({v.key for v in episode.values}) != len(episode.values):
            raise VerificationError("duplicate episode metric")
        for value in episode.values:
            if value.key not in units:
                keys.append(value.key)
                units[value.key] = value.unit
            table.setdefault((episode.policy, value.key), []).append(value)
    if seen != expected or len(set(seeds)) != len(seeds):
        raise VerificationError("missing episode or repeated replication seed")
    for policy in policies:
        for key in keys:
            if len(table.get((policy, key), [])) != len(seeds):
                raise VerificationError(f"{policy}/{key}: not one value per replication")

    def rows(
        sources: tuple[str, ...], values_of: Mapping[tuple[str, str, str], list[float | int | None]]
    ) -> list[JSONValue]:
        out: list[JSONValue] = []
        for key in keys:
            reasons = sorted(
                {
                    v.missing_reason
                    for source in sources
                    for v in table[(source, key)]
                    if v.missing_reason
                }
            )
            row: JSONObject = {
                "scope": key[0],
                "scope_id": key[1],
                "metric": key[2],
                "unit": units[key],
                **_description_json(describe(values_of[key], confidence_level)),
                "missing_reasons": cast(list[JSONValue], reasons),
            }
            out.append(row)
        return out

    per_policy: JSONObject = {}
    values: dict[str, dict[tuple[str, str, str], list[float | int | None]]] = {}
    for policy in policies:
        values[policy] = {key: [v.value for v in table[(policy, key)]] for key in keys}
        per_policy[policy] = rows((policy,), values[policy])
    comparisons: JSONObject = {}
    for policy in policies:
        if policy == reference_policy:
            continue
        differences = {
            key: cast(
                list[float | int | None],
                paired_differences(values[policy][key], values[reference_policy][key]),
            )
            for key in keys
        }
        comparisons[policy] = rows((policy, reference_policy), differences)
    return {
        "summary_version": SUMMARY_VERSION,
        "experiment_id": experiment_id,
        "config_sha256": config_hash,
        "root_seed": root_seed,
        "replications": len(seeds),
        "replication_seeds": list(seeds),
        "policies": list(policies),
        "confidence_level": confidence_level,
        "method": STATISTICS_METHOD,
        "unit_of_analysis": "replication: one episode per policy and replication seed",
        "statistics": per_policy,
        "paired_differences": {
            "reference_policy": reference_policy,
            "definition": "per replication seed: policy value - reference value; pairs with "
            "a missing value on either side are excluded",
            "comparisons": comparisons,
        },
        "interpretation": "Descriptive statistics and confidence intervals only. No "
        "significance test or superiority claim is made. " + DISCLAIMER,
    }


def _interval_kind(sample: StateSample, interval_ms: int) -> str:
    weight = sample.weight_ms
    if weight == 0:
        return "terminal"
    return "full" if weight == interval_ms else "partial"


def _check_layout(run: ExperimentRun, manifest_version: int) -> tuple[str, ...]:
    if type(manifest_version) is not int or manifest_version not in SUPPORTED_MANIFEST_VERSIONS:
        raise VerificationError(f"unsupported manifest version {manifest_version!r}")
    if manifest_version == 1 and (
        run.config.config_version != 1
        or any(r.mode is not ExogenousMode.SCHEDULE for r in run.realizations)
    ):
        raise VerificationError("manifest version 1 holds only version 1 (schedule mode) configs")
    if len(run.realizations) != len(run.replication_seeds):
        raise VerificationError("one exogenous realization per replication is required")
    return LAYOUTS[manifest_version]


def exogenous_records(run: ExperimentRun, config_hash: str) -> list[JSONObject]:
    """Header plus one record per replication: realization, fingerprints, seed."""
    records: list[JSONObject] = [
        {
            "record": "header",
            "artifact": "firenet.exogenous",
            "exogenous_artifact_version": EXOGENOUS_ARTIFACT_VERSION,
            "realization_version": REALIZATION_VERSION,
            "core_schema_version": SCHEMA_VERSION,
            "experiment_id": run.config.experiment_id,
            "config_sha256": config_hash,
            "root_seed": run.root_seed,
            "mode": run.config.exogenous.mode.value,
            "stream_derivation": STREAM_DERIVATION,
            "parameter_basis": "illustrative: no failure, repair or power parameter is calibrated",
        }
    ]
    for realization, seed in zip(run.realizations, run.replication_seeds, strict=True):
        records.append(
            {
                "record": "realization",
                "replication": realization.replication,
                "seed": seed,
                "realization_fingerprint": fingerprint(realization),
                "schedule_fingerprint": fingerprint(realization.schedule()),
                "realization": to_envelope(realization),
            }
        )
    return records


def render_artifacts(
    run: ExperimentRun, *, manifest_version: int = MANIFEST_VERSION
) -> dict[str, bytes]:
    """All deterministic artifacts of a run, as bytes, in the layout of ``manifest_version``."""
    layout = _check_layout(run, manifest_version)
    config = run.config
    config_text = canonical_json(normalized_config(config))
    config_hash = sha256_text(config_text)
    interval_ms = to_ms(config.environment.decision_interval_s, where="decision_interval_s")
    trace: list[JSONObject] = [
        {
            "record": "header",
            "artifact": "firenet.trace",
            "trace_artifact_version": TRACE_ARTIFACT_VERSION,
            "core_schema_version": SCHEMA_VERSION,
            "payload_version": PAYLOAD_VERSION,
            "experiment_id": config.experiment_id,
            "config_sha256": config_hash,
            "root_seed": run.root_seed,
        }
    ]
    truth: list[JSONObject] = [
        {
            "record": "header",
            "artifact": "firenet.ground_truth",
            "ground_truth_version": GROUND_TRUTH_VERSION,
            "core_schema_version": SCHEMA_VERSION,
            "experiment_id": config.experiment_id,
            "config_sha256": config_hash,
            "root_seed": run.root_seed,
            "horizon_s": config.scenario.duration_s,
            "decision_interval_s": config.environment.decision_interval_s,
            "time_semantics": TIME_SEMANTICS,
        }
    ]
    metrics: list[EpisodeMetrics] = []
    for episode in run.episodes:
        where: JSONObject = {
            "policy": episode.policy,
            "replication": episode.replication,
            "seed": episode.seed,
        }
        trace += [
            {"record": "event", **where, "event": to_envelope(e)} for e in episode.result.events
        ]
        for index, sample in enumerate(episode.samples):
            truth.append(
                {
                    "record": "sample",
                    **where,
                    "index": index,
                    "valid_from_s": sample.state.time_s,
                    "valid_until_s": sample.valid_until_s,
                    "weight_s": sample.weight_ms / 1_000,
                    "interval_kind": _interval_kind(sample, interval_ms),
                    "state": to_envelope(sample.state),
                    "station_utilization": dict(sample.station_utilization),
                    "edge_utilization": dict(sample.edge_utilization),
                    "flow_service": {k: v.value for k, v in sample.flow_service.items()},
                }
            )
        metrics.append(
            EpisodeMetrics(episode.policy, episode.replication, episode.seed, episode.metrics)
        )
    summary = build_summary(
        experiment_id=config.experiment_id,
        config_hash=config_hash,
        root_seed=run.root_seed,
        seeds=run.replication_seeds,
        policies=config.policy_names,
        reference_policy=config.reference_policy,
        confidence_level=config.confidence_level,
        episodes=metrics,
    )
    texts = {
        "config.json": config_text,
        "scenario.json": dumps(config.scenario),
        "schedule.json": dumps(config.schedule),
        "trace.jsonl": _jsonl(trace),
        "ground_truth.jsonl": _jsonl(truth),
        "metrics.csv": render_metrics_csv(metrics),
        "summary.json": _pretty_json(summary),
    }
    if EXOGENOUS in layout:
        texts[EXOGENOUS] = _jsonl(exogenous_records(run, config_hash))
    return {name: texts[name].encode("utf-8") for name in layout}


def _sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def build_manifest(
    run: ExperimentRun,
    files: Mapping[str, bytes],
    provenance: JSONObject,
    *,
    manifest_version: int = MANIFEST_VERSION,
) -> JSONObject:
    layout = _check_layout(run, manifest_version)
    config = run.config
    versions: JSONObject = {
        "core_schema_version": SCHEMA_VERSION,
        "payload_version": PAYLOAD_VERSION,
        "trace_artifact_version": TRACE_ARTIFACT_VERSION,
        "ground_truth_version": GROUND_TRUTH_VERSION,
        "metrics_version": METRICS_VERSION,
        "metrics_csv_version": METRICS_CSV_VERSION,
        "summary_version": SUMMARY_VERSION,
        "config_version": config.config_version,
    }
    if manifest_version >= 2:
        versions["exogenous_artifact_version"] = EXOGENOUS_ARTIFACT_VERSION
        versions["realization_version"] = REALIZATION_VERSION
    manifest: JSONObject = {
        "manifest_version": manifest_version,
        "experiment_id": config.experiment_id,
        "config_sha256": _sha256(files["config.json"]),
        "root_seed": run.root_seed,
        "replications": config.replications,
        "replication_seeds": list(run.replication_seeds),
        "policies": list(config.policy_names),
        "format_versions": versions,
        "artifacts": {
            name: {"sha256": _sha256(files[name]), "bytes": len(files[name])} for name in layout
        },
        "determinism": {
            "byte_identical": list(layout),
            "excluded": [MANIFEST],
            "conditions": "same configuration, root seed, source tree (git commit and diff) "
            "and Python/dependency environment",
        },
        "provenance": provenance,
        "disclaimer": DISCLAIMER,
    }
    if manifest_version >= 2:
        manifest["exogenous_mode"] = config.exogenous.mode.value
    return manifest


# -- writing ------------------------------------------------------------------


def _safe_path(path: Path) -> None:
    if ".." in path.parts or any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError(f"unsafe artifact path: {path}")


def _publish(source: Path, target: Path) -> None:
    """Atomic no-replace, including a concurrently created empty destination."""
    if sys.platform == "win32":
        source.rename(target)
        return
    libc = ctypes.CDLL(None, use_errno=True)
    src, dst = os.fsencode(source), os.fsencode(target)
    if sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        # AT_FDCWD, RENAME_NOREPLACE
        result = libc.renameat2(-100, src, -100, dst, 1)
    elif sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        result = libc.renamex_np(src, dst, 4)  # RENAME_EXCL
    else:
        raise OSError("atomic no-replace rename unavailable on this platform")
    if result:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), target)


def write_run(run: ExperimentRun, output_dir: Path, provenance: JSONObject) -> Path:
    """Write all artifacts into a new directory. Never overwrites existing results.

    Files are written into a temporary sibling directory that is renamed
    into place only after every file, including the manifest, is complete.
    """
    _safe_path(output_dir)
    if output_dir.exists():
        raise FileExistsError(f"{output_dir} already exists; refusing to overwrite results")
    validate_provenance(provenance)
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=output_dir.parent, prefix=f".{output_dir.name}.partial-"))
    try:
        files = render_artifacts(run)
        for name, data in files.items():
            (staging / name).write_bytes(data)
        manifest = build_manifest(run, files, provenance)
        (staging / MANIFEST).write_text(_pretty_json(manifest), encoding="utf-8")
        if output_dir.exists():
            raise FileExistsError(f"{output_dir} appeared while writing; refusing to overwrite")
        _publish(staging, output_dir)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return output_dir


# -- verification -------------------------------------------------------------


def _reject_constant(token: str) -> object:
    raise VerificationError(f"non-finite number {token}")


def _reject_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise VerificationError(f"duplicate key {key!r}")
        result[key] = value
    return result


def _finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise VerificationError("overflowing JSON number")
    return value


def strict_json(text: str) -> Any:
    """Parse JSON, rejecting NaN/Infinity and duplicate keys."""
    return json.loads(
        text,
        parse_float=_finite_float,
        parse_constant=_reject_constant,
        object_pairs_hook=_reject_duplicates,
    )


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise VerificationError(message)


def _check_exogenous(files: dict[str, bytes], replay: ExperimentRun) -> None:
    """The stored realizations equal the regenerated ones, and every episode consumed them."""
    lines = files[EXOGENOUS].decode("utf-8").splitlines()
    _require(len(lines) == len(replay.realizations) + 1, "exogenous record count mismatch")
    for line, expected in zip(lines[1:], replay.realizations, strict=True):
        record = strict_json(line)
        _require(record.get("record") == "realization", "exogenous record kind")
        stored = from_envelope(record["realization"], ExogenousRealization)
        _require(
            record["realization_fingerprint"] == fingerprint(stored),
            f"replication {expected.replication}: realization fingerprint does not match content",
        )
        _require(
            stored == expected,
            f"replication {expected.replication}: realization differs from regeneration",
        )
        _require(
            record["schedule_fingerprint"] == fingerprint(stored.schedule()),
            f"replication {expected.replication}: schedule fingerprint mismatch",
        )
    starts = []
    for line in files["trace.jsonl"].decode("utf-8").splitlines()[1:]:
        record = strict_json(line)
        event = record["event"]["data"]
        if event["kind"] == EventKind.SCENARIO_STARTED.value:
            payload = event["payload"]
            starts.append(
                (
                    record["replication"],
                    record["policy"],
                    record["seed"],
                    payload["policy"],
                    payload["seed"],
                    payload["schedule_fingerprint"],
                )
            )
    expected_starts = []
    for realization in replay.realizations:
        schedule_hash = fingerprint(realization.schedule())
        for policy in replay.config.policy_names:
            expected_starts.append(
                (
                    realization.replication,
                    policy,
                    realization.seed,
                    policy,
                    realization.seed,
                    schedule_hash,
                )
            )
    _require(starts == expected_starts, "episode policy, seed or schedule mismatch")


def _verify_contents(files: dict[str, bytes], manifest: dict[str, Any], version: int) -> None:
    """Replay the validated configuration and compare every deterministic byte."""
    data = strict_json(files["config.json"].decode("utf-8"))
    config = parse_config(data, normalized=True)
    _require(
        canonical_json(normalized_config(config)).encode() == files["config.json"],
        "noncanonical config",
    )
    # Check the sample count before allocating the simulation timeline.
    horizon = to_ms(config.scenario.duration_s, where="scenario")
    interval = to_ms(config.environment.decision_interval_s, where="environment")
    count = (horizon // interval + 1) * len(config.policies) * config.replications
    _require(files["ground_truth.jsonl"].count(b"\n") == count + 1, "sample count mismatch")
    replay = run_experiment(config, manifest["root_seed"])
    for episode in replay.episodes:
        check_event_order(episode.result.events)
        for event in episode.result.events:
            validate_payload(event)
        check_episode(episode.samples, config.scenario.duration_s)
    if EXOGENOUS in files:
        _check_exogenous(files, replay)
    for name, expected in render_artifacts(replay, manifest_version=version).items():
        _require(files[name] == expected, f"{name} differs from recomputation")
    provenance = manifest["provenance"]
    _require(isinstance(provenance, dict), "invalid provenance")
    validate_provenance(provenance)
    expected_manifest = build_manifest(replay, files, provenance, manifest_version=version)
    _require(
        canonical_json(expected_manifest) == canonical_json(manifest), "manifest metadata mismatch"
    )


def verify_run(directory: Path) -> list[str]:
    """Verify local replay consistency. An unsigned manifest cannot prove origin.

    The manifest version selects the expected layout (version 1: Phase 1D,
    version 2: with ``exogenous.jsonl``); the run is then replayed in that layout.
    """
    try:
        _safe_path(directory)
        manifest_path = directory / MANIFEST
        if manifest_path.is_symlink() or not manifest_path.is_file():
            return [f"{MANIFEST}: expected a regular file"]
        try:
            manifest = strict_json(manifest_path.read_text(encoding="utf-8"))
        except (ValueError, VerificationError) as exc:
            return [f"{MANIFEST}: unreadable: {exc}"]
        _require(isinstance(manifest, dict), "invalid manifest")
        version = manifest.get("manifest_version")
        if type(version) is not int or version not in SUPPORTED_MANIFEST_VERSIONS:
            return [f"{MANIFEST}: unsupported manifest_version {version!r}"]
        layout = LAYOUTS[version]
        if {path.name for path in directory.iterdir()} != {*layout, MANIFEST}:
            return ["file set differs from required artifacts"]
        for name in layout:
            path = directory / name
            if path.is_symlink() or not path.is_file():
                return [f"{name}: expected a regular file"]
        files = {name: (directory / name).read_bytes() for name in layout}
        for name, data in files.items():
            entry = manifest["artifacts"][name]
            if entry != {"sha256": _sha256(data), "bytes": len(data)}:
                return [f"{name}: hash or size differs from the manifest"]
        _verify_contents(files, manifest, version)
    except Exception as exc:
        return [f"content check failed: {type(exc).__name__}: {exc}"]
    return []
