# FireNet AI V2: Research Framework

At session start, read [AGENTS.md](../AGENTS.md), the [roadmap](roadmap.md)
and the [phase handoff](phase_handoff.md) for the current review and approval status.

FireNet AI V2 is a research framework for emergency network management that
aims to be scientifically reproducible. It is being built on the
`research/v2` branch, alongside the original V1 academic prototype.

> **Status: Phase 2B (stochastic exogenous realizations, site failure and
> repair), approved.** The typed core model, an illustrative analytic
> network model and three baseline policies run headless on a deterministic
> SimPy clock. A config-driven runner writes reproducible, verifiable
> artifacts, formally defined metrics and replication statistics, and can
> draw illustrative site failures and repairs once per replication, shared
> by every policy. Parameters and scenarios are **synthetic and
> illustrative, not calibrated**, and the only experiment configurations
> are smoke tests. There is no CAMARA adapter, MCP server or dashboard, and the
> repository reports **no research results**.

## V1 prototype (preserved)

The original Streamlit prototype by Mehrshad Mofidi (`app.py`, the root
`README.md` and `requirements.txt`) remains byte-identical to `edb1ca5`.
The root `.gitignore` retains its V1 rules and adds approved exclusions
for local environments, caches, builds and experiment outputs.
`tests/test_legacy_preservation.py` checks all four files.

## Documents

| Document | Contents |
|---|---|
| [architecture.md](architecture.md) | The layered V2 architecture and its dependency rules |
| [metrics.md](metrics.md) | Phase 1D metric definitions, weighting, missing values and replication statistics |
| [experiment_protocol.md](experiment_protocol.md) | Config schema, CLI, artifacts, determinism guarantee and verification |
| [simulation_model.md](simulation_model.md) | Model formulas and assumptions (Phase 1C), observation model, executor, trace payloads, V1 mapping, stochastic failure and repair (Phase 2B, §9) |
| [phase2a_design.md](phase2a_design.md) | Approved Phase 2A design: fidelity models, schema impact, staged SimPy and 5G-LENA plan, Phases 2B to 2E |
| [literature/source_register.md](literature/source_register.md) | Sources by verification status, kept apart from illustrative assumptions |
| [core_domain.md](core_domain.md) | The core domain model: units, invariants, leakage rules, RNG and serialization contract |
| [research_questions.md](research_questions.md) | Research questions and hypotheses, with their validation status |
| [limitations.md](limitations.md) | Known limitations of V1 and of the current V2 state |
| [roadmap.md](roadmap.md) | Development phases and acceptance criteria |
| [adr/](adr/) | Architecture decision records |

## Development

After approval, use the locked Python 3.12 environment.

```bash
uv sync --locked
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src/firenet

# A small illustrative smoke experiment, then integrity verification:
uv run python -m firenet.experiments run configs/synthetic_wildfire_smoke.toml --seed 0
uv run python -m firenet.experiments verify results/synthetic-wildfire-smoke/seed-0
```

The optional `dashboard` extra is unnecessary for Phase 1A.

The tests also run without any third-party packages:

```bash
PYTHONPATH=src python3.12 -m unittest discover -s tests -t .
```

## License

No license has been chosen yet, deliberately: contributor ownership and
permission must be confirmed first. Until a license is added, the default is
all rights reserved.
