# Development Roadmap

Each phase ends with a review gate. Work on the next phase starts only after
explicit approval. Sub-phases after 1A are **proposals** and may be revised
at each gate.

| Phase | Name | Status |
|---|---|---|
| 0 | Repository audit and V2 proposal | Done, approved |
| 1A | Project foundation | Done (`04ed2e4`) |
| 1B | Core domain model | Done (`8e00e08`) |
| **1C** | **Minimal SimPy environment and baseline policies** | **In review** |
| 1D | Metrics, experiment runner, CI | Proposed |
| 2 | Simulation fidelity | Planned |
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

## Phase 1C: Minimal environment and baselines (this phase)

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
- [ ] Codex review, then commit.

**Proposed for later (needs approval; would bump core `SCHEMA_VERSION`):**
`EventKind.ACTION_EXPIRED`, `EventKind.STATE_SAMPLED` (or a ground-truth
trace file), and an observable coverage-quality field.

**Out of scope:** the 1D experiment runner, formal KPIs, replications and
statistics, CAMARA, MCP, learning, the dashboard, calibration.

## Phase 1D: Metrics, runner, CI (proposed)
- KPI definitions (`docs/metrics.md`) with units and formulas, computed
  from traces.
- Experiment config schema and loader (deferred from 1B), hashed with
  `core.fingerprint`.
- `python -m firenet.experiments run <config> --seed N` writes
  `metrics.csv`, `trace.jsonl` and `manifest.json` (git SHA, config hash,
  seed, versions).
- Replication support and confidence intervals.
- GitHub Actions: lint, type check, tests on Python 3.12.
- **Acceptance:** byte-identical outputs for the same seed; ≥ 85 %
  coverage on `core`, `network`, `policies` and `metrics`.

## Later phases (summary)
- **2: Simulation fidelity.** Fire spread, mobility, site and backhaul
  failures, demand surges; calibrated against the literature; a decision on
  ns-3 co-simulation (new ADR).
- **3: CAMARA.** Models taken from pinned official OpenAPI specs, contract
  tests, a mock backend bound to the environment, an opt-in sandbox client.
- **4: MCP and agents.** An MCP server over the CAMARA ports, an LLM agent
  policy with guardrails, overhead and safety metrics (RQ3).
- **5: Campaigns and dashboard.** Experiment grids, statistics, ablations;
  a read-only Streamlit dashboard over the results.
- **6: Reproducibility.** An artifact bundle, an archived release, figures
  regenerated from configs.
