# FireNet AI V2 Architecture

Status: **accepted** (Phase 0 review). Implemented so far: the `core`
domain model (Phase 1B, [core_domain.md](core_domain.md)) and a minimal,
illustrative closed loop in `simulation`, `network`, `policies` and an
`experiments` demo (Phase 1C, [simulation_model.md](simulation_model.md)),
plus metrics, replication statistics and a reproducible experiment runner
(Phase 1D, [metrics.md](metrics.md),
[experiment_protocol.md](experiment_protocol.md)), and stochastic site
failure and repair drawn into per-replication exogenous realizations
(Phase 2B, [simulation_model.md](simulation_model.md) §9). `camara`, `mcp` and
`dashboard` are placeholders.

## Goals

1. **Reproducibility.** Every result can be regenerated from a config file,
   a seed and a git commit.
2. **Separation of concerns.** The simulation, the network under control,
   the decision policies, the external API adapters, the metrics and the UI
   evolve independently and are tested in isolation.
3. **Honest measurement.** KPIs are computed from simulated (later,
   measured) traces, never typed in as literals.
4. **Swappable policies.** Rule-based, optimisation, learning and LLM-agent
   policies share one interface, so they can be compared on identical
   scenarios.

## Layers

```mermaid
flowchart TD
    core[core<br/>types, units, config, RNG, trace schema]
    sim[simulation<br/>SimPy clock, scenarios, fire, mobility, traffic]
    net[network<br/>environment step, topology, QoS, edge, failures]
    pol[policies<br/>Policy protocol, baselines, RuleBasedV1]
    cam[camara<br/>ports, versioned models, mock backend]
    mcp[mcp<br/>MCP server exposing CAMARA tools]
    met[metrics<br/>KPI definitions, collectors, statistics]
    exp[experiments<br/>runner, CLI, manifests]
    dash[dashboard<br/>Streamlit, read-only]

    sim --> core
    net --> core
    net --> sim
    pol --> core
    cam --> core
    cam --> net
    mcp --> core
    mcp --> cam
    met --> core
    exp --> sim & net & pol & cam & mcp & met & core
    dash --> core
    dash --> met
```

An arrow means "may import". `tests/test_layering.py` enforces these rules
statically on every test run.

| Subpackage | Responsibility | May import | Planned phase |
|---|---|---|---|
| `core` | Ground-truth state, scenario, policy observation, actions, events, seeded RNG streams, JSON serialization contract | (nothing) | 1B (done) |
| `simulation` | Deterministic SimPy clock (1 ms integer ticks), exogenous site-status schedules, synthetic scenarios, stochastic site failure and repair, pre-generated per-replication exogenous realizations; later fire spread, backhaul, mobility, traffic | `core` | 1C (done: minimal), 2B (done: failures), 2C–2E |
| `network` | The system under control: analytic network model, observation model, action executor, trace payload contracts, `run_episode` | `core`, `simulation` | 1C (done: minimal), 2 |
| `policies` | NoOp, StaticPriority and RuleBasedV1 (exact V1 rules plus a partial V2 action mapping); later optimisation, RL and LLM agents. The `Policy` protocol itself lives in `core.policy`. | `core` | 1C (done), 4 |
| `camara` | CAMARA API ports, versioned request/response models, a mock backend bound to `network`, and later an opt-in HTTP client | `core`, `network` | 3 |
| `mcp` | MCP server exposing CAMARA ports as agent tools | `core`, `camara` | 4 |
| `metrics` | Metric registry (units, definitions), per-episode aggregation from ground-truth samples and traces, replication statistics (Student-t intervals, paired differences) | `core` | 1D (done) |
| `experiments` | The composition root: strict TOML config (versions 1 and 2), matched-replication runner sharing one exogenous realization per replication, snapshot-to-sample adapter, deterministic artifacts with version-aware manifest and verification, CLI; the Phase 1C demo | everything except `dashboard` | 1C (demo), 1D (done), 2B |
| `dashboard` | Streamlit UI that reads results and traces; contains no logic | `core`, `metrics` | 5 |

### Key design decisions

- **Policies see only `core` types.** A policy cannot reach into the
  simulator or call an API directly. It receives an `Observation` and
  returns `Action`s. This keeps comparisons fair and makes policies testable
  without a simulator.
- **Ground truth and observation are separate type hierarchies.**
  `core.state` (`NetworkState` and its parts) is read only by `simulation`
  and `network`; policies get `core.observation.Observation`, which cannot
  reach any ground-truth type or field. Tests enforce this (see
  [core_domain.md](core_domain.md#ground-truth-vs-observation-leakage-prevention)).
- **All randomness comes from named streams.** `core.rng.RandomStreams`
  derives one independent stream per consumer from a single root seed.
- **The policy contract lives in `core`.** `core.policy.Policy` (receives an
  `Observation`, returns actions) is shared by `network`, which calls
  policies, and `policies`, which implements them, without either importing
  the other.
- **Closed loop with equivalent inputs.** `network.run_episode` drives a
  pure model on a deterministic SimPy clock. Exogenous inputs and the
  observation-noise draw sequence do not depend on the policy (common random
  numbers), so baselines are compared on identical external conditions (see
  [simulation_model.md](simulation_model.md)).
- **Trace payloads are versioned separately.** Event payloads carry
  `payload_version` (`network.trace`) on top of the unchanged core envelope.
- **CAMARA is a port, not a dependency.** The research loop runs against a
  mock backend whose effects are applied to the simulated network. A real
  HTTP client is a separate, opt-in adapter that can never be required for
  tests.
- **MCP sits on top of the CAMARA ports.** An LLM agent goes through MCP to
  reach the same ports as any other policy, so overhead and safety can be
  measured against non-agent baselines.
- **Optional dependencies stay optional.** Importing `firenet` must not load
  Streamlit, pandas or SimPy (enforced by `tests/test_package_smoke.py`).
  Streamlit is an optional `dashboard` extra.
- **Metrics never see the network layer.** `metrics` imports only `core`.
  Its input contract is `metrics.StateSample` (a `NetworkState` plus its
  validity interval, utilizations and service classes). The `experiments`
  composition root adapts `network.NetworkSnapshot` into it, and policies
  never receive either.
- **Experiments write verifiable artifacts.** Each run writes seven
  byte-deterministic files plus a manifest with their hashes, format
  versions, seeds and provenance (git SHA and dirty state, Python and
  package versions, `uv.lock` hash). `verify` recomputes metrics and
  statistics by replaying the run and comparing all deterministic files
  ([experiment_protocol.md](experiment_protocol.md)).
- **CI** (`.github/workflows/ci.yml`) runs the same checks on Python 3.12
  with locked dependencies, read-only permissions and a per-package
  coverage gate.

See [ADR-0001](adr/0001-layered-architecture.md).

## Relationship to the V1 prototype

V1 (`app.py`) is a single-file Streamlit demo that combines UI, a scripted
scenario, four threshold rules and hardcoded KPIs. V2 reuses its ideas, not
its code:

| V1 element | V2 destination |
|---|---|
| Eight-step wildfire storyline (`app.py:133-206`) | A scenario definition in `simulation` |
| Threshold rules (`app.py:352-363`) | `policies.RuleBasedV1`, reproduced exactly and covered by a parity test, used as a **baseline** |
| `add_event` / `add_api` logs | `core.events.SimulationEvent` (versioned JSON trace records) |
| Dashboard layout and CSS | A starting point for `dashboard` |
| Hardcoded KPI values | **Not carried over.** Metrics are computed in `metrics` from simulation output ([metrics.md](metrics.md)). |
