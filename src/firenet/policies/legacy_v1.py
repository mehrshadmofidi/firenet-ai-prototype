"""Exact V1 threshold-to-API-plan logic, as a pure compatibility layer.

Source: the "AI Decision Engine" page of the V1 prototype, ``app.py``
lines 349-365 at commit ``edb1ca5`` (preserved byte-for-byte). V1 checks four
independent thresholds, in this order, and lists CAMARA API *names*:

==================  ========  ==============================================
input               rule      V1 API plan entries
==================  ========  ==============================================
latency (ms)        > 20      Quality on Demand
congestion (%)      > 60      Connectivity Insights
coverage (%)        < 70      Device Location, Edge Site Selection
civilians           > 500     Device Location
==================  ========  ==============================================

Duplicates are then removed, keeping first occurrences
(``list(dict.fromkeys(...))``).

The output is a **legacy intent plan**: API names, not executable actions.
Turning it into V2 network actions, with its gaps, is the job of
:mod:`firenet.policies.rule_based_v1`. Parity with the original source is
tested by executing the V1 code itself (``tests/test_legacy_v1_parity.py``).
"""

import math
import operator
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final


class LegacyApi(StrEnum):
    """API names exactly as V1 spells them."""

    QUALITY_ON_DEMAND = "Quality on Demand"
    CONNECTIVITY_INSIGHTS = "Connectivity Insights"
    DEVICE_LOCATION = "Device Location"
    EDGE_SITE_SELECTION = "Edge Site Selection"


class LegacyCondition(StrEnum):
    HIGH_LATENCY = "latency_ms > 20"
    CONGESTION = "congestion_percent > 60"
    WEAK_COVERAGE = "coverage_percent < 70"
    CIVILIANS_AT_RISK = "civilians > 500"


@dataclass(frozen=True, slots=True)
class _Rule:
    condition: LegacyCondition
    field: str
    compare: Callable[[float, float], bool]
    threshold: int
    apis: tuple[LegacyApi, ...]


# Order and thresholds copied from app.py:352-363 (edb1ca5).
V1_RULES: Final = (
    _Rule(
        LegacyCondition.HIGH_LATENCY, "latency_ms", operator.gt, 20, (LegacyApi.QUALITY_ON_DEMAND,)
    ),
    _Rule(
        LegacyCondition.CONGESTION,
        "congestion_percent",
        operator.gt,
        60,
        (LegacyApi.CONNECTIVITY_INSIGHTS,),
    ),
    _Rule(
        LegacyCondition.WEAK_COVERAGE,
        "coverage_percent",
        operator.lt,
        70,
        (LegacyApi.DEVICE_LOCATION, LegacyApi.EDGE_SITE_SELECTION),
    ),
    _Rule(
        LegacyCondition.CIVILIANS_AT_RISK,
        "civilians",
        operator.gt,
        500,
        (LegacyApi.DEVICE_LOCATION,),
    ),
)


@dataclass(frozen=True, slots=True, kw_only=True)
class LegacyV1Inputs:
    """The four V1 slider quantities. ``None`` means "not observable"."""

    latency_ms: float | None
    congestion_percent: float | None
    coverage_percent: float | None
    civilians: float | None

    def __post_init__(self) -> None:
        for rule in V1_RULES:
            value = getattr(self, rule.field)
            if value is None:
                continue
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError(f"LegacyV1Inputs.{rule.field}: expected a finite number")


@dataclass(frozen=True, slots=True)
class LegacyIntentPlan:
    """V1 API names plus which conditions fired and which could not be evaluated."""

    apis: tuple[LegacyApi, ...]
    triggered: tuple[LegacyCondition, ...]
    unevaluated: tuple[LegacyCondition, ...]

    @property
    def complete(self) -> bool:
        """True when every V1 condition could be evaluated (full V1 parity)."""
        return not self.unevaluated


def evaluate_legacy_v1(inputs: LegacyV1Inputs) -> LegacyIntentPlan:
    """Apply the V1 rules, skipping conditions whose input is ``None``.

    With all inputs present this equals V1 exactly. With some missing, the
    plan covers only the evaluable conditions and lists the rest in
    ``unevaluated``; a skipped condition is never treated as true or false.
    """
    apis: list[LegacyApi] = []
    triggered: list[LegacyCondition] = []
    unevaluated: list[LegacyCondition] = []
    for rule in V1_RULES:
        value = getattr(inputs, rule.field)
        if value is None:
            unevaluated.append(rule.condition)
        elif rule.compare(value, rule.threshold):
            triggered.append(rule.condition)
            apis.extend(rule.apis)
    return LegacyIntentPlan(
        apis=tuple(dict.fromkeys(apis)),
        triggered=tuple(triggered),
        unevaluated=tuple(unevaluated),
    )


def legacy_v1_api_plan(
    latency_ms: float, congestion_percent: float, coverage_percent: float, civilians: float
) -> list[str]:
    """V1's ``api_plan`` for fully specified inputs, as V1's list of strings."""
    plan = evaluate_legacy_v1(
        LegacyV1Inputs(
            latency_ms=latency_ms,
            congestion_percent=congestion_percent,
            coverage_percent=coverage_percent,
            civilians=civilians,
        )
    )
    return [str(api) for api in plan.apis]
