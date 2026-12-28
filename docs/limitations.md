# Known Limitations

## V1 academic prototype (`app.py`, preserved unchanged)

V1 is a proof-of-concept demonstrator. Its own README already states that
its metrics, events and API responses are simulated and that its decision
engine is rule-based. The Phase 0 audit recorded these specific limitations:

| Area | Limitation | Location |
|---|---|---|
| KPIs | The initial network state is hardcoded with no units or definitions ("coverage %" and "reliability %" are undefined), and it is duplicated in two places | `app.py:81-92`, `app.py:115-126` |
| KPIs | Post-action values (latency 18 → 15 ms, reliability 99.1 → 99.9 %, coverage 86 %) are assigned, not computed | `app.py:166-204` |
| KPIs | The "network improvement over time" chart uses fixed values that contradict the scenario (After QoD: 28 ms / 58 % / 96.7 % in the chart, 18 ms / 42 % / 99.1 % in the scenario) | `app.py:431-436` |
| KPIs | The target "< 20 ms" is passed as the `st.metric` delta, so it is drawn as an improvement arrow | `app.py:427-428` |
| KPIs | Alerts sent equals civilians at risk, which assumes 100 % delivery | `app.py:194` |
| Decisions | Four fixed threshold rules are labelled "AI" | `app.py:352-363` |
| Decisions | No closed loop: "Apply AI Decision" writes the inputs back and the actions have no effect | `app.py:389-399` |
| Decisions | The civilians rule promises evacuation alerts but maps to Device Location | `app.py:361-363` |
| APIs | API calls are log entries only; their payloads do not follow CAMARA schemas | `app.py:102-108`, `147-187` |
| APIs | There is no MCP implementation | (whole file) |
| Method | Deterministic, scripted single run with no seeds, replications or statistics; `random` is imported but unused | `app.py:5` |
| Engineering | UI, state and logic share one file; `time.sleep` blocks the UI; nothing can run headless | `app.py:128-221` |
| Engineering | `unsafe_allow_html` with interpolated state becomes an injection risk once external data is rendered | `app.py:288-306`, `415-421` |
| Engineering | Unpinned dependencies; `use_container_width` is deprecated in recent Streamlit | `requirements.txt`, `app.py:442` |

These limitations are documented, not fixed: V1 is kept as the historical
record of the original contribution.

## V2, current state (Phase 2B)

- **The simulation is illustrative, not calibrated.** All parameters and the
  synthetic scenario are stated assumptions (`docs/simulation_model.md` §8).
  Outputs describe the model only, and the repository makes no research
  claims. The only experiment configurations are three-replication smoke
  tests, far below the `E1` evidence requirements.
- **Metrics inherit the model's resolution and scope.**
  - Metrics are sampled at decision epochs and held between them, so a
    change between epochs counts from the next epoch.
  - Latency quantiles are time-weighted quantiles of *modeled mean*
    latency, not packet-level percentiles.
  - The SLA covers latency budgets only.
  - Jain's index is computed over demand-normalized delivery and ignores
    priority.
  - Priority override is measured from ground truth and does not count
    holds that request the base priority.
- **Exogenous randomness is limited to site failure and repair (Phase 2B).**
  In schedule mode (every version 1 config) a seed still changes only the
  observation noise, so policies that ignore measurements (NoOp,
  StaticPriority) produce identical ground truth on every seed and their
  intervals have zero width (flagged in `summary.json`). In stochastic mode
  the failure/repair realization also varies by replication. Fire, demand,
  mobility and backhaul remain deterministic (Phases 2C to 2E).
- **The failure model is illustrative.** Exponential up, repair, grid-on
  and interruption times; independent equipment and power processes,
  independent sites, no fire dependence, no ageing, no common-cause
  failures, no repair-crew or access constraints, a fixed battery autonomy
  recharged instantly; boundaries rounded up to 1 ms. Its parameters are
  not failure statistics of real sites (`docs/simulation_model.md` §9).
- **Statistical assumptions are not checked.** Student-t intervals assume
  independent, approximately normal replication values; normality is not
  tested, and small samples make the intervals fragile. No multiple-
  comparison adjustment is made, because no tests are performed.
- **Bit-identical artifacts** are guaranteed only in the same environment.
  libm functions (`lgamma`) can differ across platforms in the last bits.
- **Remote CI remains untested.** The workflow pins checkout and setup-uv
  to verified commits and requests uv 0.13.7. The hosted runner image and
  Python 3.12 patch release can still change.
- **Simplified physics.**
  - Disc coverage without path loss, interference or handover.
  - A fluid, quasi-static model evaluated only at decision epochs.
  - The M/M/1 preemptive-priority formula assumes Poisson arrivals and
    exponential packet sizes.
  - Loss is a fluid overflow approximation; buffer overflow below
    saturation and transport-protocol reactions are ignored.
  - Edge capacity is counted in sessions.
  - A blocked flow and an out-of-coverage flow both appear as "unserved".
- **Timing granularity.** Actions reach ground truth at the next epoch
  (no actuation-delay model), and priority holds expire at epoch
  granularity.
- **Exogenous inputs are scripted.** Site status changes come from a fixed
  schedule; there is no fire-spread model or stochastic failure process, and
  demand is constant.
- **RuleBasedV1 is not full V1 parity.** Coverage is unobservable, so the
  coverage rule and V1's Edge Site Selection never trigger; V1's evacuation
  alerts have no V2 action; information intents map to no action. Under the
  illustrative parameters the latency floor (40 ms) is above V1's 20 ms
  threshold, so QoD can fire frequently when latency is observed. Missing values and noise can suppress it.
- **Trace limitations.** Hold expiry is encoded as `action_applied` with
  origin `expiry`. Ground truth is written to a separate artifact
  (`ground_truth.jsonl`), not to the event trace, so `trace.jsonl` alone
  cannot reproduce the metrics.
- **Provenance is partial for dirty trees.** The manifest hashes
  `git diff HEAD` but only counts untracked files, so a run from a tree with
  untracked source files cannot be reconstructed from the manifest alone.
- **The domain model encodes modelling choices that are not yet validated.**
  - Flat local geometry and a circular incident zone.
  - An internal four-level `Priority` scale that is not mapped to 3GPP
    ARP or 5QI.
  - Single-station service per flow (no multi-connectivity or handover
    state).
  - Edge capacity counted in sessions, not compute.
  - The fields an observation exposes are a hypothesis about what network
    exposure APIs provide, TODO(verify) against CAMARA in Phase 3.
- **Flow loss and throughput are separate inputs.** No traffic or measurement
  model yet links loss to demand and delivered throughput. The validator
  checks bounds and service consistency, not physical calibration.
- **Coverage is not enforced.** A flow may be served by a station whose
  disc does not cover it; coverage belongs to the radio model.
- **RNG reproducibility** is bit-exact only for a matching Python 3.12
  interpreter and environment; Python guarantees only `random()` across versions.
- **Leakage guards are structural plus model-level.** Types keep ground
  truth from reaching policies. The observation model adds delay, noise and
  missingness, and omits hidden fields. Flow positions are perturbed but always available. Exact infrastructure and detected incident geometry are assumed public. However, the observation's *content* (which quantities an operator
  could obtain) remains a hypothesis to verify against CAMARA (Phase 3).
- **Only the default development environment has been tested.** The
  optional dashboard dependencies are locked but were not installed.
- **No license.** Ownership and permission must be confirmed first.
- **The layering rules are enforced statically only.** Dynamic imports
  (`importlib`) are not detected.

## Planned scope limits (by design)

- Simulation results are evidence about the model, not about real networks.
  Claims about real networks need sandbox or field validation (see the
  evidence levels in `research_questions.md`).
- Real CAMARA endpoints and live data are optional, opt-in adapters. Tests
  never touch the network.
- FireNet does not model or issue real public warnings, and must not be used
  for operational emergency decisions.
