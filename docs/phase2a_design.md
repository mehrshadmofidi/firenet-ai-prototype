# Phase 2A: Scientific Model Design and Fidelity Plan (approved)

Status: **design approved**, with the scope adjustments listed in §1. This
records the Phase 2A design report; it contains design only. Equations and
values marked **[S✓]** or **[L✓]** were read in the source named in
[literature/source_register.md](literature/source_register.md). Everything
else is a proposal, and every parameter is illustrative until a phase
supplies verified evidence. Simulation outputs describe the model, not real
networks.

## 1. Approval and scope adjustments

- Phase 1D completed at `58769dd`; GitHub Actions run 50855954031 on that
  commit passed.
- **2B** implements pre-generated exogenous realizations and stochastic
  site failure/repair with optional power interruption and battery
  autonomy. Core `SCHEMA_VERSION` stays 1; only versioned config and
  artifact extensions are used.
- **2C** owns fire-dependent hazards and physical backhaul.
- **2D** owns dynamic-demand metric denominators, session lifecycle and
  mobility.
- Blocked and disconnected keep their Phase 1D meaning. The proposal to
  classify zero effective capacity (power or backhaul) as disconnected is
  **not adopted**; it needs a separate decision when backhaul arrives (2C).
- Primary sources marked `TODO(verify)` are fetched before their models
  are used.

## 2. Tags

| Tag | Meaning |
|---|---|
| [S✓] | Standard: equation or value read in the primary PDF (version given in the register) |
| [L✓] | Peer-reviewed or agency source: record confirmed; the item was read in the source named |
| [L~] | Record confirmed, item **not** read: `TODO(verify)` |
| [I] | Illustrative assumption without empirical basis, labelled in configs and outputs |

## 3. Audit of the Phase 1D simulator

| Aspect | Phase 1D model | Gap |
|---|---|---|
| Coverage | Disc of fixed radius, nearest live station | No path loss, shadowing, LOS/NLOS, interference or SINR |
| Capacity | Fixed `C`, `C·f_deg` if degraded, 0 if failed | No link adaptation, no user-dependent spectral efficiency |
| Failures | Deterministic scripted schedule | No stochastic failure or recovery, no fire coupling (2B, 2C) |
| Backhaul | Not modelled | No transport cuts or rerouting delay (2C) |
| Demand | Constant; fixed flow set | No sessions, surges or phases (2D) |
| Mobility | Static positions | No responder movement, evacuation or handover (2D) |
| Wildfire | Static circle from `start_s` | No spread (2C) |
| Randomness | Observation noise only | Replications of measurement-blind policies identical (addressed by 2B for failures) |

## 4. Common random numbers

Each replication's exogenous realization (fire, failures, backhaul,
sessions, trajectories, shadowing) is generated **before** the closed loop
from the configuration and the replication seed, with one stream per
process and entity, so that policies can change only allocation, priority
and edge assignment. Event times use inversion of one uniform per duration
(or of the cumulative hazard), so parameter changes rescale the same draws.
Policies therefore cannot influence exogenous processes; endogenous
recovery (for example deploying portable cells) is out of scope and would
need a new design. 2B implements this for failures; stream names are
`exogenous.<process>.<site_kind>` with the site id as the inner stream
(simulation_model.md §9.4).

## 5. Model designs

### 5.1 Wildfire progression (2C)
- **A. Expanding ellipse** [I]: head distance `R·(t − t_ign)`,
  length-to-breadth ratio `LB`, major axis along the wind. Elliptical shape
  after Anderson (1983) [L~]; the wind–LB relation is `TODO(verify)`.
- **B. Stochastic cellular automaton** (Alexandridis et al. 2008), as
  restated in Russo et al. 2014 [L✓]: states no fuel / unburned / burning /
  burned; a burning cell ignites each unburned 8-neighbour with
  `p_burn = p0 (1 + p_veg)(1 + p_den) p_w p_s`,
  `p_w = exp(c1 V) · exp(V c2 (cos θ − 1))`, `p_s = exp(a θ_s)`,
  `θ_s = atan((E1 − E2)/l)` (`l√2` diagonally). Values `p0 = 0.58`,
  `a = 0.078`, `c1 = 0.045`, `c2 = 0.131`; `p_den` −0.4/0/0.3 and `p_veg`
  −0.3/0/0.4, calibrated for the 1990 Spetses fire and **transferred, not
  calibrated**, for FireNet. The unit of `V` and the step duration are
  `TODO(verify)` against the 2008 paper; until then the step is [I].
  Output: an arrival-time grid.
- **C. Physics-based spread** (Rothermel 1972; FARSITE, Finney 1998) [L~]:
  not implemented; optional import of externally produced arrival-time
  rasters, checked by hash.

### 5.2 Site failure and recovery (2B, fire coupling in 2C)
Power loss as the dominant wildfire risk to cellular service (Anderson,
Barford & Barford, IMC 2020) [L✓] motivates separate equipment and power
processes. FCC DIRS reports [L✓ as data sources] give county-level shares of
sites out of service and could serve as a coarse pattern-level comparison;
a site outage is not a service outage. 2B implements the alternating
renewal model of simulation_model.md §9 with exponential times [I]. 2C adds
fire damage at arrival time with probability `p_dmg` [I] and a
fire-proximity hazard for grid outages
`λ_g(t) = λ_0 + λ_f exp(−d_front(t)/ℓ)` [I], with repair possible only after
access is restored [I]. Backup-power regulations are `TODO(verify)` and are
not used as values.

### 5.3 Backhaul (2C)
`C_eff,i(t) = min(f_status,i(t) · C_i, B_i(t))`; a fibre or aerial link
fails when the fire's arrival-time grid covers any cell on its path, then a
repair draw [I]; rerouting adds delay [I]. Smoke effects on microwave links
are excluded (no verified source).

### 5.4 Dynamic demand (2D)
Per class, a non-homogeneous Poisson session process `λ_c(t)` generated by
thinning (Lewis & Shedler 1979 [L~]), exponential or lognormal holding
times and per-session rates [I], mapped onto a fixed pool of flow slots so
that `TrafficFlow` keeps its schema. Class budgets may be informed by
TS 23.501 Table 5.7.4-1 [S✓] (for example 5QI 65: 75 ms PDB, 10⁻²; 5QI 67:
100 ms, 10⁻³; 5QI 69: 60 ms, 10⁻⁶; 5QI 70: 200 ms, 10⁻⁶; NOTE 7: subtract
10 ms CN PDB for Mission Critical services). The PDB is a per-packet bound
(98 % of packets for GBR flows not exceeding GFBR, §5.7.3.4), while FireNet
compares modelled mean latency; the class–5QI mapping is [I]. No verified
emergency traffic data was found.

### 5.5 Mobility (2D)
Responders: area-based disaster mobility after Aschenbruck,
Gerhards-Padilla & Martini (2009) [L✓ record; DOI `TODO(verify)`] with
illustrative zones and speeds. Civilians: evacuation with a departure delay
[I]. Optional Gauss–Markov velocity (Liang & Haas 1999) [L~, equation form
`TODO(verify)`]. Random waypoint only with stationary initialisation (Yoon,
Liu & Noble 2003 [L✓]: average speed decays without it).

### 5.6 Radio coverage (2E)
TR 38.901 V19.5.0 RMa path loss [S✓] (Table 7.4.1-1, `f_c` in GHz,
distances in m):
`PL1 = 20 log10(40π d3D f_c/3) + min(0.03h^1.72, 10) log10(d3D) − min(0.044h^1.72, 14.77) + 0.002 log10(h) d3D`;
`PL2 = PL1(d_BP) + 40 log10(d3D/d_BP)`; `d_BP = 2π h_BS h_UT f_c / c` with
`f_c` in Hz (NOTE 5); NLOS `max(PL_LOS, PL'_NLOS)` with
`PL'_NLOS = 161.04 − 7.1 log10(W) + 7.5 log10(h) − (24.37 − 3.7(h/h_BS)²) log10(h_BS) + (43.42 − 3.1 log10(h_BS))(log10(d3D) − 3) + 20 log10(f_c) − (3.2(log10(11.75 h_UT))² − 4.97)`.
Shadow fading σ 4 / 6 / 8 dB; defaults h_BS 35 m, h_UT 1.5 m, W 20 m,
h 5 m; RMa valid for 0.5 < f_c < 30 GHz (NOTE 2). LOS probability
`1` for d ≤ 10 m, else `exp(−(d − 10)/1000)` (Table 7.4.2-1). Shadowing
correlation `exp(−Δx/d_corr)` (Gudmundson 1991 [L✓ record]) with `d_corr`
37 m LOS / 120 m NLOS (Table 7.5-6 Part-2). Spectral efficiency by the
attenuated, truncated Shannon bound of TR 36.942 V15.0.0 Annex A.1 [S✓]:
DL α = 0.6, SINR_min = −10 dB, Thr_max = 4.4 bps/Hz (UL 0.4, −10 dB,
2.0 bps/Hz) for an E-UTRA baseline (1:2 antennas, Typical Urban, link
adaptation, HARQ), i.e. a **transfer** for other systems. Allocation moves
to the resource domain (`Σ φ_f ≤ 1`). The disc model remains selectable.

## 6. Schema and contract impact

| Contract | Dynamic support | Change | When |
|---|---|---|---|
| `NetworkState` / `TrafficFlow` | demand and position are per snapshot | none with flow slots | 2D |
| Backhaul, observable fire perimeter, signal-quality observation | no | core `SCHEMA_VERSION` 2 with read-v1/write-v2 migration, each needing approval | 2C/2E |
| `ExogenousSchedule` | site changes, one per config | per-replication realization | **2B (done)** |
| Artifacts | — | `exogenous.jsonl`, manifest version 2, version-aware verify | **2B (done)** |
| `metrics.check_episode` | constant demand, fixed topology | relax to fixed ids and classes; METRICS_VERSION 2 with active flow-time denominators | 2D |
| Config | version 1 | version 2 with per-process sections | **2B (failures)**, later phases extend |

Regression gate for every migration: version 1 inputs keep verifying, and
static-model configurations reproduce Phase 1D metric values.

## 7. SimPy and ns-3 / 5G-LENA

SimPy with analytic models remains the experimental engine (fast, many
replications, native CRN and policy loop). ns-3 (Riley & Henderson 2010)
with 5G-LENA (Patriciello et al. 2019) [L✓] is proposed as an **offline
validation track** designed in 2E: static reference snapshots with the same
positions, sites, demands and 38.901 settings, compared with the analytic
model to calibrate the spectral-efficiency mapping and latency terms and
report model error. No in-loop co-simulation. Implementation needs a C++
toolchain outside uv, and 5G-LENA's GPLv2 licence interacts with the
pending licence decision; both need approval.

## 8. Milestones

| Phase | Scope | Key tests |
|---|---|---|
| 2B | Exogenous realization framework, config v2, artifact v2, stochastic failure/repair | analytical timing, stream isolation, matched realizations, replay, Phase 1D compatibility |
| 2C | Ellipse and CA fire, fire-driven damage and power hazards, backhaul | CA limits, monotone arrival times, path cuts |
| 2D | NHPP sessions on flow slots, metrics version 2, mobility | Poisson counts, thinning, Gauss–Markov limits, stationarity |
| 2E | 38.901 RMa, SINR, Shannon mapping, resource allocation, precision-based replication counts, sensitivity analysis, 5G-LENA validation plan | path-loss checkpoints, d_BP continuity, NLOS ≥ LOS, SE endpoints, `Σφ ≤ 1` |

Validation order: verification tests, face validity, cross-model checks,
pattern-level comparison with aggregated outage data, 5G-LENA reference
comparison, sensitivity analysis over every [I] parameter. Only after these
may an evidence level in [research_questions.md](research_questions.md) be
raised.
