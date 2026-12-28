# Experiment Protocol (Phase 1D, extended in Phase 2B)

How FireNet experiments are configured, run, recorded and verified. Every
scenario and parameter in this repository is **illustrative and
uncalibrated**. Outputs describe the simulation model, not real networks,
and are **not operational emergency guidance**.

## 1. Running

```bash
uv run python -m firenet.experiments run configs/synthetic_wildfire_smoke.toml --seed 0
uv run python -m firenet.experiments verify results/synthetic-wildfire-smoke/seed-0
# with stochastic site failure and repair (config_version 2):
uv run python -m firenet.experiments run configs/synthetic_wildfire_failures_smoke.toml --seed 0
```

- `--seed` is the **root seed** (an integer from 0 to 2⁶⁴ − 1).
- The default output directory is `results/<experiment_id>/seed-<N>`
  (git-ignored). `--output DIR` chooses another location.
- **Results are never overwritten.** If the directory exists, including an
  empty one, the run stops with exit code 2. Files are written into a
  hidden staging directory next to the target, which is renamed into place
  only after every file, including the manifest, is complete. If writing
  fails, cleanup is attempted. Publication uses atomic no-replace rename
  on supported Linux, macOS and Windows filesystems and fails closed if
  unavailable. This protects against a competing destination, including
  an empty directory. It does not guarantee durability after power loss.
  Use a trusted parent directory that cannot be changed by other users.
  Paths containing symlinks or parent traversal are rejected. Keep custom
  output paths outside Git or under the ignored results directories.
- `verify` exits with 0 if the run verifies and 1 otherwise (§6).

## 2. Design of a run

- **Replications.** Replication `r` (0-based) uses seed
  `RandomStreams(root_seed).replication(r).root_seed`, a SHA-256 derivation
  (`core.rng`). Adding replications does not change the seeds of existing
  ones.
- **Matched policies (common random numbers).** Every configured policy
  runs on **every** replication seed. In one replication, all policies see
  the same scenario, the same exogenous realization and the same
  observation-noise draws (simulation_model.md §5). Differences between
  policies are therefore paired by replication.
- **Exogenous realization (Phase 2B).** Before any episode, one
  `ExogenousRealization` per replication is generated from the
  configuration and the replication seed alone
  (`runner.realizations_for`). Schedule mode (no failure groups) returns the
  scripted schedule unchanged; stochastic mode adds failure/repair changes
  (simulation_model.md §9). The same realization drives every policy of the
  replication, and `verify` checks this from the trace.
- **Fresh policies.** Each episode gets a new policy instance built from the
  configuration, so no state carries over between episodes or replications.
- **Ground-truth isolation.** Policies receive only `Observation` objects
  inside `network.run_episode`. Ground truth reaches only the metrics and
  artifacts, which are adapted in the `experiments` composition root.
- **Order.** Episodes are run and recorded replication by replication, and
  within a replication in the configured policy order.

## 3. Configuration (TOML, `config_version` 1 or 2)

Parsed with Python 3.12's `tomllib`, so no new dependency is needed. The
parser is strict:

- except for explicitly optional tables, every key is required, and there are no defaults;
- unknown keys are rejected at every level;
- types must match. An integer is accepted where a real number is expected
  and is converted to float. A boolean is never accepted as a number. NaN
  and infinity are rejected;
- every domain constructor re-checks its invariants (for example,
  capacities > 0 and times that are multiples of 1 ms), and errors name the
  location (`synthetic.toml.scenario.base_stations[0]: ...`);
- the schedule is checked against the scenario (known sites, times within
  the horizon).

| Section | Keys |
|---|---|
| root | `config_version`, `experiment_id`, `description`, `assumptions` (non-empty list) |
| `[run]` | `replications` (1–10 000), `confidence_level` (0–1, exclusive), `reference_policy` (a configured policy kind) |
| `[scenario]` | `scenario_id`, `description`, `duration_s`, `population_at_risk`, `assumptions`, `area = {width_m, height_m}`, `incident = {x_m, y_m, radius_m, start_s}` |
| `[[scenario.base_stations]]` | `station_id`, `x_m`, `y_m`, `coverage_radius_m`, `capacity_mbps`, `status` |
| `[[scenario.edge_servers]]` | `server_id`, `x_m`, `y_m`, `max_sessions`, `processing_delay_ms`, `status` |
| `[[scenario.flows]]` | `flow_id`, `traffic_class`, `base_priority` (`BACKGROUND`, `STANDARD`, `HIGH`, `MISSION_CRITICAL`), `x_m`, `y_m`, `demand_mbps`, `latency_budget_ms` |
| `[schedule]`, `[[schedule.site_changes]]` | `time_s`, `site_kind` (`base_station`, `edge_server`), `site_id`, `status`. Use `site_changes = []` for no changes. |
| `[environment]` | `decision_interval_s`; `[environment.network]` and `[environment.observation]` with every parameter of `NetworkModelParameters` and `ObservationModelParameters` |
| `[exogenous]` (version 2 only, required there) | `failure_groups`: an array of tables; `failure_groups = []` keeps schedule mode |
| `[[exogenous.failure_groups]]` | `group_id`, `site_kind`, `site_ids` (non-empty, unique); optional sub-tables `equipment` and `power` (at least one; an absent table disables that process) |
| `[exogenous.failure_groups.equipment]` | `mean_time_to_failure_s`, `mean_time_to_repair_s` (> 0), `basis = "illustrative"` |
| `[exogenous.failure_groups.power]` | `mean_time_between_interruptions_s`, `mean_interruption_duration_s` (> 0), `battery_autonomy_s` (≥ 0), `battery_status` (`operational` or `degraded`), `basis = "illustrative"` |
| `[[policies]]` | `kind = "no-op"`; `kind = "static-priority"` with `hold_s` and `class_priorities = {<traffic_class> = "<PRIORITY>"}`; `kind = "rule-based-v1"` with `hold_s`, `qod_priority`, `qod_classes`, `edge_classes`. Each kind appears at most once. |

**Versions.** Version 1 files stay valid; an `[exogenous]` table in a
version 1 file is rejected as an unknown key, and a version 2 file must
have one. Stochastic sites must exist, must not start failed, must not also
have scripted changes, and belong to at most one group. `basis` admits only
`illustrative` until verified sources support other values.

**Config hash.** The parsed configuration is normalized to plain JSON
(`config.json`, canonical: sorted keys, no whitespace, UTF-8) and hashed
with SHA-256. Formatting, comments, key order and `150` versus `150.0` do
not change the hash. Any value change in any section does (tested). A version 1 config has no
`exogenous` key in its normalized form, so its hash is the Phase 1D hash
(tested against a stored Phase 1D manifest).

The example `configs/synthetic_wildfire_smoke.toml` restates the synthetic
wildfire scenario and the illustrative parameters. A test checks that it is
identical to `simulation.synthetic_wildfire()` and
`experiments.demo.illustrative_config()`. With three replications it is a
**smoke test only**.

## 4. Artifacts

| File | Content | Format version |
|---|---|---|
| `config.json` | normalized configuration; `sha256(file) = config_sha256` | `config_version` 1 or 2 |
| `scenario.json` | `core.dumps(scenario)`; `sha256(file)` is the scenario fingerprint | core `schema_version` 1 |
| `schedule.json` | `core.dumps(schedule)` of the **scripted** schedule | core `schema_version` 1 |
| `exogenous.jsonl` | header line (mode, stream derivation, parameter basis), then per replication `{"record":"realization","replication","seed","realization_fingerprint","schedule_fingerprint","realization":<envelope>}` | `exogenous_artifact_version` 1, `realization_version` 1 (manifest version 2 only) |
| `trace.jsonl` | header line, then `{"record":"event","policy","replication","seed","event":<core envelope>}` per event | `trace_artifact_version` 1, payload version 1 |
| `ground_truth.jsonl` | header line, then one sample record per epoch and episode (below) | `ground_truth_version` 1 |
| `metrics.csv` | `policy,replication,seed,scope,scope_id,metric,unit,value,missing_reason` | `metrics_csv_version` 1, `metrics_version` 1 |
| `summary.json` | per-policy statistics and paired differences | `summary_version` 1 |
| `manifest.json` | artifact hashes and sizes, format versions, seeds, `exogenous_mode`, provenance | `manifest_version` 2 (1 for Phase 1D runs) |

**Ground-truth sample record:** `policy`, `replication`, `seed`, `index`,
`valid_from_s`, `valid_until_s`, `weight_s`, `interval_kind` (`full`,
`partial` or `terminal`), `state` (core envelope of `NetworkState`),
`station_utilization`, `edge_utilization` (`null` = site failed) and
`flow_service` (`served`, `blocked` or `disconnected`). The header records
the horizon, the decision interval and the sample-and-hold semantics. This
artifact replaces the `STATE_SAMPLED` event kind proposed in Phase 1C, so
core `SCHEMA_VERSION` stays 1.

**Numbers.** JSON and JSONL use the shortest round-trip representation of
floats. NaN and infinity cannot occur: writers use `allow_nan=False`,
metric values are validated as finite, and a missing value is `null` (JSON)
or an empty field with a reason (CSV).

## 5. Determinism guarantee

The eight files `config.json`, `scenario.json`, `schedule.json`,
`exogenous.jsonl`, `trace.jsonl`, `ground_truth.jsonl`, `metrics.csv` and
`summary.json` (seven for manifest version 1, without `exogenous.jsonl`)
are **byte-identical** across runs and separate processes. This holds for the
same configuration, root seed, source tree (git commit and diff) and
Python/dependency environment, and it is tested with two subprocesses that
use different `PYTHONHASHSEED` values.

`manifest.json` is **excluded** from this guarantee. Its `provenance`
section records the UTC creation time, a command with the config basename and seed, the Python version and
implementation, the platform, the `firenet` and `simpy` versions, the SHA-256
of `uv.lock`, and git state: commit, branch, dirty flag, number of changed
and untracked paths, and the SHA-256 of `git diff HEAD`. Untracked files
are counted but not hashed. Absolute paths are not recorded. Its `artifacts`
hashes are themselves deterministic.

Bit-identical results are claimed only for the pinned environment (Python
3.12, locked dependencies, same platform). `random.Random.random()` is
stable across Python versions; `math.lgamma` and other libm functions used
in the statistics may differ in the last bits between platforms.

## 6. Verification

`verify` (`experiments.artifacts.verify_run`):

1. reads `manifest_version` first (1 or 2; anything else fails) and
   requires exactly the files of that layout plus the manifest, as regular
   files, then verifies the sizes and SHA-256 digests of the deterministic
   files,
2. strictly decodes the normalized configuration, checks canonical encoding
   and verifies the expected number of ground-truth samples,
3. replays all episodes from that configuration and the recorded root seed,
   checks event order, payloads and ground-truth intervals; for version 2
   it decodes every stored realization, checks its fingerprint, compares it
   with the regenerated one and checks from the trace that every episode
   of the replication consumed it; then it compares all recomputed
   artifacts byte for byte in the recorded layout,
4. rebuilds manifest fields including versions, seeds and policy order,
   checks provenance structure and compares the deterministic metadata.

**Phase 1D compatibility.** A manifest version 1 run is replayed with the
current code and rendered in the version 1 layout, which is defined only
for version 1 (schedule mode) configurations. A test rebuilds a genuine
run directory written by `58769dd` from its stored manifest and config
(`tests/fixtures/phase1d_run/`) and verifies it, which holds only if the
current code reproduces the Phase 1D bytes exactly.

Verification requires SimPy, a matching source tree and a compatible
environment. It costs approximately another run. A mismatch can indicate
environment drift or a changed implementation as well as edited data.
Use resource limits when handling large inputs.

**Integrity and authenticity.** Rewriting ground truth, metrics, summaries
and hashes together fails if the outputs disagree with replay. A complete
replacement run with its own coherent inputs can pass. The manifest is
unsigned and self-reported provenance cannot prove who ran the model, when,
or which source was used. For a trusted comparison, retain an independent
authenticated manifest digest and the source and inputs outside the run.
Replay cannot detect a modeling error shared with the writer.

## 7. Statistical reporting

See [metrics.md](metrics.md) §8. In short:

- the unit of analysis is the replication;
- intervals are Student-t intervals with stated assumptions;
- comparisons use paired per-replication differences against
  `reference_policy`;
- fewer than two defined values give no interval;
- no significance tests or superiority claims are made.

Raising a claim's evidence level needs what
[research_questions.md](research_questions.md) lists (for `E1`, at least 30
replications among other requirements). Smoke runs do not qualify.
