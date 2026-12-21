# Development Roadmap

Each phase ends with a review gate. Work on the next phase starts only after
explicit approval. Sub-phases after 1A are **proposals** and may be revised
at each gate.

| Phase | Name | Status |
|---|---|---|
| 0 | Repository audit and V2 proposal | Done, approved |
| 1A | Project foundation | Done (`04ed2e4`) |
| **1B** | **Core domain model** | **In review** |
| 1C | Minimal SimPy environment and baseline policies | Proposed |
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

## Phase 1B: Core domain model (this phase)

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
- [ ] Codex review, then commit.

**Deferred from the original 1B proposal:** loading config files
(YAML/TOML). YAML would need a new dependency, and the experiment config
schema belongs with the runner, so it moves to 1D. The current `core.fingerprint`
covers domain objects such as scenarios. Hashing a complete run config
requires the future config schema.

**Out of scope:** the simulation engine, observation models, action effects,
policies, KPIs, MCP, CAMARA, the dashboard, live integrations.

## Phase 1C: Minimal environment and baselines (proposed)
- A SimPy clock and a deliberately simple analytic network model (cells
  with capacity, traffic classes, queueing-based latency), documented with
  its assumptions.
- An observation model that turns `NetworkState` into `Observation`
  (delay, noise, missing values), with its own named RNG stream.
- Payload schemas per `EventKind`.
- The `Policy` protocol; `NoOp`, `StaticPriority` and `RuleBasedV1`.
- `RuleBasedV1` must reproduce the V1 thresholds (latency > 20 ms,
  congestion > 60 %, coverage < 70 %, civilians > 500) and the
  deduplicated API plan, proven by a parity test.
- **Acceptance:** the same seed gives an identical trace; actions change
  the network state through the model, never through literals.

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
