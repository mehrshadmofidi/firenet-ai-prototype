"""Experiment orchestration: the composition root.

- :mod:`~firenet.experiments.config`: strict TOML configuration
  (``config_version = 1 or 2``) and the normalized config hash.
- :mod:`~firenet.experiments.runner`: matched replications of every
  configured policy, and the adapter from network snapshots to metric
  samples.
- :mod:`~firenet.experiments.artifacts`: deterministic artifacts, safe
  writing and integrity verification.
- :mod:`~firenet.experiments.provenance`: interpreter, package and git
  metadata for the manifest.
- ``python -m firenet.experiments run|verify``: the command-line interface.
- :mod:`~firenet.experiments.demo`: the Phase 1C illustrative demo.

Every scenario and parameter is illustrative and uncalibrated; outputs
describe the model, not real networks. See ``docs/experiment_protocol.md``.

Layering rule: the composition root, so it may import any ``firenet``
subpackage except ``firenet.dashboard``.
Status: Phase 2B, matched exogenous realizations, artifacts and verification.
"""
