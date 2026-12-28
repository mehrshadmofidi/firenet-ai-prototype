"""Reproducible random-number management.

One root seed per run. Each consumer (traffic arrivals, mobility, noise,
...) draws from its own **named stream**, whose seed is derived from the
root seed and the name with SHA-256. Adding or removing a consumer
therefore never shifts the random sequence of another.

Reproducibility scope: :class:`random.Random` seeded with an ``int``
guarantees an identical ``random()`` sequence across Python versions. The
Python documentation does not guarantee that other methods (``randrange``,
``choice``, ``shuffle``, distribution samplers) stay identical across
versions, so bit-for-bit reproduction across interpreters is only
claimed for the pinned Python 3.12 environment.
"""

import hashlib
import random
from typing import Final, cast

from firenet.core._checks import check_identifier, check_int, check_utf8, fail

MAX_SEED: Final = 2**64 - 1
_DERIVATION_TAG: Final = "firenet-rng-v1"


def _check_seed(owner: str, seed: object) -> int:
    check_int(owner, "seed", seed, minimum=0)
    value = cast(int, seed)
    if value > MAX_SEED:
        raise fail(owner, "seed", f"must be <= 2**64 - 1, got {value}")
    return value


def derive_seed(root_seed: int, name: str) -> int:
    """Derive a 64-bit child seed from ``root_seed`` and a stream ``name``.

    The derivation is part of the reproducibility contract and is pinned by
    known-answer tests. Changing it invalidates every recorded run.
    """
    _check_seed("derive_seed", root_seed)
    if type(name) is not str or not name:
        raise fail("derive_seed", "name", "must be a non-empty string")
    check_utf8("derive_seed", "name", name)
    material = f"{_DERIVATION_TAG}\x00{root_seed}\x00{name}".encode()
    return int.from_bytes(hashlib.sha256(material).digest()[:8], "big")


class RandomStreams:
    """Named, independent random streams derived from one root seed.

    ``stream(name)`` returns the same generator object on every call, so a
    consumer continues its own sequence. Use ``replication(i)`` to obtain
    independent streams for replication ``i`` of an experiment.
    """

    __slots__ = ("_root_seed", "_streams")

    def __init__(self, root_seed: int) -> None:
        self._root_seed = _check_seed("RandomStreams", root_seed)
        self._streams: dict[str, random.Random] = {}

    @property
    def root_seed(self) -> int:
        return self._root_seed

    def stream(self, name: str) -> random.Random:
        """Return the generator for ``name``, creating it on first use."""
        check_identifier("RandomStreams", "name", name)
        generator = self._streams.get(name)
        if generator is None:
            generator = random.Random(derive_seed(self._root_seed, name))
            self._streams[name] = generator
        return generator

    def replication(self, index: int) -> "RandomStreams":
        """Fresh streams for replication ``index`` (0-based)."""
        check_int("RandomStreams", "index", index, minimum=0)
        return RandomStreams(derive_seed(self._root_seed, f"replication/{index}"))
