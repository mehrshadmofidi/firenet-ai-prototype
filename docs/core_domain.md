# Core Domain Model (`firenet.core`)

Status: implemented in Phase 1B. This document is the contract for every
other layer. Changing anything below that affects serialized data means
bumping `SCHEMA_VERSION` (see "Serialization contract").

## Design rules

- **Standard library only.** Frozen, slotted, keyword-only dataclasses,
  `enum.StrEnum` / `enum.IntEnum`, and `random.Random`. No new dependencies.
- **Immutable.** Domain collections are tuples and event mappings are read-only; objects cannot be modified after
  construction. A changed state is a new object.
- **Validated at construction.** Every `__post_init__` checks types, ranges
  and cross-object invariants, and raises `firenet.core.ValidationError`
  (a `ValueError`) with a `<Type>.<field>: reason` message. Types are
  checked at runtime because values arrive from configs, traces and,
  later, external APIs.
- **No default parameter values.** The core model never chooses a
  capacity, radius, delay or threshold. Those are scenario inputs and must
  be justified in `EmergencyScenario.assumptions`.

## Units and conventions

Units are part of the field name.

| Suffix | Unit | Example |
|---|---|---|
| `_s` | seconds of simulation time since the scenario start | `time_s`, `duration_s` |
| `_ms` | milliseconds | `latency_ms`, `processing_delay_ms` |
| `_m` | metres | `x_m`, `radius_m` |
| `_mbps` | megabits per second (10^6 bit/s) | `capacity_mbps` |
| `_ratio` | dimensionless, in [0, 1] | `loss_ratio`, `load_ratio` |
| (none, `int`) | a count | `max_sessions`, `population_at_risk` |

- **Space.** A flat local frame in metres with its origin at the south-west
  corner of the scenario area; `x_m` points east and `y_m` north.
  *Assumption:* the area is small enough for a flat-earth approximation.
- **Identifiers.** 1–64 ASCII characters `[A-Za-z0-9_.-]`, starting with a
  letter or digit.
- **Numbers.** These must be finite. `bool` is never accepted as a number.
  Float fields accept plain integers only when exactly representable in binary64.
  Counts must fit Python's decimal conversion limit. Text must encode as UTF-8.
  Domain fields require concrete types to prevent subclasses carrying extra state.
- **Unknown versus zero.** In observations, `None` means "not available to
  the policy", never zero.

## Types

| Module | Types | Role |
|---|---|---|
| `enums` | `SiteStatus`, `TrafficClass`, `Priority` | Shared vocabularies. `Priority` is an internal ordinal scale (higher = more important), **not** 3GPP ARP or 5QI. |
| `geometry` | `Position`, `Area`, `IncidentZone` | Local-frame geometry. The incident is a circle as a placeholder until Phase 2. |
| `state` | `BaseStation`, `EdgeServer`, `TrafficFlow`, `NetworkState` | **Ground truth.** Only the simulator and network environment may read it. |
| `scenario` | `EmergencyScenario` | The fixed input to one run: area, incident, true population at risk, initial ground truth, assumptions. |
| `observation` | `ObservedStation`, `ObservedEdgeServer`, `ObservedFlow`, `Observation` | **What a policy sees.** |
| `actions` | `PrioritizeFlow`, `ReleaseFlowPriority`, `AssignEdgeServer`, `NetworkAction` | Technology-neutral requests from a policy. |
| `events` | `EventKind`, `SimulationEvent`, `check_event_order` | Trace records. |
| `rng` | `derive_seed`, `RandomStreams` | Reproducible randomness. |
| `serialization` | `dumps`, `loads`, `fingerprint`, … | The JSON contract. |

## Invariants

**`TrafficFlow`**
- `throughput_mbps ≤ demand_mbps`.
- Unserved (`serving_station_id is None`) implies throughput 0, latency
  `None`, `loss_ratio = 1` and no edge server.
- A served flow has a `latency_ms`.

**`NetworkState`**
- Identifiers are unique within each collection.
- Every flow references existing stations and edge servers, and none of
  them is `FAILED`. A `DEGRADED` site may serve; how much it can carry is
  for the model to decide.
- The sum of throughputs at a station is ≤ its `capacity_mbps`, with a
  relative tolerance of 1e-9.
- The flows per edge server are ≤ `max_sessions`.

**`EmergencyScenario`**
- `initial_state.time_s == 0`.
- `0 ≤ incident.start_s ≤ duration_s`.
- Every site, flow source and the incident centre lie inside the area
  (boundary inclusive).
- There is at least one non-blank assumption.

**`Observation`**
- `measured_at_s ≤ time_s`; `age_s = time_s − measured_at_s`.
- A detected incident must have started by the measurement time. Its
  geometry and onset represent reported information, which may be approximate.
- Identifiers are unique.
- Flows reference only observed stations and edge servers.

**Trace**
- Event payloads use recursively read-only mappings and tuples in memory.
  JSON output retains objects and arrays. Payload nesting is limited to 100
  levels. Equality distinguishes JSON booleans, integers and floats so that
  equal events always hash to the same fingerprint.
- `sequence` runs 0, 1, 2, … with no gaps.
- `time_s` never decreases.

Not enforced: whether a serving station's disc actually covers a flow's
source. Coverage is a radio-model question (Phase 1C / 2) and must not be
fixed in the domain types.

## Ground truth vs observation (leakage prevention)

Policies must decide on information a real operator could obtain. The
separation is enforced structurally, not by convention:

1. `Observation` and its parts are separate classes. None of them contains
   or references a ground-truth type (checked by a type-graph walk in
   `tests/test_core_observation.py`).
2. These ground-truth-only fields never appear in observable types (tested):
   `demand_mbps`, `capacity_mbps`, `coverage_radius_m`,
   `processing_delay_ms`, `max_sessions`, `source_position`,
   `population_at_risk`.
3. `observation.py` and `actions.py` never import `state` or `scenario`
   (tested statically).
4. `check_action_references(action, observation)` rejects an action that
   names a flow or edge server the policy cannot observe.
5. Policies import only `firenet.core` (layering test), and the
   environment, not the policy, turns ground truth into observations.

What an observation contains is a modelling choice. The current choice
(status, load and utilisation ratios, measured per-flow performance,
approximate positions, an estimated population) is a **hypothesis about
what CAMARA-style network exposure can provide**. It is to be checked
against the specifications in Phase 3, TODO(verify).

## Actions

Actions are intents. The environment validates and applies them, and may
reject them (`EventKind.ACTION_REJECTED`). The vocabulary is deliberately
small: change a flow's priority for a duration, release it, and assign an
edge server. Mapping these to CAMARA Quality-on-Demand or edge APIs is
Phase 3 work and is not claimed here.

## Randomness and reproducibility

- One **root seed** per run, an integer in `[0, 2^64 − 1]`.
- A **named stream** has seed `derive_seed(root, name)`, which is the first
  8 bytes (big-endian) of `SHA-256("firenet-rng-v1\0<root>\0<name>")`.
  Known-answer tests pin it.
- Streams are independent of creation order, so adding a consumer does not
  perturb existing ones.
- `RandomStreams.replication(i)` derives a fresh root with the reserved name
  `replication/<i>`. The slash cannot appear in a consumer stream identifier.
  Isolation of draw order does not establish statistical independence or
  exclude collisions in a 64-bit seed space.
- **Scope of the guarantee.** Python guarantees that `random()` is stable
  for an integer seed across versions. Other `random.Random` methods are
  not guaranteed stable across Python versions, so bit-for-bit
  reproduction is claimed only on the pinned Python 3.12 environment
  with the same interpreter build. The lockfile pins packages, not Python
  patch releases.

## Serialization contract (schema version 1)

- `to_json_dict(obj)` / `from_json_dict(cls, data)` encode one dataclass
  as a JSON object with exactly its constructor fields.
  - Enums are stored by value (`Priority` as an int, everything else as a
    string); tuples become arrays; `float` fields are always JSON floats.
  - `-0.0` is stored as `0.0`. NaN and ±∞ are rejected.
  - Unknown, missing or wrongly typed keys are rejected with
    `SerializationError`.
  - Decoding runs the constructors, so every invariant is re-checked.
- `dumps(obj)` writes the canonical text:
  `{"data":{…},"schema_version":1,"type":"<ClassName>"}`. Keys are sorted,
  there is no whitespace, and output is UTF-8 with no ASCII escaping.
- `loads(text, *allowed_types)` parses it. Duplicate keys, `NaN` and
  `Infinity` are rejected, and the envelope's `type` must be one of
  `allowed_types` (use `*ACTION_TYPES` for actions).
- `fingerprint(obj)` is `"sha256:" + sha256(dumps(obj))`. Equal objects
  give equal fingerprints, including `1` vs `1.0` and `-0.0` vs `0.0`.
  This is the basis for config hashes in run manifests (Phase 1D).
- **Versioning.** Any change to field names, field meanings, units, enum
  values or the encoding rules must bump `SCHEMA_VERSION`. Readers reject
  versions they do not support.

## Additions in Phase 1C (no schema change)

- `core.policy.Policy`: the decision-policy protocol (`name`, and
  `decide(Observation) -> Sequence[NetworkAction]`). It is typing only and
  adds no serialized type.
- Event **payload** contents are now fixed by `firenet.network.trace`
  (payload version 1, carried in each payload as `payload_version`). The
  core envelope and `SCHEMA_VERSION` are unchanged. Proposed incompatible
  core changes are listed in [simulation_model.md](simulation_model.md) §6.

## Not in the core model

Simulation logic, observation models, action effects, policies, KPI
definitions, config file loading, and CAMARA or MCP mappings live in other
layers (see [simulation_model.md](simulation_model.md)).
