# ClaimsIQ product brief

Synthetic data only. Figures below are generated from `reports/results.json` (seed 20261129), so they match the dashboard. Dollar figures are hypothetical review scenarios with stated assumptions, not forecasts or commitments.

## Problem
Health plan operations teams spend effort on denials, out-of-network spend and a small group of high-cost members, but usually see these in separate reports. In this synthetic plan (6,000 members, 22 months, 133,047 clean claims) the denial rate is 7.3% and denied billed charges are $9,718,669. Billed charges are not collectible dollars. Evidence: the Denials and Cost tabs of the live dashboard. A real plan would need its own data to confirm any of this.

The data is cut off at 2026-12-31: 102 claims were still pending then and are left out of denial rates, and 380 services not yet submitted are not in the extract.

## Users and jobs
| User | Job they are trying to get done | Dashboard area |
|---|---|---|
| Revenue-cycle analyst | Find which denials are preventable before submission | Denials, Models, Recommendations |
| Payment-integrity reviewer | Check provider billing outliers without assuming fault | Providers |
| Care-management lead | Plan voluntary outreach for members likely to be high cost | Members and risk |
| Data owner | Trust the numbers before anyone acts on them | Data quality |

## Product goal (hypothetical)
Give the operations team one ranked, evidence-linked list of review scenarios, backed by data-quality gates that pass before any number is shown. Target for a pilot: every recommendation links to its evidence tab, states its assumptions and caveat, and can be reproduced from one command.

## Success metrics
- Data trust: 12 of 12 quality gates pass; 798 of 133,845 raw rows rejected (0.60%).
- Model usefulness (denial): ROC AUC 0.740 (95% interval 0.726 to 0.757) vs 0.663 for a three-rule baseline.
- Model usefulness (high cost): top-decile lift 3.22x vs 3.22x for ranking by prior spend. The difference interval is -1.02 to +0.95, which includes zero, so the two are not distinguishable here.
- Forecast: 3-month PMPM MAPE 12.6% vs 6.8% for a seasonal-naive baseline; rolling one-month-ahead over 10 origins 8.0% vs 12.8%. The winner depends on the window. The original residual-only 80% band held the next month in 5 of 10 of those origins (50% against 80% nominal), so a band from the in-sample residual spread is too narrow. The published band now uses the larger of that spread and the one-month-ahead RMSE (12.09 vs 17.17 PMPM dollars), and it is calibrated on the same origins, so its coverage there (7 of 10) is not a fresh test; ten origins is a small check.
- Guardrails (must not get worse): any subgroup error gap should be reviewed, never read as proof of fairness; no recommendation blocks care or claims automatically.

## Scope
**In this release:** ingestion with six reject rules, a DuckDB star schema, data contracts on the raw files, quality gates, a denial model and worklist, a high-cost member model, a PMPM forecast, subgroup diagnostics, an input-drift panel, per-claim model-sensitivity reasons, and 7 ranked review scenarios.
**Not now:** real data connectors, member-level clinical decisions, automated claim blocking or payment changes, causal claims about why denials happen, and any use on real patients.

## Ranked review scenarios (from the Recommendations tab)
| Rank | Scenario | Owner | Effort | Hypothetical annual impact |
|---|---|---|---|---|
| 1 | Review prior-authorization status before claims are submitted | Revenue cycle | Low | $477,085 |
| 2 | Review out-of-network use and in-network alternatives | Network management | Medium | $307,268 |
| 3 | Plan voluntary care-management outreach for predicted high-cost members | Care management | High | $239,480 |
| 4 | Review billing patterns at statistical-outlier providers | Payment integrity | Medium | $69,721 |
| 5 | Monitor encounters approaching the filing deadline | Provider relations | Low | $68,697 |
| 6 | Plan access support for non-emergency ED use | Care management | Medium | $31,129 |
| 7 | Route the highest denial-risk claims to a pre-submission review | Revenue cycle | Medium | not sized |

## Risks
| Risk type | What could go wrong | How we find out |
|---|---|---|
| Value | Model gains over simple baselines are small (see high-cost interval) | Keep baselines on the dashboard; report intervals |
| Usability | Analysts over-read a subgroup gap | Label tables as diagnostics; show claim counts and low-volume flags |
| Feasibility | Real data has different defects than the generator injects | Run the quality gates on a real extract before any model work |
| Business viability | Scenario dollars are read as savings | Convert billed to allowed terms, state assumptions, say "scenario" everywhere |

## Open questions
- Which of the ranked scenarios would a real revenue-cycle team pilot first, given its own denial mix?
- What error gap between plans or age bands would trigger a model review?
- How much history does the forecast need before the seasonal term is trustworthy (22 months is short)?
