# ADR-0001: Layered package architecture with enforced import rules

- Status: Accepted (Phase 0 review, 2026-12-21)
- Phase: 1A

## Context

The V1 prototype keeps UI, scenario script, decision rules and KPI values
in one Streamlit file. It provides no separate headless experiment
runner or interchangeable policy interface. V2 must support controlled comparisons
between policies on identical simulated scenarios.

## Decision

- Use a `src/` layout with one package, `firenet`, made of nine
  subpackages: `core`, `simulation`, `network`, `policies`, `camara`,
  `mcp`, `metrics`, `experiments` and `dashboard`.
- The allowed imports between subpackages are fixed (see
  `docs/architecture.md`) and checked by a static AST test,
  `tests/test_layering.py`.
- Policies depend only on `core`.
- `experiments` is the only composition root.
- `dashboard` is read-only.
- Use SimPy as the initial discrete-event engine, confined to `simulation`
  (and `network` where needed).
- Use Python 3.12 and manage dependencies with uv. Streamlit and pandas are
  an optional `dashboard` extra.

## Consequences

- Each layer can be tested in isolation, and policies can be unit-tested
  without a simulator.
- Adding a dependency between layers means updating the `ALLOWED` table,
  this ADR or a new ADR, and the architecture document in the same reviewed
  change.
- Some boilerplate (types in `core`, adapters in `camara`) is accepted as
  the price of the separation.
- If SimPy proves too limited for radio-level fidelity, a later ADR may
  introduce co-simulation (for example ns-3) behind the `network` interface
  without affecting the policies.
