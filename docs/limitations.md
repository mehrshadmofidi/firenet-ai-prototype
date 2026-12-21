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

## V2, current state (Phase 1B)

- **Only the domain model exists.** `firenet.core` defines and validates
  data. There is still no simulation engine, network model, observation
  model, policy, CAMARA adapter, MCP server, metric or dashboard. The
  repository makes no research claims.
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
- **Event payload schemas are free-form JSON** until the simulator fixes
  them per `EventKind` (Phase 1C).
- **RNG reproducibility** is bit-exact only for a matching Python 3.12
  interpreter and environment; Python guarantees only `random()` across versions.
- **Leakage guards are structural.** They prevent ground truth from
  reaching a policy *through types*. They cannot stop the network
  environment from building an observation that copies ground truth too
  faithfully; that is the observation model's responsibility (Phase 1C).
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
