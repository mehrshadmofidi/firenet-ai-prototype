# Metrics (Phase 1D, metrics version 1)

Every metric is **computed from simulation output**: ground-truth samples
(`ground_truth.jsonl`) and the event trace (`trace.jsonl`). None is typed in.
Metrics describe the **simulation model** under its illustrative,
uncalibrated assumptions ([simulation_model.md](simulation_model.md)). They
are not measurements of real networks.

Code: `firenet.metrics` (`samples`, `definitions`, `episode`, `statistics`).
Hand-calculated fixtures: `tests/test_metrics.py`, `tests/test_statistics.py`.

## 1. Time base and weighting

The network model is quasi-static: it is evaluated at decision epochs
`t_k = kΔ`, and its state **holds until the next epoch** (sample-and-hold).
Sample `k` is therefore valid on `[t_k, t_{k+1})`. The last sample's
interval ends at the scenario horizon `T`:

- if `t_K = T` (the horizon is a multiple of Δ), the last sample is
  **terminal**: its weight is 0, it is recorded in the artifact, and it
  contributes to no time-weighted metric;
- if `t_K < T`, the last interval `[t_K, T)` is **partial** and counts with
  weight `T − t_K`.

Weights `w_k` are kept in **integer milliseconds**, so sums of time are
exact and quantile boundaries are not moved by rounding. `Σ_k w_k = T`
(tested). A site change between epochs appears in ground truth at the next
epoch; metrics inherit this epoch resolution.

## 2. Notation and service classes

For a scope (all flows, or one traffic class), `F` is the set of **active**
flows: flows with demand `d_f > 0`. Demand is constant within an episode.
Zero-demand flows are counted (`zero_demand_flows`) and **excluded from
every other flow metric**.

In each interval, flow `f` has carried throughput `x_fk`, modeled latency
`l_fk` (only when served) and a service class `s_fk` recorded by the
network model (`NetworkSnapshot.flow_service`):

| Class | Meaning |
|---|---|
| `served` | attached and allocated capacity, or attached with zero demand |
| `blocked` | inside the coverage disc of a non-failed station, positive demand, but allocated zero capacity (starved by priority or by zero remaining capacity) |
| `disconnected` | no non-failed station covers the flow |

A blocked flow and a disconnected flow are both "unserved" in
`NetworkState`. The classification keeps the two apart.

Active flow-time: `A = |F| · T`. Served flow-time:
`S = Σ_k w_k |{f ∈ F : s_fk = served}|`.

## 3. Missing values

A metric whose denominator is zero is **missing**: `null` in JSON, an empty
`value` with a `missing_reason` in `metrics.csv`. A missing value is
**never replaced by zero**, and replication statistics exclude it and
count it in `n_missing`. A genuine zero, such as the throughput of a scope
whose flows have no demand, is reported as `0`.

## 4. Survivorship bias

Latency is defined only while a flow is served, so latency metrics are
**conditional on service**. A policy that starves or disconnects flows can
show a *lower* conditional latency. Conditional latency metrics are
therefore always reported together with `service_availability`,
`starvation_ratio`, `disconnection_ratio`, `delivery_ratio` and
`sla_violation_ratio`, whose denominators include unserved flow-time, and
with their own denominator `served_flow_time_s`.

## 5. Flow metrics (scope `traffic_class`; scope id `all` or a class value)

Rows appear for `all` and for each traffic class present in the scenario.

| Metric | Unit | Formula | Missing when |
|---|---|---|---|
| `active_flows` | flows | `\|F\|` | never |
| `zero_demand_flows` | flows | flows in scope with `d_f = 0` | never |
| `offered_load_mbps` | Mbps | `Σ_f d_f` (time average of constant demand) | never |
| `throughput_mbps` | Mbps | `Σ_k w_k Σ_f x_fk / T` | never |
| `delivery_ratio` | 1 | `Σ_k w_k Σ_f x_fk / (T Σ_f d_f)` (fluid) | no offered volume |
| `loss_ratio` | 1 | `1 − delivery_ratio` (fluid overflow approximation; includes unserved traffic) | no offered volume |
| `service_availability` | 1 | `S / A` | `\|F\| = 0` |
| `connectivity_availability` | 1 | (served + blocked flow-time) / `A` | `\|F\| = 0` |
| `starvation_ratio` | 1 | blocked flow-time / `A` | `\|F\| = 0` |
| `disconnection_ratio` | 1 | disconnected flow-time / `A` | `\|F\| = 0` |
| `starved_flows` | flows | active flows blocked in at least one positive-weight interval | never |
| `served_flow_time_s` | s | `S` | never |
| `mean_latency_ms` | ms | `Σ_k Σ_{f served} w_k l_fk / S` | `S = 0` |
| `p50_latency_ms`, `p95_latency_ms`, `p99_latency_ms` | ms | weighted quantile, see below | `S = 0` |
| `sla_violation_ratio` | 1 | flow-time that is unserved **or** has `l_fk > budget_f`, divided by `A` | `\|F\| = 0` |
| `latency_budget_exceedance_ratio` | 1 | served flow-time with `l_fk > budget_f`, divided by `S` | `S = 0` |
| `jain_fairness_index` | 1 | Jain's index of per-flow delivery ratios, see below | `\|F\| = 0`, or every `r_f = 0` |
| `priority_override_ratio` | 1 | flow-time with effective priority ≠ base (scenario) priority, divided by `A` | `\|F\| = 0` |

`service_availability + starvation_ratio + disconnection_ratio = 1`.

**Latency quantiles: time-weighted empirical quantiles of *modeled*
latency.** Each served active flow-interval `(f, k)` contributes the value
`l_fk` with weight `w_k`. The level-`p` quantile is the **lower** weighted
quantile `min{v : W(v) ≥ p · S}`, where `W(v)` is the weight of values
`≤ v`. There is no interpolation, and comparisons are exact (integer weights,
rational `p`). These are quantiles of the model's per-flow **mean** latency
estimates (the M/M/1 sojourn formula) over flow-time. They are **not
packet-level percentiles**: the model has no per-packet delay distribution.

**SLA.** The only service-level target in the model is each flow's
`latency_budget_ms`. An unserved active flow cannot meet it, so it counts as
a violation. Loss has no target. It is reported separately as `loss_ratio`.

**Fairness.** The per-flow delivery ratio is
`r_f = Σ_k w_k x_fk / (d_f T) ∈ [0, 1]`, and Jain's index is
`J = (Σ_f r_f)² / (|F| Σ_f r_f²) ∈ [1/|F|, 1]` (Jain, Chiu and Hawe, "A
Quantitative Measure of Fairness and Discrimination for Resource
Allocation in Shared Computer Systems", [DEC Research Report TR-301, September 1984](https://arxiv.org/abs/cs/9809099)). Normalising by demand compares flows of
different sizes on their *share of demand served*. `J = 1` means every
flow received the same share of its demand; it says nothing about
priority-weighted fairness.

**Priority override** uses ground truth: a hold that requests the base
priority itself is not counted, and a hold is visible from the epoch after
it was applied.

## 6. Site metrics

| Scope | Metric | Unit | Formula | Missing when |
|---|---|---|---|---|
| `station` | `mean_utilization` | 1 | `Σ w_k u_k / Σ w_k` over intervals where the station is not failed; `u_k` = carried / effective capacity | failed for the whole horizon |
| `station` | `failed_time_ratio` | 1 | failed time / `T` | never |
| `edge_server` | `mean_utilization` | 1 | as above, with `u_k` = reserved sessions / `max_sessions` | failed for the whole horizon |
| `edge_server` | `failed_time_ratio` | 1 | failed time / `T` | never |

## 7. Decision and action metrics (from the trace, payload version 1)

| Scope | Metric | Unit | Definition | Missing when |
|---|---|---|---|---|
| `episode` | `decisions` | count | `observation_emitted` events | never |
| `episode` | `actions_requested` | count | `action_requested` events | never |
| `episode` | `actions_applied` | count | `action_applied` with origin `policy` | never |
| `episode` | `actions_rejected` | count | `action_rejected` events | never |
| `episode` | `holds_expired` | count | `action_applied` with origin `expiry` | never |
| `episode` | `rejection_rate` | 1 | `actions_rejected / actions_requested` | no actions requested |
| `action_type` | `actions_requested`, `actions_applied`, `actions_rejected` | count | the same, per action class (`PrioritizeFlow`, `ReleaseFlowPriority`, `AssignEdgeServer`) | never |

## 8. Replication statistics (`firenet.metrics.statistics`)

- **Unit of analysis:** the replication. Each episode (one policy on one
  replication seed) is reduced to one value per metric. Epochs and flows
  within an episode are correlated and are **never** treated as independent
  observations.
- **Descriptive statistics:** `n` (defined values), `n_missing`, mean,
  sample standard deviation `s` (divisor `n − 1`), standard error `s/√n`,
  minimum and maximum.
- **Interval:** `mean ± t_{(1+c)/2, n−1} · s/√n`, the two-sided Student-t
  interval at confidence `c` (config `run.confidence_level`).
  - *Assumptions:* replication values are independent and identically
    distributed (distinct seed inputs use SHA-256 derivation, which alone does
    not establish statistical independence), and their mean is approximately normal; for small `n` the
    values themselves should be roughly normal. Neither assumption is tested
    automatically.
  - *Computation:* the t quantile is computed with the standard library,
    by bisection on the t CDF via the regularized incomplete beta function.
    It is checked against closed forms for 1 and 2 degrees of freedom and
    against the normal limit and [NIST critical values](https://www.itl.nist.gov/div898/handbook/eda/section3/eda3672.htm).
    The implementation inverts central probability or the upper tail
    directly to avoid subtractive cancellation.
- **Insufficient samples:** with `n = 0` there is no statistic, and with
  `n = 1` there is a mean but no dispersion or interval. Both cases carry a
  `note`. With zero sample variance the interval is degenerate (zero width),
  and the `note` says so: the model output did not vary across seeds,
  which is not certainty about anything real.
- **Paired comparisons:** all policies in a replication share the seed
  (common random numbers). For each policy other than the reference, the
  per-replication difference `policy − reference` is formed, and the same
  interval is applied to the differences. Pairs with a missing value on
  either side are excluded and counted. This estimates a difference
  conditional on both values being defined. Selection may depend on the
  policies, so report missing counts and reasons alongside comparisons.
  Quantiles describe served flow-time only. A difference of per-episode
  quantiles is not a quantile of pooled samples.
- **No significance tests and no superiority claims.** No p-values are
  computed. An interval is descriptive output of the model, and the evidence
  levels in [research_questions.md](research_questions.md) are unchanged.
