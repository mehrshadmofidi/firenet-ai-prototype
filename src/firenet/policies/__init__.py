"""Decision policies.

Planned contents: a ``Policy`` protocol, baselines (no-op, static
priority) and ``RuleBasedV1`` which reproduces the V1 prototype thresholds
exactly. Learning and LLM-agent policies come in later phases.

Layering rule: may import ``firenet.core`` only, so a policy sees only
observations and emits actions.
Status: placeholder, no implementation yet.
"""
