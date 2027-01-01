"""Render docs/product_brief.md from the pipeline results.

Every number in the brief comes from `results`, so it cannot drift from the
dashboard. Text around the numbers is fixed. All figures are synthetic and the
dollar amounts are hypothetical review scenarios, not forecasts or commitments.
"""
from __future__ import annotations


def _usd(x: float) -> str:
    return f"${x:,.0f}"


def render(results: dict) -> str:
    k, dm, hc, f, v = (results[n] for n in ("kpis", "denial_model", "high_cost_model", "forecast", "validation"))
    q = results["quality"]
    recs = sorted(results["recommendations"], key=lambda r: r["rank"])
    dci = v["denial_auc"]["model_ci"]
    hdiff = v["high_cost"]["top_decile_lift"]
    ro = f["rolling_origin_1m"]
    rows = "\n".join(
        f"| {r['rank']} | {r['title']} | {r['owner']} | {r['effort']} | "
        f"{_usd(r['annual_impact_usd']) if r['annual_impact_usd'] else 'not sized'} |" for r in recs)
    return f"""# ClaimsIQ product brief

Synthetic data only. Figures below are generated from `reports/results.json` (seed {results['config']['seed']}), so they match the dashboard. Dollar figures are hypothetical review scenarios with stated assumptions, not forecasts or commitments.

## Problem
Health plan operations teams spend effort on denials, out-of-network spend and a small group of high-cost members, but usually see these in separate reports. In this synthetic plan ({results['config']['n_members']:,} members, {k['months']} months, {k['claims']:,} clean claims) the denial rate is {k['denial_rate']:.1%} and denied billed charges are {_usd(k['denied_billed'])}. Billed charges are not collectible dollars. Evidence: the Denials and Cost tabs of the live dashboard. A real plan would need its own data to confirm any of this.

The data is cut off at {results['config']['data_cutoff']}: {results['quality']['pending_claims']:,} claims were still pending then and are left out of denial rates, and {results['quality']['not_submitted_at_cutoff']:,} services not yet submitted are not in the extract.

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
- Data trust: {sum(g['passed'] for g in q['gates'])} of {len(q['gates'])} quality gates pass; {q['rejected_rows']:,} of {q['raw_rows']:,} raw rows rejected ({q['reject_rate']:.2%}).
- Model usefulness (denial): ROC AUC {dm['model']['auc']:.3f} (95% interval {dci[0]:.3f} to {dci[1]:.3f}) vs {dm['rule_baseline']['auc']:.3f} for a three-rule baseline.
- Model usefulness (high cost): top-decile lift {hc['lift_top_decile']:.2f}x vs {hc['lift_top_decile_baseline']:.2f}x for ranking by prior spend. The difference interval is {hdiff['diff_ci'][0]:+.2f} to {hdiff['diff_ci'][1]:+.2f}, which includes zero, so the two are not distinguishable here.
- Forecast: 3-month PMPM MAPE {f['backtest_mape']:.1%} vs {f['backtest_mape_seasonal_naive']:.1%} for a seasonal-naive baseline; rolling one-month-ahead over {ro['origins']} origins {ro['mape_model']:.1%} vs {ro['mape_seasonal_naive']:.1%}. The winner depends on the window. The original residual-only 80% band held the next month in {ro['band_inside']} of {ro['origins']} of those origins ({ro['band_coverage']:.0%} against 80% nominal), so a band from the in-sample residual spread is too narrow. The published band now uses the larger of that spread and the one-month-ahead RMSE ({ro['in_sample_sd']:.2f} vs {ro['one_step_rmse']:.2f} PMPM dollars), and it is calibrated on the same origins, so its coverage there ({ro['widened_band_inside_same_origins']} of {ro['origins']}) is not a fresh test; ten origins is a small check.
- Guardrails (must not get worse): any subgroup error gap should be reviewed, never read as proof of fairness; no recommendation blocks care or claims automatically.

## Scope
**In this release:** ingestion with six reject rules, a DuckDB star schema, data contracts on the raw files, quality gates, a denial model and worklist, a high-cost member model, a PMPM forecast, subgroup diagnostics, an input-drift panel, per-claim model-sensitivity reasons, and {len(recs)} ranked review scenarios.
**Not now:** real data connectors, member-level clinical decisions, automated claim blocking or payment changes, causal claims about why denials happen, and any use on real patients.

## Ranked review scenarios (from the Recommendations tab)
| Rank | Scenario | Owner | Effort | Hypothetical annual impact |
|---|---|---|---|---|
{rows}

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
- How much history does the forecast need before the seasonal term is trustworthy ({k['months']} months is short)?
"""
