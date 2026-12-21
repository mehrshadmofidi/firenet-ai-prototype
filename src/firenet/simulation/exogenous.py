"""Exogenous scenario inputs: changes that no policy can influence.

Phase 1C supports scheduled site status changes (for example a base
station destroyed by fire). The schedule is fixed before a run and is
identical for every policy compared on a scenario, and it involves no
randomness, so a policy cannot alter external conditions through random
draw order.
"""

from dataclasses import dataclass
from enum import StrEnum

from firenet.core import EmergencyScenario, SiteStatus, ValidationError
from firenet.core._checks import (  # internal helpers shared within firenet
    check_identifier,
    check_instance,
    check_real,
    check_tuple_of,
)
from firenet.simulation.clock import to_ticks


class SiteKind(StrEnum):
    BASE_STATION = "base_station"
    EDGE_SERVER = "edge_server"


@dataclass(frozen=True, slots=True, kw_only=True)
class SiteStatusChange:
    """Set ``site_id`` to ``status`` at simulation time ``time_s``."""

    time_s: float
    site_kind: SiteKind
    site_id: str
    status: SiteStatus

    def __post_init__(self) -> None:
        owner = "SiteStatusChange"
        check_real(owner, "time_s", self.time_s, minimum=0.0)
        check_instance(owner, "site_kind", self.site_kind, SiteKind)
        check_identifier(owner, "site_id", self.site_id)
        check_instance(owner, "status", self.status, SiteStatus)


@dataclass(frozen=True, slots=True, kw_only=True)
class ExogenousSchedule:
    """All exogenous changes of one scenario, applied in time order.

    Changes at the same instant apply in declaration order.
    """

    site_changes: tuple[SiteStatusChange, ...]

    def __post_init__(self) -> None:
        check_tuple_of("ExogenousSchedule", "site_changes", self.site_changes, SiteStatusChange)

    def check_against(self, scenario: EmergencyScenario) -> None:
        """Reject changes that name unknown sites or fall after the scenario end."""
        state = scenario.initial_state
        known = {
            SiteKind.BASE_STATION: {s.station_id for s in state.base_stations},
            SiteKind.EDGE_SERVER: {e.server_id for e in state.edge_servers},
        }
        end = to_ticks(scenario.duration_s, owner="scenario", field="duration_s")
        for index, change in enumerate(self.site_changes):
            where = f"ExogenousSchedule.site_changes[{index}]"
            if change.site_id not in known[change.site_kind]:
                raise ValidationError(f"{where}: unknown {change.site_kind} {change.site_id!r}")
            if to_ticks(change.time_s, owner=where, field="time_s") > end:
                raise ValidationError(f"{where}: time_s is after the end of the scenario")
