"""Planar geometry in a scenario-local frame.

Coordinates are metres in a flat local frame with its origin at the
south-west corner of the scenario area: ``x_m`` points east, ``y_m`` north.
Assumption: scenario areas are small enough (tens of km) for a flat-earth
approximation. Geodetic coordinates are out of scope until real location
data is integrated.
"""

import math
from dataclasses import dataclass

from firenet.core._checks import check_instance, check_real


@dataclass(frozen=True, slots=True, kw_only=True)
class Position:
    """A point in the scenario-local frame, in metres."""

    x_m: float
    y_m: float

    def __post_init__(self) -> None:
        check_real("Position", "x_m", self.x_m)
        check_real("Position", "y_m", self.y_m)

    def distance_to(self, other: "Position") -> float:
        """Euclidean distance in metres."""
        return math.hypot(self.x_m - other.x_m, self.y_m - other.y_m)


@dataclass(frozen=True, slots=True, kw_only=True)
class Area:
    """The rectangular scenario area ``[0, width_m] x [0, height_m]``."""

    width_m: float
    height_m: float

    def __post_init__(self) -> None:
        check_real("Area", "width_m", self.width_m, minimum=0.0, exclusive_minimum=True)
        check_real("Area", "height_m", self.height_m, minimum=0.0, exclusive_minimum=True)

    def contains(self, position: Position) -> bool:
        """True if ``position`` lies inside the area or on its boundary."""
        return 0.0 <= position.x_m <= self.width_m and 0.0 <= position.y_m <= self.height_m


@dataclass(frozen=True, slots=True, kw_only=True)
class IncidentZone:
    """A circular hazard zone, active from ``start_s`` (simulation time).

    The circle is a placeholder shape. Realistic fire perimeters arrive with
    the fire-spread model (Phase 2).
    """

    center: Position
    radius_m: float
    start_s: float

    def __post_init__(self) -> None:
        check_instance("IncidentZone", "center", self.center, Position)
        check_real("IncidentZone", "radius_m", self.radius_m, minimum=0.0, exclusive_minimum=True)
        check_real("IncidentZone", "start_s", self.start_s, minimum=0.0)

    def contains(self, position: Position) -> bool:
        return self.center.distance_to(position) <= self.radius_m
