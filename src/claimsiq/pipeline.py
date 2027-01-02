"""Orchestration: generate -> ingest -> validate -> marts -> models -> insights -> dashboard."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from . import brief, contracts, dashboard, generate, ingest, insights, models, quality, validation
from .config import DB_PATH, DOCS_DIR, GEN, RAW_DIR, REPORTS_DIR, GenConfig


def last_month(cfg: GenConfig) -> str:
    return str(pd.period_range(cfg.start_month, periods=cfg.n_months, freq="M")[-1])


def clean_nan(obj):
    """Recursively turn float NaN into None so the JSON is valid (browsers reject bare NaN)."""
    if isinstance(obj, float) and obj != obj:
        return None
    if isinstance(obj, dict):
        return {k: clean_nan(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [clean_nan(v) for v in obj]
    return obj


def build_results(cfg: GenConfig = GEN, raw_dir: Path = RAW_DIR, db_path: Path = DB_PATH):
    data = generate.generate(cfg)
    ingest.write_raw(data, raw_dir)
    contract_report = contracts.enforce(raw_dir)   # structural or row-rate breach stops the run before any ETL
    end = last_month(cfg)
    as_of = (pd.Period(end, freq="M").end_time).strftime("%Y-%m-%d")
    con = ingest.run_etl(raw_dir, db_path, cfg.start_month, end, as_of)
    try:
        dq = quality.quality_report(con, cfg.data_cutoff)
        quality.enforce(dq)
    except Exception:
        con.close()
        raise
    dq["injected_defects"] = data["defects"]
    dq["data_cutoff"] = cfg.data_cutoff
    dq["pending_claims"] = int(con.execute("SELECT SUM(is_pending) FROM fact_claim").fetchone()[0])
    dq["not_submitted_at_cutoff"] = data["not_submitted_at_cutoff"]

    dfeat = models.denial_features(con)
    denial = models.train_denial_model(dfeat)
    high = models.train_high_cost_model(con, feature_months=max(6, cfg.n_months - 8), label_months=6)
    fc = models.forecast_pmpm(con, horizon=2)       # two months, so no forecast month passes the data cut-off
    valid = validation.build(dfeat, denial["scored"], high["eval"])
    recs = insights.build_recommendations(con, denial, high)
    kpis = insights.headline_kpis(con)

    monthly = ingest.table(con, "mart_monthly_plan")
    monthly["month"] = pd.to_datetime(monthly["month"]).dt.strftime("%Y-%m")
    cat = con.execute("SELECT service_month AS month, plan, category, COUNT(*) AS claims, SUM(paid_amount) AS paid "
                      "FROM fact_claim GROUP BY 1, 2, 3 ORDER BY 1, 2, 3").df()
    cat["month"] = pd.to_datetime(cat["month"]).dt.strftime("%Y-%m")
    reasons = con.execute("SELECT plan, denial_reason, SUM(claims) AS claims, SUM(billed) AS billed FROM mart_denials "
                          "GROUP BY 1, 2 ORDER BY 1, 2").df()
    prov = ingest.table(con, "mart_provider")
    results = {
        "data_cutoff": cfg.data_cutoff, "synthetic": True, "config": cfg.__dict__, "kpis": kpis,
        "quality": dq, "contracts": contract_report, "forecast": fc, "denial_model": denial["metrics"], "validation": valid, "denial_worklist": denial["worklist"],
        "high_cost_model": high["metrics"], "outreach": high["outreach"], "recommendations": recs,
        "monthly": monthly.round(2).to_dict("records"), "category": cat.round(2).to_dict("records"),
        "denial_reasons": reasons.round(2).to_dict("records"),
        "filing_alerts": insights.filing_alert_table(con),
        "prior_auth": insights.prior_auth_gap(con),
        "provider_screen": insights.provider_denial_screen(con),
        "out_of_network": insights.out_of_network_use(con),
        "turnaround": insights.claim_turnaround(con),
        "risk_adjusted_plans": insights.risk_adjusted_plans(con, seed=cfg.seed),
        "providers": prov.round(4).where(prov.notna(), None).to_dict("records"),
    }
    return clean_nan(results), con


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the ClaimsIQ pipeline end to end")
    ap.add_argument("--members", type=int, default=GEN.n_members)
    ap.add_argument("--seed", type=int, default=GEN.seed)
    ap.add_argument("--out", type=Path, default=DOCS_DIR / "index.html")
    args = ap.parse_args(argv)
    cfg = GenConfig(n_members=args.members, seed=args.seed)
    results, con = build_results(cfg)
    con.close()
    REPORTS_DIR.mkdir(exist_ok=True)
    (REPORTS_DIR / "results.json").write_text(json.dumps(results, indent=1, default=str))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(dashboard.render(results))
    (args.out.parent / "product_brief.md").write_text(brief.render(results))
    q = results["quality"]
    print(f"claims: {results['kpis']['claims']:,} clean of {q['raw_rows']:,} raw "
          f"({q['rejected_rows']} rejected); data-quality gates passed: {q['all_passed']}")
    print(f"denial model AUC {results['denial_model']['model']['auc']}, "
          f"high-cost lift {results['high_cost_model']['lift_top_decile']}x, "
          f"PMPM forecast backtest MAPE {results['forecast']['backtest_mape']:.1%}")
    print(f"wrote {args.out} and reports/results.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
