"""Turn metrics into ranked, quantified recommendations.

Each recommendation carries its evidence, the assumptions behind the dollar estimate
(see config.Assumptions) and a suggested owner. Annualized figures scale the observed
window to 12 months. These are planning estimates on synthetic data, not forecasts of savings.
"""
from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from . import validation
from .config import ASSUME, Assumptions
from .validation import AGE_BINS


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


def filing_alert_table(con: duckdb.DuckDBPyConnection, limit_days: int = 90,
                       alert_days: tuple[int, ...] = (30, 45, 60, 75)) -> dict:
    """For each candidate alert day: how many claims were still unsubmitted then, and how many of
    those went on to pass the filing limit (submit lag over `limit_days`), per plan and overall.

    Looks back over submitted claims only. Encounters never submitted are not in the data, so
    the share that goes late is likely understated. It sizes an alert queue; it does not show that
    an alert would get a claim filed."""
    months = con.execute("SELECT COUNT(DISTINCT service_month) FROM fact_claim").fetchone()[0]
    rows = []
    plans = [r[0] for r in con.execute("SELECT DISTINCT plan FROM fact_claim ORDER BY 1").fetchall()]
    for plan in ["All plans", *plans]:
        under_n = con.execute(
            "SELECT COUNT(*) FROM fact_claim WHERE submit_lag_days <= ? AND denial_reason = 'Timely filing exceeded' "
            "AND (? = 'All plans' OR plan = ?)", [limit_days, plan, plan]).fetchone()[0]
        for day in alert_days:
            open_n, late_n, denied_n = con.execute(
                "SELECT COUNT(*) FILTER (WHERE submit_lag_days > ?), "
                "COUNT(*) FILTER (WHERE submit_lag_days > ?), "
                "COUNT(*) FILTER (WHERE submit_lag_days > ? AND denial_reason = 'Timely filing exceeded') "
                "FROM fact_claim WHERE ? = 'All plans' OR plan = ?",
                [day, limit_days, limit_days, plan, plan]).fetchone()
            rows.append({"plan": plan, "alert_day": day, "open_claims": open_n,
                         "open_per_service_month": round(open_n / months, 1) if months else None,
                         "late_claims": late_n, "late_share": late_n / open_n if open_n else None,
                         "timely_filing_denials": denied_n, "denials_at_or_under_limit": under_n})
    return {"limit_days": limit_days, "service_months": months, "rows": rows}


def prior_auth_gap(con: duckdb.DuckDBPyConnection) -> list[dict]:
    """Claims that required prior authorization, split by service category: how
    many had none recorded, and the denial rate with and without it, each with a
    95% Wilson interval. One set of rows per plan plus all plans. The synthetic
    generator builds missing authorization in as a cause of denial, so the gap
    between the two rates shows the workflow, not a finding about any payer.
    Claims are treated as independent."""
    groups = con.execute(
        "SELECT plan, category, prior_auth_obtained, COUNT(*), SUM(is_denied), "
        "SUM(CASE WHEN is_denied = 1 THEN billed_amount ELSE 0 END) FROM fact_claim "
        "WHERE prior_auth_required = 1 AND is_pending = 0 GROUP BY 1, 2, 3 ORDER BY 1, 2, 3").fetchall()
    cells: dict[tuple, list] = {}
    for plan, category, obtained, n, denied, billed in groups:
        for name in (plan, "All plans"):
            cell = cells.setdefault((name, category), [0, 0, 0.0, 0, 0])   # missing n, denied, billed; obtained n, denied
            if obtained:
                cell[3] += int(n)
                cell[4] += int(denied)
            else:
                cell[0] += int(n)
                cell[1] += int(denied)
                cell[2] += float(billed)
    out = []
    for (plan, category), (mn, md, mb, on, od) in sorted(cells.items()):
        out.append({"plan": plan, "category": category, "required": mn + on, "missing": mn,
                    "missing_share": mn / (mn + on),
                    "denial_rate_missing": md / mn if mn else None,
                    "interval_missing": validation.wilson_interval(md, mn),
                    "denial_rate_obtained": od / on if on else None,
                    "interval_obtained": validation.wilson_interval(od, on),
                    "denied_billed_missing": round(mb, 2)})
    return out


def out_of_network_use(con: duckdb.DuckDBPyConnection) -> list[dict]:
    """Out-of-network claims by service category, for each plan and all plans:
    share of claims, share of allowed dollars, mean allowed per claim in and out
    of network, and denial rate in and out. The synthetic generator pays more
    per unit out of network and makes out-of-network status a cause of denial,
    so those gaps are by construction. Mean allowed is not adjusted for which
    procedures were done."""
    groups = con.execute("SELECT plan, category, in_network, COUNT(*), SUM(allowed_amount), SUM(is_denied) "
                         "FROM fact_claim WHERE is_pending = 0 GROUP BY 1, 2, 3 ORDER BY 1, 2, 3").fetchall()
    cells: dict[tuple, list] = {}
    for plan, category, in_network, n, allowed, denied in groups:
        for name in (plan, "All plans"):
            cell = cells.setdefault((name, category), [[0, 0.0, 0], [0, 0.0, 0]])   # [out, in]: claims, allowed, denied
            side = cell[1 if in_network else 0]
            side[0] += int(n)
            side[1] += float(allowed or 0)
            side[2] += int(denied or 0)
    out = []
    for (plan, category), ((on, oa, od), (inn, ia, idn)) in sorted(cells.items()):
        out.append({"plan": plan, "category": category, "claims": on + inn, "oon_claims": on,
                    "oon_claim_share": on / (on + inn),
                    "oon_allowed_share": oa / (oa + ia) if oa + ia else None,
                    "oon_mean_allowed": round(oa / on, 2) if on else None,
                    "in_mean_allowed": round(ia / inn, 2) if inn else None,
                    "oon_denial_rate": od / on if on else None,
                    "in_denial_rate": idn / inn if inn else None})
    return out


def claim_turnaround(con: duckdb.DuckDBPyConnection) -> dict:
    """Days from service to submission and from submission to decision, by
    service category, for each plan and all plans. Covers decided claims only.
    Claims still pending at the data cut-off are counted but not timed, and
    slow ones are the likeliest to be pending, so decision times for recent
    months lean short. The synthetic generator draws decision time without
    regard to plan or category, so those gaps are chance."""
    sql = ("SELECT {plan} AS plan, category, COUNT(*), MEDIAN(submit_lag_days), "
           "MEDIAN(DATE_DIFF('day', submit_date, adjudication_date)), "
           "QUANTILE_CONT(DATE_DIFF('day', submit_date, adjudication_date), 0.9), "
           "AVG((DATE_DIFF('day', submit_date, adjudication_date) > 30)::INTEGER) "
           "FROM fact_claim WHERE adjudication_date IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2")
    rows = [{"plan": plan, "category": category, "claims": int(n), "median_submit_days": float(submit),
             "median_decision_days": float(median), "p90_decision_days": float(p90), "over_30_share": float(late)}
            for query in (sql.format(plan="'All plans'"), sql.format(plan="plan"))
            for plan, category, n, submit, median, p90, late in con.execute(query).fetchall()]
    last_service, last_decision = con.execute("SELECT MAX(service_date), MAX(adjudication_date) FROM fact_claim").fetchone()
    return {"rows": rows, "last_service_date": str(last_service) if last_service else None,
            "last_decision_date": str(last_decision) if last_decision else None,
            "pending": {plan: int(n) for plan, n in con.execute(
                "SELECT 'All plans', SUM(is_pending) FROM fact_claim UNION ALL "
                "SELECT plan, SUM(is_pending) FROM fact_claim GROUP BY 1").fetchall()}}


def risk_adjusted_plans(con: duckdb.DuckDBPyConnection, months: int = 12,
                        replicates: int = 2000, seed: int = 20261129) -> dict:
    """Compare plans after allowing for who is in them (indirect standardization).

    Cells are age band by chronic-condition count (0, 1, 2, 3 or more). The
    expected allowed dollars for a plan are its member months in each cell times
    the all-plan allowed per member month in that cell, over the last `months`
    service months. Observed over expected above 1 means more allowed dollars
    than the mix alone would suggest. Allowed amounts are used because paid also
    moves with each plan's cost sharing. The 95% interval resamples members and
    recomputes the cell rates each time. It does not adjust for anything else."""
    df = con.execute("""
        WITH last AS (SELECT MAX(month) AS m FROM member_months),
        mm AS (SELECT member_id, COUNT(*) AS member_months FROM member_months, last
               WHERE month > last.m - INTERVAL (?) MONTH GROUP BY 1),
        spend AS (SELECT f.member_id, SUM(f.allowed_amount) AS allowed, SUM(f.paid_amount) AS paid
                  FROM fact_claim f
                  JOIN member_months e ON e.member_id = f.member_id AND e.month = f.service_month, last
                  WHERE f.service_month > last.m - INTERVAL (?) MONTH GROUP BY 1)
        SELECT d.member_id, d.plan, d.age, d.condition_count, mm.member_months,
               COALESCE(s.allowed, 0) AS allowed, COALESCE(s.paid, 0) AS paid
        FROM mm JOIN dim_member d USING (member_id) LEFT JOIN spend s USING (member_id)
        ORDER BY d.member_id""", [months, months]).df()
    if df.empty:
        return {"months": months, "replicates": replicates, "rows": []}
    age_band = pd.cut(df["age"], AGE_BINS, labels=False).to_numpy()
    cell = age_band * 4 + np.minimum(df["condition_count"].to_numpy(), 3)
    cell = np.unique(cell, return_inverse=True)[1]
    n_cells = int(cell.max()) + 1
    plans = sorted(df["plan"].unique())
    plan_idx = np.searchsorted(plans, df["plan"].to_numpy())
    mm = df["member_months"].to_numpy(float)
    allowed = df["allowed"].to_numpy(float)

    def observed_expected(w: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        cell_mm = np.bincount(cell, w * mm, n_cells)
        rate = np.divide(np.bincount(cell, w * allowed, n_cells), cell_mm, out=np.zeros(n_cells), where=cell_mm > 0)
        return (np.bincount(plan_idx, w * allowed, len(plans)),
                np.bincount(plan_idx, w * mm * rate[cell], len(plans)))

    observed, expected = observed_expected(np.ones(len(df)))
    rng = np.random.default_rng(seed)
    ratios = np.full((replicates, len(plans)), np.nan)
    for i in range(replicates):
        o, e = observed_expected(np.bincount(rng.integers(0, len(df), len(df)), minlength=len(df)).astype(float))
        np.divide(o, e, out=ratios[i], where=e > 0)
    overall = allowed.sum() / mm.sum()
    rows = []
    for k, plan in enumerate(plans):
        g = df[plan_idx == k]
        months_k = float(g["member_months"].sum())
        oe = float(observed[k] / expected[k]) if expected[k] > 0 else None
        seen = ratios[:, k][~np.isnan(ratios[:, k])]
        low, high = np.quantile(seen, [0.025, 0.975]) if len(seen) else (None, None)
        rows.append({"plan": plan, "members": int(len(g)), "member_months": int(months_k),
                     "mean_age": round(float((g["age"] * g["member_months"]).sum() / months_k), 1),
                     "mean_conditions": round(float((g["condition_count"] * g["member_months"]).sum() / months_k), 2),
                     "paid_pmpm": round(float(g["paid"].sum() / months_k), 2),
                     "allowed_pmpm": round(float(observed[k] / months_k), 2),
                     "expected_allowed_pmpm": round(float(expected[k] / months_k), 2),
                     "observed_to_expected": None if oe is None else round(oe, 3),
                     "low": None if low is None else round(float(low), 3),
                     "high": None if high is None else round(float(high), 3),
                     "adjusted_allowed_pmpm": None if oe is None else round(oe * float(overall), 2)})
    return {"months": months, "replicates": replicates, "overall_allowed_pmpm": round(float(overall), 2),
            "last_month": str(con.execute("SELECT MAX(month) FROM member_months").fetchone()[0])[:7], "rows": rows}


def provider_denial_screen(con: duckdb.DuckDBPyConnection, min_claims: int = 40) -> dict:
    """Providers whose denial rate sits clearly above the rest of their specialty:
    the low end of the provider's 95% Wilson interval is higher than the rate on
    all other providers' claims in that specialty. Lists each flagged provider's
    network status and most common denial reason, because an out-of-network
    provider is expected to deny more in this data.

    One interval per provider, so some flags can arise by chance. Each flagged row
    therefore also says whether it survives a Benjamini-Hochberg adjustment at a
    5% false discovery rate across every screened provider, using an exact
    one-sided binomial p-value against the peer rate (treated as fixed). Claims
    are treated as independent either way. A screen for review, not a finding
    about a provider."""
    rows = con.execute(
        "WITH p AS (SELECT f.provider_id, pv.specialty, pv.in_network, COUNT(*) AS claims, SUM(f.is_denied) AS denials "
        "FROM fact_claim f JOIN dim_provider pv USING (provider_id) WHERE f.is_pending = 0 GROUP BY 1, 2, 3), "
        "s AS (SELECT specialty, SUM(claims) AS claims, SUM(denials) AS denials FROM p GROUP BY 1) "
        "SELECT p.provider_id, p.specialty, p.in_network, p.claims, p.denials, s.claims - p.claims, s.denials - p.denials "
        "FROM p JOIN s USING (specialty) ORDER BY p.provider_id").fetchall()
    screened, flagged, p_values = 0, [], {}
    for pid, specialty, in_network, n, d, peer_n, peer_d in rows:
        if n < min_claims or not peer_n:
            continue
        screened += 1
        low, high = validation.wilson_interval(int(d), int(n))
        peer_rate = float(peer_d) / float(peer_n)
        p_values[pid] = validation.binomial_upper_tail(int(d), int(n), peer_rate)
        if low <= peer_rate:
            continue
        top = con.execute("SELECT denial_reason, COUNT(*) AS c FROM fact_claim WHERE provider_id = ? AND is_denied = 1 "
                          "GROUP BY 1 ORDER BY c DESC, 1 LIMIT 1", [pid]).fetchone()
        flagged.append({"provider_id": pid, "specialty": specialty, "in_network": bool(in_network), "claims": int(n),
                        "denials": int(d), "rate": d / n, "low": low, "high": high, "peer_rate": peer_rate,
                        "top_reason": top[0], "top_reason_claims": int(top[1])})
    passes = dict(zip(p_values, validation.benjamini_hochberg(list(p_values.values()))))
    for row in flagged:
        row["p_value"] = p_values[row["provider_id"]]
        row["survives_adjustment"] = passes[row["provider_id"]]
    flagged.sort(key=lambda r: (-(r["low"] - r["peer_rate"]), r["provider_id"]))
    return {"min_claims": min_claims, "providers_screened": screened, "flagged": flagged,
            "surviving": sum(r["survives_adjustment"] for r in flagged), "false_discovery_rate": 0.05}


def build_recommendations(con: duckdb.DuckDBPyConnection, denial_model: dict, high_cost: dict,
                          a: Assumptions = ASSUME) -> list[dict]:
    months = _window_months(con)
    ann = a.annualize_months / months
    recs: list[dict] = []

    den = {r[0]: (r[1], r[2]) for r in con.execute(
        "SELECT denial_reason, COUNT(*), SUM(billed_amount) FROM fact_claim WHERE is_denied = 1 GROUP BY 1").fetchall()}
    total_denied = sum(v[1] for v in den.values())
    # Denied BILLED dollars are charges, not money a plan or provider could collect. Convert to an
    # allowed-amount equivalent with the overall allowed/billed ratio before sizing any scenario.
    ab = con.execute("SELECT SUM(allowed_amount) / SUM(billed_amount) FROM fact_claim WHERE is_pending = 0").fetchone()[0]

    pa_n, pa_d = den.get("Missing prior authorization", (0, 0.0))
    if pa_d:
        recs.append({
            "id": "pa-precheck", "title": "Review prior-authorization status before claims are submitted",
            "finding": f"Missing prior authorization is {pa_d / total_denied:.0%} of denied billed dollars "
                       f"(${pa_d:,.0f} billed across {pa_n:,} claims; billed charges are not collectible dollars) while accounting for only {pa_n / sum(v[0] for v in den.values()):.0%} of denials by count.",
            "annual_impact_usd": round(pa_d * ab * ann * a.pa_denial_overturn_rate, 0),
            "assumption": f"Denied billed dollars converted to allowed-amount terms (x{ab:.2f}); {a.pa_denial_overturn_rate:.0%} of these denials avoided by checking authorization status earlier",
            "caveat": "Scenario only. A denial avoided is not guaranteed payment: the service must still be covered and medically appropriate.",
            "action": "Pilot a pre-submission worklist that flags PA-required services without an authorization on file, so staff can obtain it or confirm the claim. Nothing is blocked automatically and no clinical access is restricted.",
            "owner": "Revenue cycle", "effort": "Low", "evidence": "Denials tab: denied dollars by reason"})

    late_n, late_d = den.get("Timely filing exceeded", (0, 0.0))
    if late_d:
        recs.append({
            "id": "timely-filing", "title": "Monitor encounters approaching the filing deadline",
            "finding": f"{late_n:,} claims (${late_d:,.0f} billed, not collectible dollars) were denied for timely filing; submit lag over 90 days is the trigger.",
            "annual_impact_usd": round(late_d * ab * ann * a.timely_filing_prevent_rate, 0),
            "assumption": f"Billed converted to allowed terms (x{ab:.2f}); {a.timely_filing_prevent_rate:.0%} avoidable with day-60 submission alerts",
            "caveat": "Scenario only; some late filings have valid causes and may still be denied.",
            "action": "Review a daily aging report of unsubmitted encounters and follow up with provider offices at day 60.",
            "owner": "Provider relations", "effort": "Low", "evidence": "Denials tab; provider late-submit share"})

    oon = con.execute("SELECT SUM(allowed_amount), COUNT(*) FROM fact_claim WHERE in_network = 0 AND is_denied = 0").fetchone()
    tot_allowed = con.execute("SELECT SUM(allowed_amount) FROM fact_claim WHERE is_denied = 0").fetchone()[0]
    if oon[0]:
        save = oon[0] * ann * a.oon_steer_share * a.oon_discount
        recs.append({
            "id": "oon-steering", "title": "Review out-of-network use and in-network alternatives",
            "finding": f"Out-of-network claims are {oon[0] / tot_allowed:.1%} of paid-claim allowed dollars (${oon[0]:,.0f}), "
                       "at a higher unit price, and are the largest single denial cause by count.",
            "annual_impact_usd": round(save, 0),
            "assumption": f"{a.oon_steer_share:.0%} of that spend is steerable and in-network allowed amounts are {a.oon_discount:.0%} lower",
            "caveat": "Scenario only. Emergency and no-in-network-option care must stay out of scope, and network adequacy needs checking first.",
            "action": "Pilot showing in-network alternatives at referral time for non-urgent care; members and clinicians keep the final choice.",
            "owner": "Network management", "effort": "Medium", "evidence": "Cost tab; denials by network status"})

    ed = con.execute("SELECT COUNT(*), SUM(allowed_amount) FROM fact_claim WHERE procedure_code = '99283' AND is_denied = 0").fetchone()
    if ed[0]:
        save = ed[1] * ann * a.ed_lowacuity_redirect * a.ed_savings_per_visit_pct
        recs.append({
            "id": "ed-redirect", "title": "Plan access support for non-emergency ED use",
            "finding": f"{ed[0]:,} moderate-severity ED visits cost ${ed[1]:,.0f} allowed in the window. Moderate severity is not the same as low acuity: many of these visits are appropriate emergency care.",
            "annual_impact_usd": round(save, 0),
            "assumption": f"Only {a.ed_lowacuity_redirect:.0%} of these visits assumed clinically suitable for another setting, saving {a.ed_savings_per_visit_pct:.0%} of the ED allowed amount",
            "caveat": "Scenario only. Triage is a clinical decision; this never limits emergency access. Needs clinical review of real visit data before use.",
            "action": "Make nurse-line and same-day appointment information available to members who ask or have repeat visits; measure outcomes with clinical oversight.",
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
            "id": "provider-review", "title": "Review billing patterns at statistical-outlier providers",
            "finding": f"{len(prov)} providers bill at least 2 standard deviations above their specialty peers "
                       f"(highest: {prov[0][0]}, {prov[0][3]:.2f}x billed-to-allowed vs peer median {med[prov[0][1]]:.2f}x).",
            "annual_impact_usd": round(excess * ann * 0.5, 0),
            "assumption": "50% of the allowed amount above the peer billing ratio is recoverable through coding review (illustrative)",
            "caveat": "Scenario only. An outlier is a screen, not a finding of fault; case mix can explain differences.",
            "action": "Prepayment coding review for flagged providers; outlier is a screen, not a finding of fault.",
            "owner": "Payment integrity", "effort": "Medium", "evidence": "Providers tab: billed-to-allowed outliers"})

    spend_share = high_cost["metrics"]["spend_share_top_decile"]
    top_spend = con.execute("SELECT SUM(paid_amount) FROM fact_claim").fetchone()[0]
    recs.append({
        "id": "care-management", "title": "Plan voluntary care-management outreach for predicted high-cost members",
        "finding": f"The model's top decile of members holds {spend_share:.0%} of next-window spend "
                   f"(lift {high_cost['metrics']['lift_top_decile']:.1f}x at the top decile; prior-spend ranking gets "
                   f"{high_cost['metrics']['spend_share_top_decile_baseline']:.0%}).",
        "annual_impact_usd": round(top_spend * ann * spend_share * a.outreach_avoidable_pct, 0),
        "assumption": f"{a.outreach_avoidable_pct:.0%} of targeted members' spend avoidable via outreach; applied to the top decile's share of total paid spend",
        "caveat": "Scenario only. The model is only marginally better than ranking by prior spend; outreach is voluntary and not a basis to deny or limit care.",
        "action": "Offer nurse-led case management and medication-adherence outreach to members the model and clinicians jointly prioritize.",
        "owner": "Care management", "effort": "High", "evidence": "Members tab: capture curve and outreach list"})

    m = denial_model["metrics"]["model"]
    recs.append({
        "id": "denial-worklist", "title": "Route the highest denial-risk claims to a pre-submission review",
        "finding": f"The denial model's top 10% of claims by risk contains {m['denied_dollars_captured_top10pct']:.0%} of denied billed dollars "
                   f"(AUC {m['auc']:.2f} on the most recent months; a three-rule baseline reaches {denial_model['metrics']['rule_baseline']['auc']:.2f}).",
        "annual_impact_usd": 0.0,
        "assumption": "Impact is already counted in the prior-authorization and timely-filing items; this is the delivery mechanism, not extra savings",
        "caveat": "Scenario only; a risk score prompts human review and never denies or delays care.",
        "action": "Score claims at submission and route the top decile to a coder for review.",
        "owner": "Revenue cycle", "effort": "Medium", "evidence": "Models tab: calibration and importance"})

    recs.sort(key=lambda r: -r["annual_impact_usd"])
    for i, r in enumerate(recs, 1):
        r["rank"] = i
    return recs
