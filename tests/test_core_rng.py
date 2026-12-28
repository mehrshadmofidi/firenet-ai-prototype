"""Reproducible seed derivation and named random streams."""

import hashlib
import unittest

from firenet.core import MAX_SEED, RandomStreams, ValidationError, derive_seed

# Known answers pin the derivation. If one changes, every recorded run
# becomes irreproducible: treat a failure here as a breaking change.
KNOWN_SEEDS = {
    (0, "traffic"): 6147824790818250181,
    (42, "traffic"): 11723433505394355538,
    (42, "mobility"): 8764422857290926578,
}
KNOWN_FIRST_DRAWS = (0.4273616539129311, 0.7164440880864327)  # RandomStreams(42), "traffic"


def draws(streams: RandomStreams, name: str, count: int = 5) -> list[float]:
    generator = streams.stream(name)
    return [generator.random() for _ in range(count)]


class DeriveSeedTest(unittest.TestCase):
    def test_known_answers(self) -> None:
        for (root, name), expected in KNOWN_SEEDS.items():
            with self.subTest(root=root, name=name):
                self.assertEqual(derive_seed(root, name), expected)

    def test_matches_documented_construction(self) -> None:
        material = b"firenet-rng-v1\x0042\x00traffic"
        expected = int.from_bytes(hashlib.sha256(material).digest()[:8], "big")
        self.assertEqual(derive_seed(42, "traffic"), expected)

    def test_seed_boundaries(self) -> None:
        derive_seed(0, "a")
        derive_seed(MAX_SEED, "a")
        for bad in (-1, MAX_SEED + 1, True, 1.0, "1"):
            with self.subTest(seed=bad), self.assertRaises(ValidationError):
                derive_seed(bad, "a")  # type: ignore[arg-type]

    def test_rejects_empty_name(self) -> None:
        with self.assertRaises(ValidationError):
            derive_seed(1, "")


class RandomStreamsTest(unittest.TestCase):
    def test_known_first_draws(self) -> None:
        self.assertEqual(tuple(draws(RandomStreams(42), "traffic", 2)), KNOWN_FIRST_DRAWS)

    def test_same_seed_same_sequence(self) -> None:
        self.assertEqual(RandomStreams(7).root_seed, 7)
        self.assertEqual(draws(RandomStreams(7), "x"), draws(RandomStreams(7), "x"))

    def test_different_seeds_or_names_differ(self) -> None:
        self.assertNotEqual(draws(RandomStreams(7), "x"), draws(RandomStreams(8), "x"))
        self.assertNotEqual(draws(RandomStreams(7), "x"), draws(RandomStreams(7), "y"))

    def test_streams_are_independent_of_creation_order(self) -> None:
        a_first = RandomStreams(3)
        expected = draws(a_first, "a")
        b_first = RandomStreams(3)
        draws(b_first, "b", 100)  # another consumer draws heavily first
        self.assertEqual(draws(b_first, "a"), expected)

    def test_stream_object_continues_its_sequence(self) -> None:
        streams = RandomStreams(5)
        self.assertIs(streams.stream("x"), streams.stream("x"))
        first, second = draws(streams, "x", 1), draws(streams, "x", 1)
        self.assertEqual(first + second, draws(RandomStreams(5), "x", 2))

    def test_replications_are_reproducible_and_distinct(self) -> None:
        root = RandomStreams(11)
        self.assertEqual(root.replication(0).root_seed, 9094128205589880845)
        self.assertEqual(
            draws(root.replication(0), "x"), draws(RandomStreams(11).replication(0), "x")
        )
        self.assertNotEqual(draws(root.replication(0), "x"), draws(root.replication(1), "x"))
        self.assertNotEqual(draws(root.replication(0), "x"), draws(RandomStreams(11), "x"))
        with self.assertRaises(ValidationError):
            root.replication(-1)

    def test_invalid_inputs(self) -> None:
        with self.assertRaises(ValidationError):
            RandomStreams(-1)
        with self.assertRaises(ValidationError):
            RandomStreams(1).stream("bad name")


if __name__ == "__main__":
    unittest.main()
