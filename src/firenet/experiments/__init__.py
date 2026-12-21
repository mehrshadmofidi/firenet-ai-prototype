"""Experiment orchestration.

Planned contents: a config-driven runner and CLI that write results plus a
manifest (git SHA, config hash, seed, package versions) for each run.

Layering rule: the composition root, so it may import any ``firenet``
subpackage except ``firenet.dashboard``.
Status: placeholder, no implementation yet.
"""
