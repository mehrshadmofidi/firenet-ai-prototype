# FireNet AI V2 Architecture

Status: **accepted** (Phase 0 review). The `core` domain model is
implemented (Phase 1B, see [core_domain.md](core_domain.md)); the other
subpackages are still placeholders.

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
| `simulation` | Discrete-event clock (SimPy), scenario definitions, fire spread, mobility, traffic demand | `core` | 1C / 2 |
| `network` | The system under control: `step(action) -> observation`, topology, capacity, QoS, edge sites, failure injection | `core`, `simulation` | 1C / 2 |
| `policies` | `Policy` protocol; no-op, static-priority and `RuleBasedV1` baselines; later optimisation, RL and LLM agents | `core` | 1C, 4 |
| `camara` | CAMARA API ports, versioned request/response models, a mock backend bound to `network`, and later an opt-in HTTP client | `core`, `network` | 3 |
| `mcp` | MCP server exposing CAMARA ports as agent tools | `core`, `camara` | 4 |
| `metrics` | KPI definitions with units and formulas, trace collectors, statistics (confidence intervals) | `core` | 1D |
| `experiments` | The composition root: config-driven runner, CLI, run manifests | everything except `dashboard` | 1D |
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
- **Experiments write manifests.** Each run records the git SHA, config
  hash, seed(s) and package versions next to its outputs (Phase 1D).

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
| Hardcoded KPI values | **Not carried over.** KPIs are computed in `metrics`. |
