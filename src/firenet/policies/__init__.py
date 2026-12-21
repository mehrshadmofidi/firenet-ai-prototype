"""Decision policies.

Every policy implements :class:`firenet.core.Policy`: it receives only an
:class:`~firenet.core.Observation` and returns network actions.

- :class:`NoOpPolicy`: never acts.
- :class:`StaticPriorityPolicy`: a fixed traffic-class -> priority mapping.
- :class:`RuleBasedV1Policy`: the V1 prototype's threshold rules
  (:mod:`~firenet.policies.legacy_v1`, exact) with a documented, partial
  mapping to V2 actions (:mod:`~firenet.policies.rule_based_v1`).

Learning and LLM-agent policies come in later phases.

Layering rule: may import ``firenet.core`` only, so a policy sees only
observations and emits actions.
Status: Phase 1C, baseline policies implemented.
"""

from firenet.policies.baselines import NoOpPolicy, StaticPriorityPolicy
from firenet.policies.legacy_v1 import (
    V1_RULES,
    LegacyApi,
    LegacyCondition,
    LegacyIntentPlan,
    LegacyV1Inputs,
    evaluate_legacy_v1,
    legacy_v1_api_plan,
)
from firenet.policies.rule_based_v1 import (
    LEGACY_INTENT_SUPPORT,
    UNSUPPORTED_V1_OUTCOMES,
    IntentSupport,
    RuleBasedV1Config,
    RuleBasedV1Policy,
    actions_for_plan,
    legacy_inputs_from_observation,
)

__all__ = [
    "LEGACY_INTENT_SUPPORT",
    "UNSUPPORTED_V1_OUTCOMES",
    "V1_RULES",
    "IntentSupport",
    "LegacyApi",
    "LegacyCondition",
    "LegacyIntentPlan",
    "LegacyV1Inputs",
    "NoOpPolicy",
    "RuleBasedV1Config",
    "RuleBasedV1Policy",
    "StaticPriorityPolicy",
    "actions_for_plan",
    "evaluate_legacy_v1",
    "legacy_inputs_from_observation",
    "legacy_v1_api_plan",
]
