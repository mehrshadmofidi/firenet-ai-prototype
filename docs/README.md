# FireNet AI V2: Research Framework

FireNet AI V2 is a research framework for emergency network management that
aims to be scientifically reproducible. It is being built on the
`research/v2` branch, alongside the original V1 academic prototype.

> **Status: Phase 1B (core domain model), in review.** The package
> structure, tooling, documentation and the typed core domain model
> (`firenet.core`) exist. There is **no simulation engine, network model,
> policy, CAMARA adapter, MCP server or dashboard yet**, and the repository
> therefore reports **no research results**.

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
