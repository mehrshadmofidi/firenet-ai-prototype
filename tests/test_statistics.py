"""Replication statistics: t quantiles, descriptive summaries and paired differences."""

import math
import random
import statistics
import unittest

from firenet.core import ValidationError
from firenet.metrics import describe, paired_differences, student_t_cdf, student_t_quantile
from firenet.metrics.statistics import (
    NO_VALUES,
    ONE_VALUE,
    ZERO_VARIANCE,
    regularized_incomplete_beta,
)


class TQuantileTest(unittest.TestCase):
    def test_closed_forms(self) -> None:
        for p in (0.6, 0.9, 0.95, 0.975, 0.995):
            with self.subTest(p=p):
                # df = 1 is the Cauchy distribution: t = tan(pi (p - 1/2)).
                self.assertAlmostEqual(
                    student_t_quantile(p, 1), math.tan(math.pi * (p - 0.5)), delta=1e-9
                )
                # df = 2: F(t) = 1/2 + t / (2 sqrt(2 + t^2)),
                # so t = a sqrt(2 / (1 - a^2)) with a = 2p - 1.
                a = 2 * p - 1
                self.assertAlmostEqual(
                    student_t_quantile(p, 2), a * math.sqrt(2 / (1 - a * a)), delta=1e-9
                )

    def test_normal_limit_and_reference_values(self) -> None:
        z = statistics.NormalDist().inv_cdf(0.975)
        self.assertAlmostEqual(student_t_quantile(0.975, 10**7), z, delta=1e-5)
        # Standard two-sided 95 % critical values (rounded to 3 decimals in tables).
        for df, expected in ((3, 3.182), (10, 2.228), (29, 2.045)):
            self.assertAlmostEqual(student_t_quantile(0.975, df), expected, places=3)

    def test_cdf_properties(self) -> None:
        for df in (1, 2, 5, 30):
            self.assertEqual(student_t_cdf(0.0, df), 0.5)
            for t in (0.3, 1.7, 9.0):
                self.assertAlmostEqual(student_t_cdf(t, df) + student_t_cdf(-t, df), 1.0, places=12)
            q = student_t_quantile(0.9, df)
            self.assertAlmostEqual(student_t_cdf(q, df), 0.9, places=12)
        self.assertEqual(student_t_quantile(0.5, 4), 0.0)

    def test_incomplete_beta_identities(self) -> None:
        for x in (0.0, 0.1, 0.5, 0.93, 1.0):
            self.assertAlmostEqual(regularized_incomplete_beta(1.0, 1.0, x), x, places=12)
            self.assertAlmostEqual(regularized_incomplete_beta(3.0, 1.0, x), x**3, places=12)
            self.assertAlmostEqual(
                regularized_incomplete_beta(1.0, 2.5, x), 1 - (1 - x) ** 2.5, places=12
            )

    def test_input_validation(self) -> None:
        for p, df in ((0.4, 3), (1.0, 3), (0.9, 0), (math.nan, 3)):
            with self.subTest(p=p, df=df), self.assertRaises(ValidationError):
                student_t_quantile(p, df)


class DescribeTest(unittest.TestCase):
    def test_hand_example(self) -> None:
        """Values 1, 2, 3, 4: mean 2.5, s = sqrt(5/3), sem = s / 2.

        Interval: mean +/- t(0.975, 3) * sem.
        """
        d = describe([1, 2, 3, 4], 0.95)
        self.assertEqual((d.n_total, d.n, d.n_missing), (4, 4, 0))
        self.assertEqual(d.mean, 2.5)
        self.assertAlmostEqual(d.sd or 0.0, math.sqrt(5 / 3))
        self.assertAlmostEqual(d.sem or 0.0, math.sqrt(5 / 3) / 2)
        half = student_t_quantile(0.975, 3) * math.sqrt(5 / 3) / 2
        self.assertAlmostEqual(d.ci_low or 0.0, 2.5 - half)
        self.assertAlmostEqual(d.ci_high or 0.0, 2.5 + half)
        self.assertEqual((d.minimum, d.maximum, d.note), (1.0, 4.0, None))
        self.assertEqual(d.sd, statistics.stdev([1, 2, 3, 4]))

    def test_missing_values_are_excluded_not_zero(self) -> None:
        d = describe([None, 2.0, None, 4.0], 0.9)
        self.assertEqual((d.n_total, d.n, d.n_missing, d.mean), (4, 2, 2, 3.0))

    def test_insufficient_and_degenerate_samples(self) -> None:
        empty = describe([None, None], 0.95)
        self.assertEqual(
            (empty.n, empty.mean, empty.ci_low, empty.note), (0, None, None, NO_VALUES)
        )
        one = describe([7.0], 0.95)
        self.assertEqual((one.mean, one.sd, one.ci_high, one.note), (7.0, None, None, ONE_VALUE))
        flat = describe([3.0, 3.0, 3.0], 0.95)
        self.assertEqual(
            (flat.sd, flat.ci_low, flat.ci_high, flat.note), (0.0, 3.0, 3.0, ZERO_VARIANCE)
        )
        # Rounding must not invent spread: math.fsum([0.4] * 3) / 3 != 0.4 in floating point.
        repeated = describe([0.4, 0.4, 0.4], 0.95)
        self.assertEqual((repeated.mean, repeated.sd, repeated.note), (0.4, 0.0, ZERO_VARIANCE))

    def test_validation(self) -> None:
        for level in (0.0, 1.0, 1.5):
            with self.assertRaises(ValidationError):
                describe([1.0, 2.0], level)
        with self.assertRaises(ValidationError):
            describe([1.0, math.inf], 0.95)

    def test_coverage_is_roughly_nominal_on_normal_data(self) -> None:
        """Sanity check of the method: ~95 % of intervals cover the true mean (n = 5)."""
        rng = random.Random(1234)
        trials = 4_000
        covered = 0
        for _ in range(trials):
            d = describe([rng.gauss(10.0, 2.0) for _ in range(5)], 0.95)
            covered += (d.ci_low or 0.0) <= 10.0 <= (d.ci_high or 0.0)
        self.assertGreater(covered / trials, 0.935)
        self.assertLess(covered / trials, 0.965)


class PairedTest(unittest.TestCase):
    def test_paired_differences(self) -> None:
        self.assertEqual(paired_differences([3, None, 5.5], [1, 2, None]), [2.0, None, None])
        with self.assertRaises(ValidationError):
            paired_differences([1.0], [])

    def test_pairing_removes_shared_variation(self) -> None:
        """Common random numbers: a shared replication effect cancels in the differences."""
        shared = [10.0, 30.0, 20.0, 50.0]
        reference = shared
        treatment = [v + 1.0 for v in shared]
        d = describe(paired_differences(treatment, reference), 0.95)
        self.assertEqual((d.mean, d.sd), (1.0, 0.0))
        unpaired_sd = describe(treatment, 0.95).sd or 0.0
        self.assertGreater(unpaired_sd, 10.0)


if __name__ == "__main__":
    unittest.main()
