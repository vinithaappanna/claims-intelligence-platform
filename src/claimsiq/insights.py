"""Turn metrics into ranked, quantified recommendations.

Each recommendation carries its evidence, the assumptions behind the dollar estimate
(see config.Assumptions) and a suggested owner. Annualized figures scale the observed
window to 12 months. These are planning estimates on synthetic data, not forecasts of savings.
"""
from __future__ import annotations

import duckdb

from .config import ASSUME, Assumptions


def _window_months(con: duckdb.DuckDBPyConnection) -> int:
    return int(con.execute("SELECT COUNT(DISTINCT service_month) FROM fact_claim").fetchone()[0])


def headline_kpis(con: duckdb.DuckDBPyConnection) -> dict:
    r = con.execute("""
        SELECT COUNT(*), SUM(billed_amount), SUM(allowed_amount), SUM(paid_amount), AVG(is_denied),
               SUM(CASE WHEN is_denied = 1 THEN billed_amount ELSE 0 END), COUNT(DISTINCT member_id)
        FROM fact_claim""").fetchone()
    mm = con.execute("SELECT COUNT(*) FROM member_months").fetchone()[0]
    last = con.execute("SELECT MAX(month) FROM mart_monthly_plan").fetchone()[0]

    def pmpm(lo_back: int, hi_back: int) -> float | None:
        """Paid per member-month over months [last - lo_back, last - hi_back] (inclusive, in months)."""
        r = con.execute("SELECT SUM(paid) / NULLIF(SUM(member_months), 0), COUNT(DISTINCT month) FROM mart_monthly_plan "
                        "WHERE month BETWEEN ? - INTERVAL (?) MONTH AND ? - INTERVAL (?) MONTH",
                        [last, lo_back, last, hi_back]).fetchone()
        return r[0] if r[1] == lo_back - hi_back + 1 else None

    cur, prior = pmpm(5, 0), pmpm(17, 12)       # trailing 6 months vs the same 6 months a year earlier
    return {"claims": int(r[0]), "billed": round(r[1], 2), "allowed": round(r[2], 2), "paid": round(r[3], 2),
            "denial_rate": round(r[4], 4), "denied_billed": round(r[5], 2), "members_with_claims": int(r[6]),
            "member_months": int(mm), "pmpm_trailing_6m": round(cur, 2),
            "pmpm_yoy_pct": round((cur / prior - 1) * 100, 1) if prior and cur else None,
            "latest_month": str(last)[:7], "months": _window_months(con)}


def build_recommendations(con: duckdb.DuckDBPyConnection, denial_model: dict, high_cost: dict,
                          a: Assumptions = ASSUME) -> list[dict]:
    months = _window_months(con)
    ann = a.annualize_months / months
    recs: list[dict] = []

    den = {r[0]: (r[1], r[2]) for r in con.execute(
        "SELECT denial_reason, COUNT(*), SUM(billed_amount) FROM fact_claim WHERE is_denied = 1 GROUP BY 1").fetchall()}
    total_denied = sum(v[1] for v in den.values())

    pa_n, pa_d = den.get("Missing prior authorization", (0, 0.0))
    if pa_d:
        recs.append({
            "id": "pa-precheck", "title": "Add a pre-submission prior-authorization check",
            "finding": f"Missing prior authorization is {pa_d / total_denied:.0%} of denied billed dollars "
                       f"(${pa_d:,.0f} across {pa_n:,} claims) while accounting for only {pa_n / sum(v[0] for v in den.values()):.0%} of denials by count.",
            "annual_impact_usd": round(pa_d * ann * a.pa_denial_overturn_rate, 0),
            "assumption": f"{a.pa_denial_overturn_rate:.0%} of these denials prevented by an eligibility/PA check before submission",
            "action": "Block submission of PA-required procedures (MRI, CT, surgery, infusion) without an authorization number.",
            "owner": "Revenue cycle", "effort": "Low", "evidence": "Denials tab: denied dollars by reason"})

    late_n, late_d = den.get("Timely filing exceeded", (0, 0.0))
    if late_d:
        recs.append({
            "id": "timely-filing", "title": "Alert on claims approaching the filing deadline",
            "finding": f"{late_n:,} claims (${late_d:,.0f} billed) were denied for timely filing; submit lag over 90 days is the trigger.",
            "annual_impact_usd": round(late_d * ann * a.timely_filing_prevent_rate, 0),
            "assumption": f"{a.timely_filing_prevent_rate:.0%} preventable with day-60 submission alerts",
            "action": "Daily aging report on unsubmitted encounters, escalate at day 60.",
            "owner": "Provider relations", "effort": "Low", "evidence": "Denials tab; provider late-submit share"})

    oon = con.execute("SELECT SUM(allowed_amount), COUNT(*) FROM fact_claim WHERE in_network = 0 AND is_denied = 0").fetchone()
    tot_allowed = con.execute("SELECT SUM(allowed_amount) FROM fact_claim WHERE is_denied = 0").fetchone()[0]
    if oon[0]:
        save = oon[0] * ann * a.oon_steer_share * a.oon_discount
        recs.append({
            "id": "oon-steering", "title": "Steer routine out-of-network care to in-network providers",
            "finding": f"Out-of-network claims are {oon[0] / tot_allowed:.1%} of paid-claim allowed dollars (${oon[0]:,.0f}), "
                       "at a higher unit price, and are the largest single denial cause by count.",
            "annual_impact_usd": round(save, 0),
            "assumption": f"{a.oon_steer_share:.0%} of that spend is steerable and in-network allowed amounts are {a.oon_discount:.0%} lower",
            "action": "Surface in-network alternatives at referral time for PPO and HDHP members.",
            "owner": "Network management", "effort": "Medium", "evidence": "Cost tab; denials by network status"})

    ed = con.execute("SELECT COUNT(*), SUM(allowed_amount) FROM fact_claim WHERE procedure_code = '99283' AND is_denied = 0").fetchone()
    if ed[0]:
        save = ed[1] * ann * a.ed_lowacuity_redirect * a.ed_savings_per_visit_pct
        recs.append({
            "id": "ed-redirect", "title": "Redirect low-acuity emergency visits to primary or urgent care",
            "finding": f"{ed[0]:,} moderate-severity ED visits cost ${ed[1]:,.0f} allowed in the window.",
            "annual_impact_usd": round(save, 0),
            "assumption": f"{a.ed_lowacuity_redirect:.0%} redirectable, saving {a.ed_savings_per_visit_pct:.0%} of the ED allowed amount",
            "action": "Nurse line and same-day appointment access for members with two or more ED visits.",
            "owner": "Care management", "effort": "Medium", "evidence": "Cost tab: ED visits per 1,000"})

    prov = con.execute("""SELECT provider_id, specialty, claims, billed_to_allowed, high_severity_share, billed_ratio_z, allowed
                          FROM (SELECT p.*, f.allowed_sum AS allowed FROM mart_provider p
                                JOIN (SELECT provider_id, SUM(allowed_amount) AS allowed_sum FROM fact_claim GROUP BY 1) f USING (provider_id))
                          WHERE billed_ratio_z >= 2.0 ORDER BY billed_ratio_z DESC""").fetchall()
    if prov:
        med = con.execute("SELECT specialty, MEDIAN(billed_to_allowed) FROM mart_provider GROUP BY 1").fetchall()
        med = dict(med)
        excess = sum(max(0.0, (r[3] - med[r[1]]) / r[3]) * r[6] for r in prov)   # billed above peer ratio, share of allowed
        recs.append({
            "id": "provider-review", "title": "Review billing patterns at statistical outlier providers",
            "finding": f"{len(prov)} providers bill at least 2 standard deviations above their specialty peers "
                       f"(highest: {prov[0][0]}, {prov[0][3]:.2f}x billed-to-allowed vs peer median {med[prov[0][1]]:.2f}x).",
            "annual_impact_usd": round(excess * ann * 0.5, 0),
            "assumption": "50% of the allowed amount above the peer billing ratio is recoverable through coding review (illustrative)",
            "action": "Prepayment coding review for flagged providers; outlier is a screen, not a finding of fault.",
            "owner": "Payment integrity", "effort": "Medium", "evidence": "Providers tab: billed-to-allowed outliers"})

    spend_share = high_cost["metrics"]["spend_share_top_decile"]
    top_spend = con.execute("SELECT SUM(paid_amount) FROM fact_claim").fetchone()[0]
    recs.append({
        "id": "care-management", "title": "Target care management at predicted high-cost members",
        "finding": f"The model's top decile of members holds {spend_share:.0%} of next-window spend "
                   f"(lift {high_cost['metrics']['lift_top_decile']:.1f}x at the top decile; prior-spend ranking gets "
                   f"{high_cost['metrics']['spend_share_top_decile_baseline']:.0%}).",
        "annual_impact_usd": round(top_spend * ann * spend_share * a.outreach_avoidable_pct, 0),
        "assumption": f"{a.outreach_avoidable_pct:.0%} of targeted members' spend avoidable via outreach; applied to the top decile's share of total paid spend",
        "action": "Enroll the highest-risk members in nurse-led case management and medication adherence outreach.",
        "owner": "Care management", "effort": "High", "evidence": "Members tab: capture curve and outreach list"})

    m = denial_model["metrics"]["model"]
    recs.append({
        "id": "denial-worklist", "title": "Work the highest denial-risk claims before they are submitted",
        "finding": f"The denial model's top 10% of claims by risk contains {m['denied_dollars_captured_top10pct']:.0%} of denied billed dollars "
                   f"(AUC {m['auc']:.2f} on the most recent months; a three-rule baseline reaches {denial_model['metrics']['rule_baseline']['auc']:.2f}).",
        "annual_impact_usd": 0.0,
        "assumption": "Impact is already counted in the prior-authorization and timely-filing items; this is the delivery mechanism, not extra savings",
        "action": "Score claims at submission and route the top decile to a coder for pre-check.",
        "owner": "Revenue cycle", "effort": "Medium", "evidence": "Models tab: calibration and importance"})

    recs.sort(key=lambda r: -r["annual_impact_usd"])
    for i, r in enumerate(recs, 1):
        r["rank"] = i
    return recs
