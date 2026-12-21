# Research Questions and Hypotheses

> **Every item below is a hypothesis. None has been validated.** The V1
> prototype's numbers (for example "latency falls from 48 to 18 ms after
> QoD") are illustrative values typed into the code, not results, and must
> not be cited as evidence.

## Evidence levels

Each claim carries exactly one status, and only a reviewed change with
linked evidence may move it up a level.

| Level | Meaning | Evidence required |
|---|---|---|
| `E0` hypothesis | Stated, untested | (none) |
| `E1` supported in simulation | Holds in FireNet simulation | Committed config and seeds, ≥ 30 independent replications, confidence intervals, a named baseline, the git SHA |
| `E2` robust in simulation | E1 plus sensitivity analysis | A parameter sweep and an ablation; holds across scenarios |
| `E3` validated on a sandbox | Reproduced against a real CAMARA sandbox or testbed | Logs, API versions, environment description |
| `E4` validated in the field | Reproduced on an operational or field-trial network | Ethics and operator approval, data statement |

## Research questions

### RQ1: Network-aware closed-loop control
Under wildfire-induced degradation (site loss, traffic surge, backhaul
failure), does a closed-loop policy using QoD and edge selection improve
mission-critical communication compared with taking no action and with
static prioritisation?

- **H1:** a network-aware policy cuts the p95 end-to-end latency of
  first-responder flows and raises their delivery ratio, and the difference
  is statistically significant.
- Planned metrics: p50/p95/p99 latency per traffic class, delivery ratio,
  time to recovery after a degradation event.
- Planned baselines: `NoOp`, `StaticPriority`, `RuleBasedV1`.

### RQ2: Priority trade-offs
How does prioritising first-responder traffic affect civilian alert delivery
and best-effort fairness?

- **H2:** a measurable Pareto frontier exists between responder QoS and
  civilian alert latency and delivery, and naive strict-priority policies
  push civilian alert latency past acceptable bounds.
- Planned metrics: alert delivery ratio and latency, Jain's fairness index,
  the QoS of the responder class.

### RQ3: Agents mediated by MCP
What do LLM agents that reach CAMARA tools through MCP cost, in decision
latency, API-call overhead and unsafe or invalid actions, and what do they
gain in decision quality, compared with rule-based and optimisation
baselines?

- **H3:** agents match rule baselines in nominal scenarios, can beat them in
  novel compound scenarios, and add decision latency and safety risk that
  need guardrails.
- Planned metrics: decision latency, tool calls per decision, the rate of
  invalid or unsafe actions, task KPIs from RQ1.

### RQ4: Robustness to imperfect information and APIs
How sensitive are policies to stale or noisy observations, API failures,
rate limits and response latency?

- **H4:** policy performance degrades gracefully with observation delay up
  to a threshold, beyond which closed-loop control does worse than static
  prioritisation.

### RQ5: Sufficiency of the CAMARA APIs (qualitative)
Do the current CAMARA APIs cover what emergency operations need, and where
are the gaps (for example group or area QoD, public warning, priority
access)?

- **H5:** the current APIs are mostly per-device and leave gaps for
  area-based and group emergency actions.
- Method: map scenario needs onto API capabilities, using spec versions
  pinned in the analysis.

## Status register

| ID | Hypothesis | Status | Evidence |
|---|---|---|---|
| H1 | Closed-loop QoD and edge selection beat static policies | `E0` | (none) |
| H2 | A responder-vs-civilian Pareto frontier exists | `E0` | (none) |
| H3 | MCP agents: parity at a cost in overhead and safety | `E0` | (none) |
| H4 | Graceful degradation up to a staleness threshold | `E0` | (none) |
| H5 | CAMARA gaps for area and group emergency actions | `E0` | (none) |

## Literature review plan

- **Protocol:** PRISMA-style. Record search strings, databases, dates,
  inclusion and exclusion criteria, and an extraction template (scenario,
  metrics, simulator, baselines, reproducibility artefacts).
- **Storage:** `docs/literature/` (to be created) holding `references.bib`
  and one extraction record per included work. Every identifier must be
  checked against its primary source before it is cited.
- **Areas:**
  1. Public-safety and mission-critical communications (3GPP MCPTT, MCData
     and MCVideo; QoS and 5QI).
  2. Network exposure APIs: the CAMARA API specifications (QoD, Device
     Location, Connectivity Insights, edge discovery), GSMA Open Gateway,
     3GPP NEF.
  3. Edge computing for latency-critical offload (ETSI MEC, 3GPP edge
     enablement).
  4. Closed-loop, intent-based and zero-touch network automation (O-RAN
     RIC, ETSI ZSM).
  5. UAV-assisted and rapidly deployable networks for disasters.
  6. Wildfire spread models usable for scenario generation.
  7. LLM agents for network operations, tool-use safety, and the MCP
     specification.
  8. Methodology for reproducible network simulation (ns-3 / 5G-LENA,
     Simu5G, SimPy; replication and confidence intervals).
