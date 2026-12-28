"""The decision-policy contract.

A policy receives only an :class:`~firenet.core.observation.Observation`
and returns network actions. It never receives ground truth. The protocol
lives in ``core`` so that the network environment (which calls policies)
and ``firenet.policies`` (which implements them) share one definition
without importing each other.

This module adds no serialized type and does not change ``SCHEMA_VERSION``.
"""

from collections.abc import Sequence
from typing import Protocol

from firenet.core.actions import NetworkAction
from firenet.core.observation import Observation


class Policy(Protocol):
    """A decision policy.

    ``name`` identifies the policy in traces. ``decide`` must be
    deterministic given the observation sequence, return a ``tuple`` or
    ``list`` of network actions (possibly empty), and must not mutate the
    observation.
    """

    @property
    def name(self) -> str: ...

    def decide(self, observation: Observation) -> Sequence[NetworkAction]: ...
