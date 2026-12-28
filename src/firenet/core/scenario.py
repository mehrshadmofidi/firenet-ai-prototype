"""Emergency scenario definition: the fixed input to one simulation run."""

from dataclasses import dataclass

from firenet.core._checks import (
    check_identifier,
    check_instance,
    check_int,
    check_real,
    check_tuple_of,
    check_utf8,
    fail,
)
from firenet.core.geometry import Area, IncidentZone, Position
from firenet.core.state import NetworkState


@dataclass(frozen=True, slots=True, kw_only=True)
class EmergencyScenario:
    """A complete, self-describing scenario.

    The core model assigns **no default parameter values**. Every number in
    a scenario is a modelling choice, so ``assumptions`` must state, in
    plain text, where the values come from (literature, measurement, or an
    explicit illustrative choice). It must not be empty.

    ``population_at_risk`` is the true number of civilians inside the
    incident zone; policies only ever see an estimate of it.

    Invariants: ``initial_state.time_s == 0``; the incident starts within
    ``[0, duration_s]``; every site, flow source and the incident centre lie
    inside ``area``.
    """

    scenario_id: str
    description: str
    duration_s: float
    area: Area
    incident: IncidentZone
    population_at_risk: int
    initial_state: NetworkState
    assumptions: tuple[str, ...]

    def __post_init__(self) -> None:
        owner = "EmergencyScenario"
        check_identifier(owner, "scenario_id", self.scenario_id)
        check_instance(owner, "description", self.description, str)
        check_utf8(owner, "description", self.description)
        if not self.description.strip():
            raise fail(owner, "description", "must not be blank")
        check_real(owner, "duration_s", self.duration_s, minimum=0.0, exclusive_minimum=True)
        check_instance(owner, "area", self.area, Area)
        check_instance(owner, "incident", self.incident, IncidentZone)
        check_int(owner, "population_at_risk", self.population_at_risk, minimum=0)
        check_instance(owner, "initial_state", self.initial_state, NetworkState)
        check_tuple_of(owner, "assumptions", self.assumptions, str)
        for assumption in self.assumptions:
            check_utf8(owner, "assumptions", assumption)
        if not self.assumptions or any(not a.strip() for a in self.assumptions):
            raise fail(owner, "assumptions", "must list at least one non-blank assumption")

        if self.initial_state.time_s != 0:
            raise fail(owner, "initial_state.time_s", "must be 0")
        if self.incident.start_s > self.duration_s:
            raise fail(owner, "incident.start_s", "is after the end of the scenario")

        positions: list[tuple[str, Position]] = [("incident.center", self.incident.center)]
        state = self.initial_state
        positions += [(f"base_stations[{s.station_id}]", s.position) for s in state.base_stations]
        positions += [(f"edge_servers[{e.server_id}]", e.position) for e in state.edge_servers]
        positions += [(f"flows[{f.flow_id}]", f.source_position) for f in state.flows]
        for where, position in positions:
            if not self.area.contains(position):
                raise fail(owner, where, "lies outside the scenario area")
