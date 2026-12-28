# Source Register

Sources are kept in three separate lists: **verified** (the cited item was
read in the source), **unverified** (the bibliographic record is known but
the item to be used was not read: `TODO(verify)`), and **illustrative
assumptions** (no source). Checked during Phase 2A (December 2026). A
source moves to the verified list only after its item is read in the
primary document, and must do so **before** its model is used in a later
phase. Nothing here is a research result.

## 1. Verified

| Source | Identifier | What was verified | Used in |
|---|---|---|---|
| 3GPP TR 38.901 V19.5.0 (2026-09), Study on channel model for frequencies from 0.5 to 100 GHz | 3GPP FTP, `38901-j50.pdf` | Table 7.4.1-1 RMa LOS/NLOS path loss, NOTES 2, 5, 6; Table 7.4.2-1 RMa LOS probability; Table 7.5-6 Part-2 RMa SF correlation distance (37 m LOS, 120 m NLOS) | 2E design |
| ETSI TR 136 942 V15.0.0 (2018-07) = 3GPP TR 36.942 v15.0.0 | ETSI deliver PDF | Annex A.1 attenuated, truncated Shannon bound and Table A.1 (DL 0.6 / −10 dB / 4.4 bps/Hz; UL 0.4 / −10 dB / 2.0 bps/Hz) and its stated baseline assumptions | 2E design |
| ETSI TS 123 501 V19.9.0 (2026-10) = 3GPP TS 23.501 v19.9.0 | ETSI deliver PDF | Table 5.7.4-1 (5QI 1–4, 65, 66, 67, 69, 70 and others), NOTES 4, 7, 13; §5.7.3.4 PDB definition (98 % of packets) | 2D design |
| Russo, Russo, Vakalis, Siettos, Chem. Eng. Trans. 36 (2014) 253–258 | DOI 10.3303/CET1436043 | Restatement of the Alexandridis et al. CA model: states, rules, `p_burn`, `p_w`, `p_s` and Table 1 parameter values, attributed to Alexandridis et al. 2008/2011 (Spetses) | 2C design |
| Anderson, Barford, Barford, "Five Alarms", IMC 2020, pp. 162–175 | DOI 10.1145/3419394.3423663 | Record and abstract-level finding: power outage, not equipment damage, was the primary risk to cellular service in their 2019 California analysis | motivation of the 2B power process (no parameter) |
| FCC DIRS reports, October 2019 California (e.g. DA 19-1122, DA 19-1073) | docs.fcc.gov | Existence and nature: county-level percentages of cell sites out of service; FCC caveat that site outage ≠ service outage | possible 2C pattern comparison |
| Yoon, Liu, Noble, "Random waypoint considered harmful", INFOCOM 2003, pp. 1312–1321 | DOI 10.1109/INFCOM.2003.1208967 | Record and finding: average speed decays, no steady state | 2D design |
| Patriciello, Lagen, Bojovic, Giupponi, "An E2E simulator for 5G NR networks", SIMPAT 96 (2019) 101933 | DOI 10.1016/j.simpat.2019.101933; arXiv 1911.05534 | Record and abstract: ns-3 NR extension, calibrated per 3GPP procedures, GPLv2 | 2E validation design |
| Riley, Henderson, "The ns-3 network simulator", in Modeling and Tools for Network Simulation, Springer 2010, pp. 15–34 | DOI 10.1007/978-3-642-12331-3_2 | Record | 2E validation design |
| Gudmundson, "Correlation model for shadow fading in mobile radio systems", Electronics Letters 27(23) (1991) 2145–2146 | DOI 10.1049/el:19911328 | Record and the exponential autocorrelation form as described in citing work | 2E design |

## 2. Unverified (`TODO(verify)` before use)

| Source | What must be read before use | Phase |
|---|---|---|
| Alexandridis, Vakalis, Siettos, Bafas, Applied Mathematics and Computation 204 (2008) 191–201 | Original equations, unit of wind speed `V`, mapping of a CA step to physical time, cell size | 2C |
| Anderson (1983), USDA Forest Service Research Paper INT-305 | Length-to-breadth ratio as a function of wind speed | 2C |
| Rothermel (1972), USDA Forest Service Research Paper INT-115 | Only if physics-based spread is ever implemented (currently trace import only) | 2C |
| Finney (1998, revised 2004), FARSITE, RMRS-RP-4 | As above | 2C |
| Lewis, Shedler (1979), thinning for non-homogeneous Poisson processes | Citation details and the algorithm statement | 2D |
| Liang, Haas, INFOCOM 1999, pp. 1377–1384 | Gauss–Markov velocity equation form | 2D |
| Aschenbruck, Gerhards-Padilla, Martini, Performance Evaluation 66(12) (2009) 773–790 | DOI (10.1016/j.peva.2009.07.009 reported) and model details | 2D |
| Backup-power regulations for wireless facilities (for example in California) | Rule, jurisdiction and required duration | 2C |
| ns-3 random-number and run mechanisms | Seeding and run-number semantics | 2E |
| Simu5G (OMNeT++) | Whether it is a suitable alternative | 2E |
| Morris (1991) screening method | Citation and method statement | 2E |
| Numerical Recipes (incomplete beta continued fraction), Jain et al. DEC-TR-301 (1984) | Already marked in metrics.md | — |
| Renewal-reward / two-state Markov availability results used in simulation_model.md §9.5 | A textbook citation; the identities are derived in the document and tested | 2B |

## 3. Illustrative assumptions (no source)

- **Phase 2B failure model:** exponential up, repair, grid-on and
  interruption times; their means; the battery autonomy and the
  battery-mode status; independence of equipment, power, fire and sites;
  start "as new"; instant battery recharge. Every value in
  `configs/synthetic_wildfire_failures_smoke.toml` is a round number chosen
  so that events occur within the smoke horizon.
- **Everything in simulation_model.md §8** and the synthetic scenario.
- **Planned [I] parameters** of Phases 2C to 2E, listed in
  [phase2a_design.md](../phase2a_design.md) §5: fire rates and ignition,
  damage probabilities and hazards, backhaul topology and degradation,
  traffic rates, surges and holding times, class–5QI mapping, mobility
  zones and speeds, transmit power, gains, noise figure, bandwidth and
  carrier, the decision-epoch length.
