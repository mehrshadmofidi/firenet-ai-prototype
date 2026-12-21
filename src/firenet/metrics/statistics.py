"""Descriptive statistics and Student-t confidence intervals over replications.

The unit of analysis is the **replication** (one episode per policy and
replication seed). Epochs and flows inside an episode are correlated and
are never treated as independent observations: each episode is first
reduced to one value per metric (``firenet.metrics.episode``), and only
those per-replication values enter these functions.

Interval for a mean (and, applied to paired differences, for a mean
difference):

    mean +/- t_{(1+c)/2, n-1} * s / sqrt(n)

with ``s`` the sample standard deviation (divisor ``n - 1``). Assumptions:
the ``n`` values are independent and identically distributed (replication
seeds are derived independently from the root seed) and their mean is
approximately normal. For small ``n`` the interval relies on the values
themselves being roughly normal; this is not checked. Fewer than two
defined values give no interval. No p-values or significance decisions
are produced.

The Student-t quantile is computed with the standard library only, by
bisection on the t CDF expressed through the regularized incomplete beta
function (continued-fraction evaluation, as in Press et al., *Numerical
Recipes*, section 6.4; TODO(verify) the edition and section before citing).
"""

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Final

from firenet.core import ValidationError
from firenet.core._checks import check_int, check_real  # internal helper shared within firenet

STATISTICS_METHOD: Final = "student-t interval over per-replication values"
NO_VALUES: Final = "no defined replication values"
ONE_VALUE: Final = "fewer than 2 defined replication values: no dispersion or interval"
ZERO_VARIANCE: Final = (
    "zero sample variance: the interval is degenerate (the model output did not vary "
    "across replications)"
)

_CF_MAX_ITERATIONS: Final = 500
_CF_EPSILON: Final = 1e-15
_TINY: Final = 1e-300


def _beta_continued_fraction(a: float, b: float, x: float) -> float:
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) >= _TINY else _TINY)
    h = d
    for m in range(1, _CF_MAX_ITERATIONS + 1):
        m2 = 2 * m
        for numerator in (
            m * (b - m) * x / ((qam + m2) * (a + m2)),
            -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2)),
        ):
            d = 1.0 + numerator * d
            d = 1.0 / (d if abs(d) >= _TINY else _TINY)
            c = 1.0 + numerator / c
            c = c if abs(c) >= _TINY else _TINY
            delta = d * c
            h *= delta
        if abs(delta - 1.0) < _CF_EPSILON:
            return h
    raise ArithmeticError("incomplete beta: continued fraction did not converge")


def regularized_incomplete_beta(a: float, b: float, x: float) -> float:
    """``I_x(a, b)`` for ``a, b > 0`` and ``0 <= x <= 1``."""
    check_real("incomplete_beta", "a", a, minimum=0.0, exclusive_minimum=True)
    check_real("incomplete_beta", "b", b, minimum=0.0, exclusive_minimum=True)
    check_real("incomplete_beta", "x", x, minimum=0.0, maximum=1.0)
    if x in (0.0, 1.0):
        return x
    log_front = (
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    )
    front = math.exp(log_front)
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _beta_continued_fraction(a, b, x) / a
    return 1.0 - front * _beta_continued_fraction(b, a, 1.0 - x) / b


def student_t_cdf(t: float, df: int) -> float:
    check_real("student_t_cdf", "t", t)
    check_int("student_t_cdf", "df", df, minimum=1)
    tail = 0.5 * regularized_incomplete_beta(df / 2.0, 0.5, df / (df + t * t))
    return 1.0 - tail if t >= 0 else tail


def student_t_quantile(p: float, df: int) -> float:
    """Quantile of Student's t with ``df`` degrees of freedom, for ``0.5 <= p < 1``."""
    check_real("student_t_quantile", "p", p, minimum=0.5, maximum=1.0)
    check_int("student_t_quantile", "df", df, minimum=1)
    if p >= 1.0:
        raise ValidationError("student_t_quantile: p must be < 1")
    if p == 0.5:
        return 0.0
    return _critical(2 * p - 1, df)


@lru_cache(maxsize=256)
def _critical(confidence: float, df: int) -> float:
    # Avoid losing the upper tail when (1 + confidence) / 2 rounds to 1.
    def below(t: float) -> bool:
        if confidence < 0.5:
            return regularized_incomplete_beta(0.5, df / 2, t * t / (df + t * t)) < confidence
        return regularized_incomplete_beta(df / 2, 0.5, df / (df + t * t)) > 1 - confidence

    low, high = 0.0, min(1.0, 2 * confidence)
    while below(high):
        low, high = high, high * 2.0
    for _ in range(200):
        middle = (low + high) / 2.0
        if middle in (low, high):
            break
        if below(middle):
            low = middle
        else:
            high = middle
    return high


@dataclass(frozen=True, slots=True)
class Description:
    """Summary of per-replication values of one metric (``None`` values are missing)."""

    n_total: int
    n: int
    n_missing: int
    mean: float | None
    sd: float | None
    sem: float | None
    ci_low: float | None
    ci_high: float | None
    minimum: float | None
    maximum: float | None
    confidence_level: float
    note: str | None


def describe(values: Sequence[float | int | None], confidence_level: float) -> Description:
    """Mean, sample sd, standard error and a two-sided Student-t interval.

    Missing values are excluded and counted in ``n_missing``; they are never
    treated as zero.
    """
    check_real(
        "describe",
        "confidence_level",
        confidence_level,
        minimum=0.0,
        maximum=1.0,
        exclusive_minimum=True,
    )
    if confidence_level >= 1.0:
        raise ValidationError("describe: confidence_level must be < 1")
    defined = []
    for value in values:
        if value is not None:
            check_real("describe", "value", value)
            defined.append(float(value))
    n = len(defined)
    base = {"n_total": len(values), "n": n, "n_missing": len(values) - n}
    if n == 0:
        return Description(
            **base,
            mean=None,
            sd=None,
            sem=None,
            ci_low=None,
            ci_high=None,
            minimum=None,
            maximum=None,
            confidence_level=confidence_level,
            note=NO_VALUES,
        )
    # Identical values give exactly that mean and zero variance; fsum(n * v) / n
    # can round to a neighbouring float and fake a tiny spread.
    mean = statistics.mean(defined)
    if n == 1:
        return Description(
            **base,
            mean=mean,
            sd=None,
            sem=None,
            ci_low=None,
            ci_high=None,
            minimum=defined[0],
            maximum=defined[0],
            confidence_level=confidence_level,
            note=ONE_VALUE,
        )
    sd = statistics.stdev(defined)
    sem = sd / math.sqrt(n)
    half_width = _critical(confidence_level, n - 1) * sem
    return Description(
        **base,
        mean=mean,
        sd=sd,
        sem=sem,
        ci_low=mean - half_width,
        ci_high=mean + half_width,
        minimum=min(defined),
        maximum=max(defined),
        confidence_level=confidence_level,
        note=ZERO_VARIANCE if sd == 0 else None,
    )


def paired_differences(
    treatment: Sequence[float | int | None], reference: Sequence[float | int | None]
) -> list[float | None]:
    """``treatment[r] - reference[r]`` per matched replication; ``None`` if either is missing.

    Both sequences must be indexed by the same replications (same seeds,
    hence common random numbers).
    """
    if len(treatment) != len(reference):
        raise ValidationError("paired_differences: sequences must have equal length")
    for group in (treatment, reference):
        for value in group:
            if value is not None:
                check_real("paired_differences", "value", value)
    return [
        None if a is None or b is None else float(a) - float(b)
        for a, b in zip(treatment, reference, strict=True)
    ]
