"""Metric definitions, per-episode aggregation and replication statistics.

- :mod:`~firenet.metrics.samples`: ground-truth samples with validity
  intervals (the input contract, built from core types only).
- :mod:`~firenet.metrics.definitions`: the metric registry (name, scope,
  unit, definition).
- :mod:`~firenet.metrics.episode`: per-episode metrics from samples and the
  event trace.
- :mod:`~firenet.metrics.statistics`: descriptive statistics and Student-t
  intervals over replications, including paired differences.

Every metric is computed from simulation traces, never from literals; the
formulas are in ``docs/metrics.md``. Metric values describe the simulation
model, not real networks.

Layering rule: may import ``firenet.core`` only.
Status: Phase 1D, metrics and statistics implemented; illustrative model inputs.
"""

from firenet.metrics.definitions import (
    ALL,
    METRICS,
    METRICS_VERSION,
    MetricDefinition,
    MetricValue,
    Scope,
)
from firenet.metrics.episode import (
    action_metrics,
    episode_metrics,
    jain_index,
    weighted_quantile,
)
from firenet.metrics.samples import (
    ServiceClass,
    StateSample,
    check_episode,
    to_ms,
    validity_ends,
)
from firenet.metrics.statistics import (
    Description,
    describe,
    paired_differences,
    student_t_cdf,
    student_t_quantile,
)

__all__ = [
    "ALL",
    "METRICS",
    "METRICS_VERSION",
    "Description",
    "MetricDefinition",
    "MetricValue",
    "Scope",
    "ServiceClass",
    "StateSample",
    "action_metrics",
    "check_episode",
    "describe",
    "episode_metrics",
    "jain_index",
    "paired_differences",
    "student_t_cdf",
    "student_t_quantile",
    "to_ms",
    "validity_ends",
    "weighted_quantile",
]
