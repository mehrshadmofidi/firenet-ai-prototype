# Development Roadmap

See the [phase handoff](phase_handoff.md) for the current base commit,
review findings and outstanding approvals.

Each phase ends with a review gate. Work on the next phase starts only after
explicit approval. Sub-phases after 1A are **proposals** and may be revised
at each gate.

| Phase | Name | Status |
|---|---|---|
| 0 | Repository audit and V2 proposal | Done, approved |
| 1A | Project foundation | Done (`04ed2e4`) |
| 1B | Core domain model | Done (`8e00e08`) |
| 1C | Minimal SimPy environment and baseline policies | Done (`8d35420`) |
| 1D | Metrics, experiment runner, CI | Done (`58769dd`, CI run 50855954031 passed) |
| 2A | Scientific model design and fidelity planning | Design approved ([phase2a_design.md](phase2a_design.md)) |
| **2B** | **Stochastic exogenous realizations, site failure and repair** | **Approved** |
| 2C | Wildfire progression and backhaul | Planned (approved design) |
| 2D | Dynamic traffic, sessions and mobility | Planned (approved design) |
| 2E | Radio coverage and statistical protocol | Planned (approved design) |
| 3 | CAMARA adapters | Planned |
| 4 | MCP server and agent policies | Planned |
| 5 | Experiment campaigns and V2 dashboard | Planned |
| 6 | Reproducibility package and publication | Planned |

## Phase 1A: Project foundation

**Scope:** the `research/v2` branch, the `src/firenet` skeleton,
`pyproject.toml` (Python 3.12, uv, SimPy, an optional Streamlit extra),
`AGENTS.md` / `CLAUDE.md`, the documentation set and smoke tests.

**Acceptance criteria**
- [x] The V1 application, root README and requirements match `edb1ca5`.
  The preservation test also pins `.gitignore` with its approved additions.
- [x] The nine subpackages exist, each documented with its layering rule
  and status.
- [x] Importing `firenet` loads no Streamlit, pandas or SimPy.
- [x] The layering rules are enforced by a static test that has itself been
  shown to catch violations.
- [x] The tests pass on Python 3.12 using the standard library only.
- [x] Dependencies are locked and pytest, Ruff and mypy have run on Python 3.12.
- [x] Codex review, then commit (`04ed2e4`).

**Out of scope:** the simulation engine, MCP, CAMARA adapters, learning
algorithms, the dashboard, pushing, a license.

## Phase 1B: Core domain model

**Scope:** standard-library, immutable, validated types in `firenet.core`:
ground-truth network state (base stations, edge servers, traffic flows),
traffic classes and priorities, emergency scenarios, policy observations,
network actions, simulation events, named seeded RNG streams, and a
versioned JSON serialization contract with content fingerprints. The full
contract is in [core_domain.md](core_domain.md).

**Acceptance criteria**
- [x] Every type is a frozen, slotted, keyword-only dataclass with explicit
  units in its field names, and validates types, ranges and cross-object
  invariants at construction.
- [x] No research parameter has a default value; scenarios must list their
  assumptions.
- [x] Ground truth and observation are separate type hierarchies. Tests show
  that no ground-truth type or field is reachable from `Observation` and
  that policy-facing modules do not import ground truth.
- [x] Every type round-trips exactly through `dumps`/`loads` and
  `to_json_dict`/`from_json_dict`. Unknown, missing or mistyped fields,
  NaN/Infinity, duplicate keys and wrong schema versions are rejected.
- [x] The canonical text and fingerprint are pinned by known-answer tests.
- [x] The seed derivation and first draws are pinned by known-answer tests.
  Streams are independent of creation order, and replications are
  reproducible and distinct.
- [x] `pytest`, `ruff check`, `ruff format --check` and `mypy --strict`
  pass; branch coverage of `firenet.core` is ≥ 90 %.
- [x] No new dependencies; V1 files unchanged.
- [x] Codex review, then commit (`8e00e08`).

**Deferred from the original 1B proposal:** loading config files
(YAML/TOML). YAML would need a new dependency, and the experiment config
schema belongs with the runner, so it moves to 1D. The current `core.fingerprint`
covers domain objects such as scenarios. Hashing a complete run config
requires the future config schema.

**Out of scope:** the simulation engine, observation models, action effects,
policies, KPIs, MCP, CAMARA, the dashboard, live integrations.

## Phase 1C: Minimal environment and baselines

**Scope:** a deterministic SimPy clock; a documented analytic network model
(finite capacity, strict-priority max-min allocation, M/M/1
preemptive-priority latency, fluid overflow loss); an observation model
with delay, noise and missing data on a named RNG stream; an action
executor; versioned event payloads; the `Policy` protocol with the NoOp,
StaticPriority and RuleBasedV1 baselines; a synthetic scenario and a
headless demo. Details are in [simulation_model.md](simulation_model.md).

**Acceptance criteria**
- [x] Event order is deterministic (integer 1 ms ticks, total order). The
  same seed gives byte-identical traces and ground truth; different seeds
  directly change observation noise and missingness, which can change
  policy decisions and subsequent ground truth.
- [x] Effects reach ground truth only through the model. No performance
  value is hardcoded, and overload, zero capacity and unserved flows never
  yield NaN or infinity.
- [x] Capacity conservation, priority competition, failed sites, edge
  limits, hold expiry, repeated actions and rejections are tested.
- [x] Observations never contain future or hidden ground truth (delay,
  type-level and value-level tests). Missing data is `None`, never zero.
- [x] Baselines receive identical exogenous inputs and identical noise draws
  (common random numbers, verified by a mutation check).
- [x] V1's thresholds match V1's own source on 1,080 boundary and 5,000
  random cases. The partial V1-intent-to-V2-action mapping and the
  unsupported intents are documented and tested.
- [x] Every emitted event validates against payload version 1. Core
  `SCHEMA_VERSION` is unchanged, and the incompatible core changes are
  proposed, not implemented.
- [x] pytest, coverage, ruff, ruff format, mypy strict and
  `uv lock --check --offline` pass. The standard-library-only test run
  passes, with SimPy tests skipped.
- [x] Codex review, then commit (`8d35420`).

**Proposed for later (needs approval; would bump core `SCHEMA_VERSION`):**
`EventKind.ACTION_EXPIRED`, `EventKind.STATE_SAMPLED` (or a ground-truth
trace file; Phase 1D chose the separate ground-truth artifact instead), and
an observable coverage-quality field.

**Out of scope:** the 1D experiment runner, formal KPIs, replications and
statistics, CAMARA, MCP, learning, the dashboard, calibration.

## Phase 1D: Metrics, experiment runner and CI (done, `58769dd`)

**Scope:**
- formal metric definitions with tested aggregators
  ([metrics.md](metrics.md));
- a separately versioned ground-truth artifact;
- a strict TOML config loader (deferred from 1B) with a normalized config
  hash;
- the `python -m firenet.experiments run|verify` CLI writing eight
  artifacts with a manifest;
- matched replications with descriptive statistics, Student-t intervals and
  paired differences;
- a GitHub Actions workflow (not pushed or run).

The protocol is in [experiment_protocol.md](experiment_protocol.md).

**Acceptance criteria**
- [x] Metric fixtures are calculated by hand: volumes, availability,
  starvation, conditional latency, weighted quantiles, SLA, Jain's index,
  priority override, utilization and action counts.
- [x] Intervals are weighted correctly: integer-millisecond weights;
  partial final intervals count; terminal samples have zero weight;
  `Σ w = T`.
- [x] Missing values are never zero. Each carries a reason and is excluded
  from statistics. Availability, starvation, delivery and SLA are reported
  next to conditional latency.
- [x] No NaN or Infinity appears in JSON, JSONL or CSV (tested).
- [x] Config validation is strict: unknown, missing and mistyped keys,
  non-finite numbers, invalid enums, domain invariants and schedule errors
  are all rejected with their location (30 cases).
- [x] Artifacts are deterministic across separate processes (different
  `PYTHONHASHSEED`). Nondeterministic provenance is confined to
  `manifest.json`.
- [x] Replications are reproducible and matched: seeds come from the core
  derivation; every policy runs on every seed with a fresh instance.
- [x] Artifact integrity is verified: hashes, canonical encodings and a full
  recomputation of metrics and summary. Rehashed edits that disagree with replay are detected. Authenticity requires independent evidence.
- [x] Branch coverage is ≥ 85 % separately for `core`, `network`,
  `policies` and `metrics` (CI gate).
- [x] V1 files, `uv.lock` and core `SCHEMA_VERSION = 1` are unchanged; no
  new dependencies.
- [x] Codex review, then commit (`58769dd`). GitHub Actions run 50855954031
  on `58769dd` passed.

**Out of scope:** Phase 2 fidelity, calibration, campaigns with enough
replications for evidence, CAMARA, MCP, adaptive or learning policies, the
dashboard.

## Phase 2A: Scientific model design (design approved)

Design and literature report only, no code. The approved design, the
staged SimPy-first approach with an optional 5G-LENA validation track, and
the parameter-basis tags are in [phase2a_design.md](phase2a_design.md). The
status of every source is in
[literature/source_register.md](literature/source_register.md).

## Phase 2B: Stochastic exogenous realizations, site failure and repair (this phase)

**Scope:**
- one `ExogenousRealization` per replication, generated before any episode
  from the configuration and the replication seed, and consumed by every
  policy of that replication;
- per-entity random streams whose names pass the core stream-name check;
- an alternating renewal model of equipment failure and repair, with
  optional grid-power interruptions and a fixed battery autonomy
  ([simulation_model.md](simulation_model.md) section 9);
- config version 2 (`[exogenous]`), manifest version 2 with
  `exogenous.jsonl`, and a version-aware path that still verifies Phase 1D
  (manifest version 1) runs.

**Acceptance criteria**
- [x] Realizations are deterministic, differ between seeds and are
  identical for every policy of a replication (spy test; trace check in
  `verify`).
- [x] Stream isolation: adding a site or enabling another process never
  changes a site's draws; derivation pinned by known answers.
- [x] Exponential timing matches analytical expectations with fixed seeds
  and model-derived tolerances (mean, KS, long-run unavailability, battery
  depletion probability).
- [x] Competing failures, repair conditions, censoring, the 1 ms grid and
  the horizon boundaries are tested on hand timelines.
- [x] `verify` regenerates every realization and checks its fingerprint;
  rehashed edits of `exogenous.jsonl` are detected.
- [x] A genuine run directory written by `58769dd` verifies (stored
  manifest and config; the other files rebuilt), and version 1 configs
  reproduce the Phase 1D bytes.
- [x] Core `SCHEMA_VERSION = 1`, V1 files and `uv.lock` unchanged; no new
  dependencies; every failure parameter labelled illustrative.
- [x] Codex review and maintainer approval for the Phase 2B commit.

**Out of scope (deferred):** fire-dependent hazards and physical backhaul
(2C); dynamic demand denominators, sessions and mobility (2D); radio
coverage (2E). Blocked and disconnected keep their Phase 1D meaning: a
failed site is not live, so its flows are disconnected or attach elsewhere,
exactly as for scripted failures.

## Later phases (summary)
- **2C to 2E: Simulation fidelity.** As designed in
  [phase2a_design.md](phase2a_design.md). Primary sources marked
  `TODO(verify)` in the source register are fetched before their models are
  used.
- **3: CAMARA.** Models taken from pinned official OpenAPI specs, contract
  tests, a mock backend bound to the environment, an opt-in sandbox client.
- **4: MCP and agents.** An MCP server over the CAMARA ports, an LLM agent
  policy with guardrails, overhead and safety metrics (RQ3).
- **5: Campaigns and dashboard.** Experiment grids, statistics, ablations;
  a read-only Streamlit dashboard over the results.
- **6: Reproducibility.** An artifact bundle, an archived release, figures
  regenerated from configs.
