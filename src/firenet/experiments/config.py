"""Strict, validated TOML experiment configuration (``config_version`` 1 or 2).

Version 2 (Phase 2B) adds one required table, ``[exogenous]``, holding the
stochastic failure/repair groups (an empty ``failure_groups`` array keeps
the deterministic schedule mode). Version 1 files stay valid, and their
normalized form and hash are unchanged.

The file states everything an experiment depends on apart from the root
seed: the scenario (topology, flows, incident), the exogenous schedule, the
environment parameters, the policies with their parameters, the
replication plan and the experiment's assumptions. There are **no
defaults**: every key is required, unknown keys are rejected at every
level, numbers must be finite TOML numbers (an integer is accepted where a
real is expected and converted to float; a boolean never is), and every
domain constructor re-checks its own invariants.

The *normalized* config is a canonical JSON object built from the parsed
values (``normalized_config``). Its SHA-256 (``config_sha256``) identifies
the configuration: two files that differ only in formatting, comments,
key order or ``150`` vs ``150.0`` have the same hash. The schema is
documented in ``docs/experiment_protocol.md``.
"""

import hashlib
import json
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Final, cast

from firenet.core import (
    Area,
    BaseStation,
    EdgeServer,
    EmergencyScenario,
    IncidentZone,
    JSONObject,
    JSONValue,
    NetworkState,
    Policy,
    Position,
    Priority,
    SerializationError,
    SiteStatus,
    TrafficClass,
    TrafficFlow,
    ValidationError,
    from_json_dict,
    to_json_dict,
)
from firenet.core._checks import (  # internal helper shared within firenet
    check_identifier,
    check_real,
)
from firenet.network import EnvironmentConfig, NetworkModelParameters, ObservationModelParameters
from firenet.policies import (
    NoOpPolicy,
    RuleBasedV1Config,
    RuleBasedV1Policy,
    StaticPriorityPolicy,
)
from firenet.simulation import (
    EquipmentFailureModel,
    ExogenousModel,
    ExogenousSchedule,
    FailureGroup,
    ParameterBasis,
    PowerInterruptionModel,
    SiteKind,
    SiteStatusChange,
    flow_spec,
)

CONFIG_VERSION: Final = 2  # the newest version; new files should use it
SUPPORTED_CONFIG_VERSIONS: Final = (1, 2)
MAX_REPLICATIONS: Final = 10_000


class ConfigError(ValueError):
    """The configuration file is malformed or violates a domain invariant."""


def canonical_json(value: object) -> str:
    """Canonical JSON text: sorted keys, no whitespace, UTF-8, finite numbers only."""
    try:
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
    except ValueError as exc:
        raise SerializationError(f"not canonical JSON: {exc}") from exc


def sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


# -- policy specifications ----------------------------------------------------


@dataclass(frozen=True, slots=True)
class NoOpSpec:
    kind: str = NoOpPolicy.name


@dataclass(frozen=True, slots=True)
class StaticPrioritySpec:
    hold_s: float
    class_priorities: tuple[tuple[TrafficClass, Priority], ...]
    kind: str = StaticPriorityPolicy.name


@dataclass(frozen=True, slots=True)
class RuleBasedV1Spec:
    hold_s: float
    qod_priority: Priority
    qod_classes: tuple[TrafficClass, ...]
    edge_classes: tuple[TrafficClass, ...]
    kind: str = RuleBasedV1Policy.name


type PolicySpec = NoOpSpec | StaticPrioritySpec | RuleBasedV1Spec


def build_policy(spec: PolicySpec) -> Policy:
    """A **fresh** policy instance for one episode."""
    match spec:
        case NoOpSpec():
            return NoOpPolicy()
        case StaticPrioritySpec():
            return StaticPriorityPolicy(dict(spec.class_priorities), hold_s=spec.hold_s)
        case RuleBasedV1Spec():
            return RuleBasedV1Policy(
                RuleBasedV1Config(
                    hold_s=spec.hold_s,
                    qod_priority=spec.qod_priority,
                    qod_classes=spec.qod_classes,
                    edge_classes=spec.edge_classes,
                )
            )


def policy_json(spec: PolicySpec) -> JSONObject:
    match spec:
        case NoOpSpec():
            return {"kind": spec.kind}
        case StaticPrioritySpec():
            return {
                "kind": spec.kind,
                "hold_s": spec.hold_s,
                "class_priorities": {c.value: p.name for c, p in spec.class_priorities},
            }
        case RuleBasedV1Spec():
            return {
                "kind": spec.kind,
                "hold_s": spec.hold_s,
                "qod_priority": spec.qod_priority.name,
                "qod_classes": [c.value for c in spec.qod_classes],
                "edge_classes": [c.value for c in spec.edge_classes],
            }


# -- the configuration --------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class ExperimentConfig:
    config_version: int
    experiment_id: str
    description: str
    assumptions: tuple[str, ...]
    replications: int
    confidence_level: float
    reference_policy: str
    scenario: EmergencyScenario
    schedule: ExogenousSchedule
    environment: EnvironmentConfig
    policies: tuple[PolicySpec, ...]
    exogenous: ExogenousModel

    def __post_init__(self) -> None:
        if (
            type(self.config_version) is not int
            or self.config_version not in SUPPORTED_CONFIG_VERSIONS
        ):
            raise ConfigError(f"config_version: only {list(SUPPORTED_CONFIG_VERSIONS)} supported")
        if self.config_version == 1 and self.exogenous.failure_groups:
            raise ConfigError("exogenous: stochastic failures need config_version 2")
        try:
            check_identifier("config", "experiment_id", self.experiment_id)
        except ValidationError as exc:
            raise ConfigError(str(exc)) from None
        if not self.description.strip() or not self.assumptions:
            raise ConfigError("description and at least one assumption are required")
        if any(not a.strip() for a in self.assumptions):
            raise ConfigError("assumptions: entries must be non-empty")
        if type(self.replications) is not int or not 1 <= self.replications <= MAX_REPLICATIONS:
            raise ConfigError(f"run.replications: must be in 1..{MAX_REPLICATIONS}")
        if not 0.0 < self.confidence_level < 1.0:
            raise ConfigError("run.confidence_level: must be in (0, 1)")
        kinds = [spec.kind for spec in self.policies]
        if not kinds or len(set(kinds)) != len(kinds):
            raise ConfigError("policies: at least one, and each kind at most once")
        if self.reference_policy not in kinds:
            raise ConfigError("run.reference_policy: must name a configured policy kind")
        try:
            self.schedule.check_against(self.scenario)
        except ValidationError as exc:
            raise ConfigError(f"schedule: {exc}") from None
        try:
            self.exogenous.check_against(self.scenario, self.schedule)
        except ValidationError as exc:
            raise ConfigError(f"exogenous: {exc}") from None

    @property
    def policy_names(self) -> tuple[str, ...]:
        return tuple(spec.kind for spec in self.policies)


def normalized_config(config: ExperimentConfig) -> JSONObject:
    """The complete configuration as plain JSON, independent of TOML formatting.

    A version 1 config has no ``exogenous`` key, so its hash is the Phase 1D hash.
    """
    normalized: JSONObject = {
        "config_version": config.config_version,
        "experiment_id": config.experiment_id,
        "description": config.description,
        "assumptions": list(config.assumptions),
        "run": {
            "replications": config.replications,
            "confidence_level": config.confidence_level,
            "reference_policy": config.reference_policy,
        },
        "scenario": to_json_dict(config.scenario),
        "schedule": to_json_dict(config.schedule),
        "environment": to_json_dict(config.environment),
        "policies": cast(list[JSONValue], [policy_json(spec) for spec in config.policies]),
    }
    if config.config_version >= 2:
        normalized["exogenous"] = to_json_dict(config.exogenous)
    return normalized


def config_sha256(config: ExperimentConfig) -> str:
    return sha256_text(canonical_json(normalized_config(config)))


# -- strict TOML reading ------------------------------------------------------


class _Table:
    """A TOML table whose keys must all be consumed exactly once."""

    def __init__(self, data: object, path: str) -> None:
        if not isinstance(data, dict):
            raise ConfigError(f"{path}: expected a table")
        self.data: dict[str, object] = data
        self.path = path
        self.used: set[str] = set()

    def raw(self, key: str) -> object:
        if key not in self.data:
            raise ConfigError(f"{self.path}.{key}: missing required key")
        self.used.add(key)
        return self.data[key]

    def string(self, key: str) -> str:
        value = self.raw(key)
        if type(value) is not str:
            raise ConfigError(f"{self.path}.{key}: expected a string")
        return value

    def strings(self, key: str) -> tuple[str, ...]:
        value = self.raw(key)
        if not isinstance(value, list) or any(type(v) is not str for v in value):
            raise ConfigError(f"{self.path}.{key}: expected an array of strings")
        return tuple(cast(list[str], value))

    def real(self, key: str) -> float:
        value = self.raw(key)
        if type(value) not in (int, float):
            raise ConfigError(f"{self.path}.{key}: expected a number")
        _build(self.path, lambda: check_real(self.path, key, value))
        number = float(cast(float, value))
        return number

    def integer(self, key: str) -> int:
        value = self.raw(key)
        if type(value) is not int:
            raise ConfigError(f"{self.path}.{key}: expected an integer")
        return value

    def enum_value[E: Enum](self, key: str, cls: type[E]) -> E:
        return _enum_by_value(self.string(key), cls, f"{self.path}.{key}")

    def priority(self, key: str) -> Priority:
        return _priority(self.string(key), f"{self.path}.{key}")

    def table(self, key: str) -> "_Table":
        return _Table(self.raw(key), f"{self.path}.{key}")

    def tables(self, key: str) -> list["_Table"]:
        value = self.raw(key)
        if not isinstance(value, list):
            raise ConfigError(f"{self.path}.{key}: expected an array of tables")
        return [_Table(item, f"{self.path}.{key}[{i}]") for i, item in enumerate(value)]

    def done(self) -> None:
        unknown = sorted(set(self.data) - self.used)
        if unknown:
            raise ConfigError(f"{self.path}: unknown key(s) {unknown}")


def _enum_by_value[E: Enum](value: str, cls: type[E], path: str) -> E:
    for member in cls:
        if member.value == value:
            return member
    allowed = [str(m.value) for m in cls]
    raise ConfigError(f"{path}: {value!r} is not one of {allowed}")


def _priority(name: str, path: str) -> Priority:
    if name not in Priority.__members__:
        raise ConfigError(f"{path}: {name!r} is not one of {list(Priority.__members__)}")
    return Priority[name]


def _build[T](path: str, factory: Callable[[], T]) -> T:
    """Run a domain constructor, reporting its validation error with the config path."""
    try:
        return factory()
    except ValidationError as exc:
        raise ConfigError(f"{path}: {exc}") from None


def _position(table: _Table) -> Position:
    return _build(table.path, lambda: Position(x_m=table.real("x_m"), y_m=table.real("y_m")))


def _item[T](table: _Table, make: Callable[[_Table], T]) -> T:
    """Build one array-of-tables entry and reject its unknown keys."""
    value = _build(table.path, lambda: make(table))
    table.done()
    return value


def _station(t: _Table) -> BaseStation:
    return BaseStation(
        station_id=t.string("station_id"),
        position=_position(t),
        coverage_radius_m=t.real("coverage_radius_m"),
        capacity_mbps=t.real("capacity_mbps"),
        status=t.enum_value("status", SiteStatus),
    )


def _server(t: _Table) -> EdgeServer:
    return EdgeServer(
        server_id=t.string("server_id"),
        position=_position(t),
        max_sessions=t.integer("max_sessions"),
        processing_delay_ms=t.real("processing_delay_ms"),
        status=t.enum_value("status", SiteStatus),
    )


def _flow(t: _Table) -> TrafficFlow:
    return flow_spec(
        t.string("flow_id"),
        t.enum_value("traffic_class", TrafficClass),
        x_m=t.real("x_m"),
        y_m=t.real("y_m"),
        demand_mbps=t.real("demand_mbps"),
        latency_budget_ms=t.real("latency_budget_ms"),
        priority=t.priority("base_priority"),
    )


def _site_change(t: _Table) -> SiteStatusChange:
    return SiteStatusChange(
        time_s=t.real("time_s"),
        site_kind=t.enum_value("site_kind", SiteKind),
        site_id=t.string("site_id"),
        status=t.enum_value("status", SiteStatus),
    )


def _scenario(table: _Table) -> EmergencyScenario:
    area_t, incident_t = table.table("area"), table.table("incident")
    area = _build(
        area_t.path, lambda: Area(width_m=area_t.real("width_m"), height_m=area_t.real("height_m"))
    )
    incident = _build(
        incident_t.path,
        lambda: IncidentZone(
            center=_position(incident_t),
            radius_m=incident_t.real("radius_m"),
            start_s=incident_t.real("start_s"),
        ),
    )
    area_t.done()
    incident_t.done()
    stations = [_item(t, _station) for t in table.tables("base_stations")]
    servers = [_item(t, _server) for t in table.tables("edge_servers")]
    flows = [_item(t, _flow) for t in table.tables("flows")]
    scenario = _build(
        table.path,
        lambda: EmergencyScenario(
            scenario_id=table.string("scenario_id"),
            description=table.string("description"),
            duration_s=table.real("duration_s"),
            area=area,
            incident=incident,
            population_at_risk=table.integer("population_at_risk"),
            initial_state=NetworkState(
                time_s=0.0,
                base_stations=tuple(stations),
                edge_servers=tuple(servers),
                flows=tuple(flows),
            ),
            assumptions=table.strings("assumptions"),
        ),
    )
    table.done()
    return scenario


def _schedule(table: _Table) -> ExogenousSchedule:
    changes = [_item(t, _site_change) for t in table.tables("site_changes")]
    table.done()
    return _build(table.path, lambda: ExogenousSchedule(site_changes=tuple(changes)))


def _environment(table: _Table) -> EnvironmentConfig:
    net, obs = table.table("network"), table.table("observation")
    network = _build(
        net.path,
        lambda: NetworkModelParameters(
            mean_packet_size_bits=net.real("mean_packet_size_bits"),
            radio_access_delay_ms=net.real("radio_access_delay_ms"),
            buffer_delay_limit_ms=net.real("buffer_delay_limit_ms"),
            remote_server_delay_ms=net.real("remote_server_delay_ms"),
            degraded_capacity_factor=net.real("degraded_capacity_factor"),
        ),
    )
    observation = _build(
        obs.path,
        lambda: ObservationModelParameters(
            measurement_delay_s=obs.real("measurement_delay_s"),
            incident_detection_delay_s=obs.real("incident_detection_delay_s"),
            latency_noise_sigma=obs.real("latency_noise_sigma"),
            throughput_noise_sigma=obs.real("throughput_noise_sigma"),
            ratio_noise_sd=obs.real("ratio_noise_sd"),
            position_noise_m=obs.real("position_noise_m"),
            population_noise_sigma=obs.real("population_noise_sigma"),
            missing_probability=obs.real("missing_probability"),
        ),
    )
    net.done()
    obs.done()
    environment = _build(
        table.path,
        lambda: EnvironmentConfig(
            decision_interval_s=table.real("decision_interval_s"),
            network=network,
            observation=observation,
        ),
    )
    table.done()
    return environment


def _optional_table(table: _Table, key: str) -> "_Table | None":
    """An optional sub-table: absent in TOML, or ``null`` in normalized JSON, means disabled."""
    if key not in table.data:
        return None
    value = table.raw(key)
    return None if value is None else _Table(value, f"{table.path}.{key}")


def _equipment(t: _Table) -> EquipmentFailureModel:
    return EquipmentFailureModel(
        mean_time_to_failure_s=t.real("mean_time_to_failure_s"),
        mean_time_to_repair_s=t.real("mean_time_to_repair_s"),
        basis=t.enum_value("basis", ParameterBasis),
    )


def _power(t: _Table) -> PowerInterruptionModel:
    return PowerInterruptionModel(
        mean_time_between_interruptions_s=t.real("mean_time_between_interruptions_s"),
        mean_interruption_duration_s=t.real("mean_interruption_duration_s"),
        battery_autonomy_s=t.real("battery_autonomy_s"),
        battery_status=t.enum_value("battery_status", SiteStatus),
        basis=t.enum_value("basis", ParameterBasis),
    )


def _failure_group(t: _Table) -> FailureGroup:
    equipment_t, power_t = _optional_table(t, "equipment"), _optional_table(t, "power")
    equipment = None if equipment_t is None else _item(equipment_t, _equipment)
    power = None if power_t is None else _item(power_t, _power)
    return FailureGroup(
        group_id=t.string("group_id"),
        site_kind=t.enum_value("site_kind", SiteKind),
        site_ids=t.strings("site_ids"),
        equipment=equipment,
        power=power,
    )


def _exogenous(table: _Table) -> ExogenousModel:
    groups = [_item(t, _failure_group) for t in table.tables("failure_groups")]
    table.done()
    return _build(table.path, lambda: ExogenousModel(failure_groups=tuple(groups)))


def _classes(table: _Table, key: str) -> tuple[TrafficClass, ...]:
    path = f"{table.path}.{key}"
    classes = tuple(_enum_by_value(v, TrafficClass, path) for v in table.strings(key))
    if len(set(classes)) != len(classes):
        raise ConfigError(f"{path}: duplicate traffic class")
    return classes


def _policy(table: _Table) -> PolicySpec:
    kind = table.string("kind")
    spec: PolicySpec
    if kind == NoOpPolicy.name:
        spec = NoOpSpec()
    elif kind == StaticPriorityPolicy.name:
        mapping_t = table.table("class_priorities")
        if not mapping_t.data:
            raise ConfigError(f"{mapping_t.path}: must map at least one traffic class")
        pairs = []
        for traffic_class in TrafficClass:  # canonical order
            if traffic_class.value in mapping_t.data:
                pairs.append((traffic_class, mapping_t.priority(traffic_class.value)))
        mapping_t.done()
        spec = StaticPrioritySpec(hold_s=table.real("hold_s"), class_priorities=tuple(pairs))
    elif kind == RuleBasedV1Policy.name:
        spec = RuleBasedV1Spec(
            hold_s=table.real("hold_s"),
            qod_priority=table.priority("qod_priority"),
            qod_classes=_classes(table, "qod_classes"),
            edge_classes=_classes(table, "edge_classes"),
        )
    else:
        names = [NoOpPolicy.name, StaticPriorityPolicy.name, RuleBasedV1Policy.name]
        raise ConfigError(f"{table.path}.kind: {kind!r} is not one of {names}")
    table.done()
    _build(table.path, lambda: build_policy(spec))  # validates the parameters now
    return spec


def parse_config(
    data: dict[str, object], *, source: str = "config", normalized: bool = False
) -> ExperimentConfig:
    """Build an :class:`ExperimentConfig` from parsed TOML data."""
    root = _Table(data, source)
    run = root.table("run")
    config_version = root.integer("config_version")
    if config_version not in SUPPORTED_CONFIG_VERSIONS:
        raise ConfigError(
            f"{source}.config_version: only {list(SUPPORTED_CONFIG_VERSIONS)} supported"
        )
    experiment_id = root.string("experiment_id")
    description = root.string("description")
    assumptions = root.strings("assumptions")
    replications = run.integer("replications")
    confidence_level = run.real("confidence_level")
    reference_policy = run.string("reference_policy")
    scenario = (
        from_json_dict(EmergencyScenario, root.raw("scenario"))
        if normalized
        else _scenario(root.table("scenario"))
    )
    schedule = _schedule(root.table("schedule"))
    environment = _environment(root.table("environment"))
    policies = tuple(_policy(t) for t in root.tables("policies"))
    exogenous = (
        _exogenous(root.table("exogenous"))
        if config_version >= 2
        else ExogenousModel(failure_groups=())
    )
    try:
        config = ExperimentConfig(
            config_version=config_version,
            experiment_id=experiment_id,
            description=description,
            assumptions=assumptions,
            replications=replications,
            confidence_level=confidence_level,
            reference_policy=reference_policy,
            scenario=scenario,
            schedule=schedule,
            environment=environment,
            policies=policies,
            exogenous=exogenous,
        )
    except ConfigError as exc:
        raise ConfigError(f"{source}: {exc}") from None
    run.done()
    root.done()
    return config


def load_config(path: Path) -> ExperimentConfig:
    """Read and validate a TOML experiment configuration."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path}: cannot read: {exc}") from None
    except (ValueError, RecursionError) as exc:
        raise ConfigError(f"{path}: invalid TOML: {exc}") from None
    return parse_config(data, source=path.name)
