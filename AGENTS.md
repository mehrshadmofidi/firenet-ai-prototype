# AGENTS.md: Shared rules for AI coding agents and contributors

These rules apply to every agent (Codex, Claude Code and others) and to
human contributors working in this repository. `CLAUDE.md` imports this
file, so this file is the single source of truth.

## Project

FireNet AI V2 is a research framework for emergency network management
that aims to be scientifically reproducible. V2 work happens on the
`research/v2` branch under `src/firenet/`. Start with `docs/README.md`,
then `docs/architecture.md` and `docs/roadmap.md`.

## 1. Preserve the V1 academic prototype

- The root `app.py`, `README.md` and `requirements.txt` by Mehrshad Mofidi
  must remain byte-identical to commit `edb1ca5`. Preserve the original
  `.gitignore` rules plus the approved Phase 1A additions.
  `tests/test_legacy_preservation.py` pins all four SHA-256 hashes.
- Changing one of these files needs explicit maintainer approval for that
  change, and the hash in the test is updated in the same reviewed change.
- Do not rewrite git history, and never alter author attribution.

## 2. Phase gates

- Work only inside the phase that has been approved (see
  `docs/roadmap.md`). Do not start the next phase or "get ahead" by
  implementing planned features.
- Do not commit, push, tag, open PRs or merge unless the maintainer asks
  for that action in the current task. Work is reviewed (for example by
  Codex) before every commit.
- Do not add a license, LICENSE file or license metadata until contributor
  ownership and permission are confirmed (a test enforces this).

## 3. Dependencies

- Python **3.12** only (`requires-python = ">=3.12,<3.13"`,
  `.python-version`).
- Dependencies are managed with **uv** in `pyproject.toml`. Do not use
  `pip install` and do not edit the V1 `requirements.txt`.
- **Do not install, sync, lock or upgrade dependencies without explicit
  confirmation** (`uv sync`, `uv add`, `uv lock`, `pip install` all count).
- SimPy is the approved simulation framework. Streamlit and pandas are only
  in the optional `dashboard` extra. Importing `firenet` must never load
  Streamlit, pandas or SimPy; import them lazily inside the modules that
  need them.
- Every new third-party dependency needs approval and a justification.

## 4. Architecture

- Respect the import rules in `docs/architecture.md`. They are enforced by
  `tests/test_layering.py`. In short:
  - `core` imports nothing else from `firenet`.
  - `policies` and `metrics` import only `core`.
  - `experiments` is the only composition root.
  - `dashboard` is read-only and contains no simulation or decision logic.
- Policies receive only `firenet.core.Observation`. Never pass ground truth
  (`NetworkState`, `EmergencyScenario` or their parts) to a policy, and never
  add a ground-truth field to an observation type
  (see `docs/core_domain.md`).
- Changing a layer dependency means updating `ALLOWED` in the test,
  `docs/architecture.md` and an ADR in `docs/adr/` together.
- Code under `camara` and `mcp` must never perform real network I/O during
  tests. Real endpoints are opt-in adapters behind configuration.

## 5. Scientific integrity

- **Never hardcode KPI values or results.** Every KPI is computed from
  simulation or measurement traces, with a written definition, unit and
  formula.
- Keep hypotheses and results apart. Only raise a claim's evidence level in
  `docs/research_questions.md` when the evidence listed for that level
  exists and is linked.
- Do not call a rule-based or scripted component "AI". Name the technique.
- All randomness flows from explicit seeds. Experiments must be
  reproducible from config, seed and git SHA.
- Do not invent citations, standards numbers, API fields or benchmark
  figures. Check them against primary sources, or mark them
  `TODO(verify)`.
- Simulation results describe the model, not real networks; say so in
  outputs and documents.

## 6. Code quality

- Use the `src/` layout and full type hints; `mypy --strict` must pass on
  `src/firenet`.
- Ruff settings live in `pyproject.toml`; line length is 100.
- Every behaviour change comes with tests. Tests must be deterministic and
  offline.
- Each subpackage `__init__.py` docstring keeps its `Layering rule:` and
  `Status:` lines up to date.
- Prefer small, reviewable changes. Report what changed, what was run and
  what was not run.

## 7. Commands

```bash
# Available now, with no third-party packages:
PYTHONPATH=src python3.12 -m unittest discover -s tests -t .

# After `uv sync` has been approved:
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

## 8. Privacy and safety

- Do not commit secrets, API keys, tokens, `.env` files or personal data.
- Keep environments, caches, build artifacts and local results ignored.
  Stage files explicitly and never use `git add -A` or `git add .`.
- FireNet is a research tool. Never present its output as operational
  emergency guidance.
