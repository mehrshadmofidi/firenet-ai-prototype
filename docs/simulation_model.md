# Simulation Model (Phase 1C, extended in Phase 2B)

Status: implemented in Phases 1C and 2B and **illustrative, not calibrated**. This
model exists to make policies comparable under stated assumptions. Its
outputs describe the model, not any real network (evidence level `E0`, see
[research_questions.md](research_questions.md)).

Code: `firenet.simulation` (clock, exogenous schedule, synthetic scenario,
stochastic failure and repair, per-replication realizations),
`firenet.network` (model, observation model, executor, trace, environment),
`firenet.policies` (baselines, V1 compatibility).

## 1. Time and event order

- SimPy keeps time in **integer ticks of 1 ms**
  (`simulation.clock.TICKS_PER_SECOND = 1000`). Scenario durations,
  scheduled changes, the decision interval and the measurement delay must
  be multiples of 1 ms. This removes floating-point drift from the clock.
- A single SimPy process executes a precomputed timeline in the total order
  `(tick, rank, declaration order)`. The ranks are: `scenario_started`
  (−1), exogenous changes (0), decision epochs (1), `scenario_ended` (2).
- Decision epochs fall at `t_k = k·Δ` for every `t_k ≤ duration_s`. At each
  epoch:
  1. expire priority holds with `expires_at_s ≤ t_k`;
  2. evaluate the model, giving the ground-truth snapshot at `t_k`;
  3. deliver the newest snapshot with time `≤ t_k − measurement_delay_s`,
     build an observation, call the policy, and execute its actions in
     order.
- **Quasi-static assumption.** The state is evaluated only at epochs and
  is held constant between them. Actions change control state at once and
  appear in ground truth from `t_{k+1}`. Hold expiry therefore has
  **epoch granularity**. A hold no longer than Δ expires before it
  affects a snapshot. Decisions at the final epoch have no later snapshot.
  Each sample represents [t_k, min(t_k + Δ, duration_s)), including any
  shorter final interval. A sample at the horizon has zero time weight.
  Off-grid site changes update control state at their event tick and affect
  performance only at the next epoch.
- If no measurement has been delivered yet (`t_k < measurement_delay_s`),
  the policy is not consulted at that epoch.

## 2. Network model (`network.model.evaluate_network`)

A pure function of: the static topology (from `scenario.initial_state`),
the current site statuses, the effective priorities, the edge reservations
and `NetworkModelParameters`. It draws no random numbers.

`initial_state` is used as a **specification**: site positions, capacities,
radii and edge limits, plus flow class, base priority, source position,
demand and latency budget. Its status and performance fields are
recomputed. Edge reservations of served template flows become initial
reservations.

### 2.1 Attachment
A flow attaches to the **nearest non-failed station whose coverage disc
contains its source** (`distance ≤ coverage_radius_m`, boundary inclusive;
ties go to the lowest station id). A flow inside no disc is unserved.
*Assumption:* disc coverage with no path loss, interference or handover
hysteresis.

### 2.2 Effective capacity
`C_eff = C` (operational), `C · f_deg` (degraded), `0` (failed), with
`f_deg = degraded_capacity_factor ∈ (0, 1]`.

### 2.3 Allocation: strict priority with max-min fairness inside a level
At each station, priority levels are served from highest to lowest. A
level whose total demand fits in the remaining capacity is served in full.
Otherwise it shares the remainder by **water-filling**: each flow receives
`min(d_i, λ)`, where the water level λ satisfies `Σ min(d_i, λ) = R`. All
lower levels then receive 0.

*Justification:* this is a fluid abstraction of a strict-priority
scheduler with fair sharing (round-robin-like) inside a class under equal
channel conditions.
*Guarantees (tested):* `0 ≤ x_i ≤ d_i` and `Σ x_i ≤ C_eff`. A flow with
`d_i > 0` and `x_i = 0` is **blocked** and recorded as unserved.

### 2.4 Latency (one-way, device to application, ms)
```
latency = radio_access_delay_ms + T_k + path_ms
```
**Station sojourn time `T_k`** follows the M/M/1 model with
**preemptive-resume priority** and a common service rate `μ = 10^6 C_eff / L`
(L = `mean_packet_size_bits`):
```
T_k = (1/μ) / ((1 − σ_{>k}) · (1 − σ_{≥k}))
```
Here `σ_{>k}` and `σ_{≥k}` are the carried utilizations of classes strictly
above, and at or above, flow k's priority. With capacity in Mbps, μ is in packets/s and the displayed
formula gives seconds. Multiply by 1000 for ms. For common exponential
service, E[S²] = 2/μ², so the residual-work term in the general
preemptive-resume M/G/1 equation is σ_{≥k}/μ. Its numerator simplifies to
(1 − σ_{≥k})/μ + σ_{≥k}/μ = 1/μ. See [J. Virtamo, Priority queues,
slides 9–10](https://www.netlab.tkk.fi/opetus/s383143/kalvot/E_priority.pdf#page=9).
This stationary result requires σ_{≥k} < 1. Applying it at individual
epochs with fluid admitted rates is an approximation. No packets are simulated.

- **Saturation.** If `1 − σ_{≥k} ≤ 10⁻⁹`, the model treats the class as saturated and sets
  `T_k = buffer_delay_limit_ms`.
- **Buffer cap.** Otherwise `T_k = min(formula, buffer_delay_limit_ms)`. The cap applies to total station sojourn, including service. It can even fall below the packet service time for small capacities. It is a heuristic and does not determine loss.
- *Assumptions:* Poisson arrivals and exponential packet sizes; utilization
  is computed from carried, not offered, load.

**Application path `path_ms`:**
- No edge: `remote_server_delay_ms`.
- Edge: `processing_delay_ms / (f_deg if the edge is degraded else 1)`
  plus `distance(station, edge) / v_fibre`, with
  `v_fibre = 2·10⁸ m/s` as an assumed effective speed. Multiply the propagation term by 1000 for ms. Straight-line distance ignores path stretch and switching delay.

### 2.5 Loss: fluid overflow approximation (explicitly approximate)
```
loss = (d − x) / d   if d > 0,   else 0
```
This formula applies to attached flows. A disconnected flow has
loss_ratio = 1 even at zero demand by the core unserved convention.
That sentinel is not evidence of packet drops. A covered idle flow has
zero loss and a hypothetical latency. Blocked and disconnected flows
share the unserved encoding. To distinguish them, repeat the disc test
against non-failed stations at the same epoch. Traffic beyond the allocated rate counts as lost. The approximation
**ignores** stochastic buffer overflow below saturation, retransmissions,
radio errors and congestion-control reactions.

### 2.6 Service classification (ground truth, Phase 1D)
`NetworkSnapshot.flow_service` records, for each flow, `served`, `blocked`
(inside a live station's coverage disc, positive demand, zero allocation)
or `disconnected` (no live station covers it). Metrics use it to separate
starvation from loss of coverage ([metrics.md](metrics.md)). Policies never
see it.

### 2.7 Utilizations (ground truth, used by the observation model)
- Station: `Σ x / C_eff`, or `None` for a failed station (zero capacity
  gives "unavailable", never NaN).
- Edge: reservations / `max_sessions`, or `None` when failed.

## 3. Observation model (`network.observation_model`)

| Quantity | Observed as | Noise |
|---|---|---|
| Station status, position | exact (infrastructure facts) | none |
| Station load | `clip(u + sd·z, 0, 1)` | additive Gaussian |
| Edge status, position | exact | none |
| Edge utilization | `clip(u + sd·z, 0, 1)` | additive Gaussian |
| Flow class, priority, budget, serving station, edge | exact (control-plane facts) | none |
| Flow latency | `ℓ · exp(σ_ℓ z)` | log-normal (positive) |
| Flow throughput | `x · exp(σ_x z)` | log-normal |
| Flow loss | `clip(p + sd·z, 0, 1)` | additive Gaussian |
| Flow position | `pos + position_noise_m · (z₁, z₂)` | isotropic Gaussian, `> 0` required |
| Incident | reported once `start_s + detection_delay ≤ measured_at_s` | geometry exact |
| Population at risk | `round(N · exp(σ_N z))`, only after the incident is reported | log-normal |

- **Delay.** Everything comes from the single delivered snapshot
  (`measured_at_s = snapshot time ≤ t − measurement_delay_s`).
- **Missing data.** Each noisy scalar except position is independently `None` with
  probability `missing_probability`.
  Approximate flow positions are always present. Multiplicative errors have
  median factor 1 and mean exp(σ²/2) before rounding. Clipping also biases
  ratios near 0 and 1.
- **No direct fields for** demand, capacity, coverage radius, edge session limit
  and processing delay, exact flow positions or true population. Noise is not a privacy guarantee. Zero noise settings can reveal exact values and correlated measurements can reveal hidden quantities.
- **Common random numbers.** Each observation makes exactly
  `3 + 3·stations + 3·edges + 13·flows` calls to `random()`, in a fixed
  order (ids sorted), whatever the values are. The draw sequence depends
  only on scenario structure and epoch times, so all policies see the same
  noise realisations (tested with a mutation check). Normal variates use
  Box–Muller on `random()`, the only `random.Random` method whose output
  Python guarantees across versions.

## 4. Action executor (`network.executor`)

| Action | Effect | Rejected when |
|---|---|---|
| `PrioritizeFlow(f, p, d)` | hold `p` until `t + d`; repeating it replaces the hold (last request wins) | unknown flow |
| `ReleaseFlowPriority(f)` | remove the hold, reverting to the base priority | unknown flow, no active hold |
| `AssignEdgeServer(f, e)` | reserve a session on `e`; moving frees the old one; the same server again is accepted unchanged | unknown flow or server, server failed, flow not served now, server full |

Before the executor runs, the environment rejects actions naming entities
absent from the policy's observation (`unobserved_reference`). An edge
failure releases all reservations on that server (listed in the
`site_status_changed` payload). A reservation persists while its flow is
temporarily unserved; in that case ground truth shows no edge
(`NetworkState` invariant).

## 5. Exogenous inputs and fairness of comparison

- The scenario, the exogenous schedule (`simulation.exogenous`) and the
  observation-noise sequence are identical for every policy on a given
  seed. In schedule mode the schedule is deterministic; in stochastic mode
  (Phase 2B, section 9) it is drawn once per replication, before any
  episode, and the same realization drives every policy.
- No exogenous quantity draws random numbers inside the closed loop, so a
  policy cannot change external conditions through draw order.
- Tests check that site events and observation position noise are
  identical across all three baselines, and that NoOp ground truth is
  independent of the seed.

## 6. Trace contract (`network.trace`)

Events use core `SimulationEvent` (core schema version 1, unchanged).
Payloads follow **payload version 1**, carried as `payload_version` in
every payload and validated by `validate_payload`. The keys per kind are
listed in the module docstring.

**Incompatible core changes proposed, not implemented** (each would bump
core `SCHEMA_VERSION`, so they need approval):
1. **`EventKind.ACTION_EXPIRED`.** Expiry is currently recorded as
   `action_applied` with `origin: "expiry"` and a `ReleaseFlowPriority`
   action.
2. **`EventKind.STATE_SAMPLED`.** No longer needed: Phase 1D records
   ground truth in a separately versioned artifact (`ground_truth.jsonl`,
   see [experiment_protocol.md](experiment_protocol.md)), so the core
   schema stays at version 1.
3. **An observable coverage-quality field** on `Observation`, needed for
   full V1 rule parity (see §7). Its definition must be checked against
   CAMARA first.

`flow_started` and `flow_ended` are unused in payload version 1.
`trace_fingerprint` is the SHA-256 of the canonical event texts joined by
newlines; the same seed and inputs give the same fingerprint (tested).

## 7. Policies

- **NoOp:** never acts.
- **StaticPriority:** a fixed class-to-priority map, re-requested every
  epoch with `hold_s` (configuration, not learned). It ignores measurements.
- **RuleBasedV1** has two separate stages:
  1. **Legacy intent plan.** `policies.legacy_v1` holds V1's four
     thresholds (latency > 20 ms, congestion > 60 %, coverage < 70 %,
     civilians > 500) in V1's order with V1's de-duplication. Parity is
     tested against V1's own code, which the test extracts from the
     preserved `app.py` and executes: a 1,080-point boundary grid plus
     5,000 random slider samples.
  2. **Executable actions.** The mapping is partial:

| V1 input | V2 source |
|---|---|
| drone video latency | max observed latency over RESPONDER_VIDEO flows |
| congestion % | 100 × max observed station load (a utilization proxy) |
| coverage % | **not observable**, so the rule is never evaluated (`unevaluated`) |
| civilians | `estimated_population_at_risk` |

| V1 API | V2 action |
|---|---|
| Quality on Demand | `PrioritizeFlow(MISSION_CRITICAL, hold_s)` for video and voice flows (V1 payload `app.py:174`) |
| Edge Site Selection | `AssignEdgeServer` to the nearest non-failed edge from the serving station. Reachable only through the coverage rule, so it never triggers in 1C. |
| Connectivity Insights | none: informational, provided by the observation model |
| Device Location | none: informational |
| (V1 evacuation alerts) | **unsupported**: no alerting action exists |

  This is **not full operational parity with V1**. A missing input never
  defaults to true or false: its condition is listed as `unevaluated`.

## 8. Illustrative parameter set (demo and synthetic scenario)

| Parameter | Value | Status |
|---|---|---|
| `mean_packet_size_bits` | 12 000 (1 500 B) | illustrative (common Ethernet MTU) |
| `radio_access_delay_ms` | 10 | illustrative order of magnitude, not a 3GPP value |
| `buffer_delay_limit_ms` | 200 | illustrative |
| `remote_server_delay_ms` | 30 | illustrative |
| `degraded_capacity_factor` | 0.5 | illustrative |
| `measurement_delay_s` / `incident_detection_delay_s` | 30 / 60 | illustrative |
| noise σ (latency, throughput, population) | 0.10, 0.05, 0.20 | illustrative |
| ratio noise sd / position noise | 0.02 / 50 m | illustrative |
| `missing_probability` | 0.05 | illustrative |
| `decision_interval_s` / `hold_s` | 30 / 90 | illustrative |
| scenario (capacities, radii, demands, failure times) | see `SYNTHETIC_WILDFIRE_ASSUMPTIONS` | illustrative |

**A consequence worth noting:** with these values the uncongested latency
floor is 10 + 30 = 40 ms, above V1's 20 ms threshold, so RuleBasedV1
can behave much like static prioritization whenever video latency is available.
Missing, disconnected or sufficiently low noisy measurements can suppress
the trigger. The threshold is unchanged. Report trigger availability and
frequency alongside any future comparison. This follows from the illustrative
parameters and says nothing about V1 or real networks.

Run the demo with `uv run python -m firenet.experiments.demo --seed 0`.

## 9. Stochastic site failure and repair (Phase 2B)

Code: `simulation.failures` (model and generation), `simulation.realization`
(per-replication realization). **Every parameter is illustrative**
(`basis = "illustrative"` is required in the config); none is calibrated
against real infrastructure. The motivation for modelling grid power
separately from equipment is a verified finding that power loss, rather
than equipment damage, was the main wildfire risk to cellular service in
the study by Anderson, Barford & Barford (IMC 2020; see
[literature/source_register.md](literature/source_register.md)). That study
supplies **no parameter** used here.

### 9.1 Processes (per site, both optional)
1. **Equipment: an alternating renewal process.** Up times
   `U_i ~ Exp(mean MTTF)` and repair times `R_i ~ Exp(mean MTTR)`, all
   mutually independent. The site starts "as new" (up) at t = 0. Down
   intervals are `[S_i, S_i + R_i)` with `S_1 = U_1`,
   `S_{i+1} = S_i + R_i + U_{i+1}`. Equipment ages in calendar time,
   whatever the power state.
2. **Grid power: an alternating renewal process.** Grid-on times
   `~ Exp(mean M)` and interruption durations `X_j ~ Exp(mean D)`,
   starting with the grid on. A fixed battery autonomy `A ≥ 0` covers each
   interruption; the battery is **depleted** on `[T_j + A, T_j + X_j)` when
   `X_j > A`, and is assumed fully recharged when the grid returns.

The two processes are **independent** of each other, of the fire and of
every other site (assumptions, not findings).

### 9.2 Status rule (half-open intervals)
- `failed` while the equipment is under repair **or** the battery is
  depleted. These are competing causes: the site returns to service only
  when neither holds (a repair finished during depletion leaves the site
  failed until the grid returns, and vice versa).
- otherwise apply `battery_status` while the grid is interrupted (`degraded`
  models a power-saving mode, `operational` preserves the initial status);
- otherwise the site's initial status.

A change is emitted only when the status actually changes. Sites that
start failed, or that also have scripted changes, are rejected.

### 9.3 Time grid and horizon
Generated boundaries sum decimal representations of continuous draws before
rounding **up** to the 1 ms grid. Tick zero is reserved for the initial
state even if the first uniform is zero. An interval shorter than 1 ms
can span one tick. Equal rounded endpoints produce no change. A boundary
at exactly the horizon is kept (it precedes any coincident epoch, which
has zero weight); a later one is censored (`end_s = null` in the history).
Changes are ordered by time, then scripted in declaration order, then
generated by site kind and site id. Draws use inversion, `−mean·ln(1 − U)`, one `random()`
call per duration, so changing a mean rescales the same draw.

### 9.4 Random streams (common random numbers)
For process `p` in `equipment-failure`, `equipment-repair`,
`power-interruption`, `power-restoration` of a site:
`RandomStreams(derive_seed(replication_seed, "exogenous.<p>.<site_kind>")).stream(site_id)`.
Both names pass the core stream-name check (no `/`) and avoid the reserved
`replication/<i>` namespace. Each site and process owns its stream, so
adding a site or enabling another process never shifts a site's draws
(tested). The realization is generated before any episode, so no policy can
influence it.

### 9.5 Analytical identities
In continuous time the equipment down indicator is a two-state Markov chain with
rates `a = 1/MTTF`, `b = 1/MTTR`:
- long-run unavailability `MTTR / (MTTF + MTTR)`, and the time average
  over T has asymptotic variance `2ab / ((a + b)^3 T)` (**tested**, fixed
  seed, 4 SD);
- mean number of failures ≈ `T / (MTTF + MTTR)` for large T (**tested**);
- an interruption depletes the battery with probability `exp(−A/D)`
  (**tested**, binomial 4 SD);
- long-run fraction of time depleted `D·exp(−A/D) / (M + D)`, since
  `E[(X − A)⁺] = D·exp(−A/D)` (**tested**). For cycle
  length `C = grid-on + X`, reward `Y = (X − A)⁺` and fraction `q = E[Y]/E[C]`,
  the test uses four asymptotic standard deviations, each
  `sqrt(Var(Y − qC) / (T E[C]))`, plus one tick per interruption for rounding.
  By memorylessness, `E[Y²] = 2D E[Y]` and `Cov(Y,C) = (A + D) E[Y]`.

These limits describe continuous processes. Initial conditions, censoring
and tick rounding affect finite runs. With independent causes, long-run
site availability (including degraded service) is equipment availability
times `1 − q`. Epoch samples can miss brief outages entirely.

### 9.6 Limitations
Exponential (memoryless) times only; no ageing, no common-cause or
correlated failures; no repair-crew or access constraints; instant battery
recharge; no fire-dependent hazards (Phase 2C); no backhaul (Phase 2C). A
failed site is treated exactly like a scripted failure: its flows become
disconnected or attach to another live station, so blocked and disconnected
keep their Phase 1D meaning.
