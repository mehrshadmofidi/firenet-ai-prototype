# Development Roadmap

Each phase ends with a review gate. Work on the next phase starts only after
explicit approval. Sub-phases after 1A are **proposals** and may be revised
at each gate.

| Phase | Name | Status |
|---|---|---|
| 0 | Repository audit and V2 proposal | Done, approved |
| **1A** | **Project foundation** | **In review** |
| 1B | Core domain model | Proposed |
| 1C | Minimal SimPy environment and baseline policies | Proposed |
| 1D | Metrics, experiment runner, CI | Proposed |
| 2 | Simulation fidelity | Planned |
| 3 | CAMARA adapters | Planned |
| 4 | MCP server and agent policies | Planned |
| 5 | Experiment campaigns and V2 dashboard | Planned |
| 6 | Reproducibility package and publication | Planned |

## Phase 1A: Project foundation (this phase)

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
- [ ] Codex review, then commit.

**Out of scope:** the simulation engine, MCP, CAMARA adapters, learning
algorithms, the dashboard, pushing, a license.

## Phase 1B: Core domain model (proposed)
- Typed, immutable `State`, `Observation` and `Action` (frozen
  dataclasses), with explicit units.
- Config schema and loader (YAML or TOML) with validation and a stable
  config hash.
- Seeded, named RNG streams derived from one root seed.
- Trace event schema (JSON Lines), versioned.
- **Acceptance:** `mypy --strict` passes on `core`, ≥ 90 % coverage, and
  round-trip tests for config and trace.

## Phase 1C: Minimal environment and baselines (proposed)
- A SimPy clock and a deliberately simple analytic network model (cells
  with capacity, traffic classes, queueing-based latency), documented with
  its assumptions.
- The `Policy` protocol; `NoOp`, `StaticPriority` and `RuleBasedV1`.
- `RuleBasedV1` must reproduce the V1 thresholds (latency > 20 ms,
  congestion > 60 %, coverage < 70 %, civilians > 500) and the
  deduplicated API plan, proven by a parity test.
- **Acceptance:** the same seed gives an identical trace; actions change
  the network state through the model, never through literals.

## Phase 1D: Metrics, runner, CI (proposed)
- KPI definitions (`docs/metrics.md`) with units and formulas, computed
  from traces.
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
