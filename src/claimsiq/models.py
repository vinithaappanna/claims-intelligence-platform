"""Predictive models: claim denial risk, next-period high-cost members, and a PMPM forecast.

Everything uses time-aware or member-disjoint splits so numbers are not inflated by leakage:
* denial model: train on earlier service months, test on the most recent ones;
  the provider history feature is computed from training rows only (out-of-fold inside train);
* high-cost model: features from an early window, label from a later window, members split disjointly;
* forecast: backtest on the last three months before forecasting forward.
Synthetic data: metrics show the pipeline works, not how it would perform on real claims.
"""
from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import train_test_split

from . import drift, validation

from .validation import wilson_interval

DENIAL_NUMERIC = ["in_network", "prior_auth_required", "prior_auth_obtained", "submit_lag_days", "log_billed",
                  "age", "condition_count", "dup_candidate", "provider_denial_hist"]
DENIAL_CATEGORICAL = ["plan", "category", "provider_specialty"]
FEATURE_LABELS = {"in_network": "In network", "prior_auth_required": "Prior auth required",
                  "prior_auth_obtained": "Prior auth obtained", "submit_lag_days": "Days to submit",
                  "log_billed": "Billed amount (log)", "age": "Member age", "condition_count": "Chronic conditions",
                  "dup_candidate": "Possible resubmission", "provider_denial_hist": "Provider denial history", "plan": "Plan", "category": "Service category",
                  "provider_specialty": "Provider specialty"}


def _rule_baseline(df: pd.DataFrame) -> np.ndarray:
    """Transparent rule a claims analyst might write: flag the three obvious causes."""
    return ((df["prior_auth_required"] == 1) & (df["prior_auth_obtained"] == 0)) | (df["in_network"] == 0) \
        | (df["submit_lag_days"] > 90)


def _precision_at(y: np.ndarray, score: np.ndarray, frac: float) -> float:
    k = max(1, int(len(y) * frac))
    return float(y[np.argsort(-score, kind="stable")[:k]].mean())


def _dollar_capture(y: np.ndarray, dollars: np.ndarray, score: np.ndarray, frac: float) -> float:
    k = max(1, int(len(y) * frac))
    top = np.argsort(-score, kind="stable")[:k]
    total = float((dollars * y).sum())
    return float((dollars[top] * y[top]).sum() / total) if total else 0.0


def _oof_provider_rate(train: pd.DataFrame, prior: float, seed: int, folds: int = 5, k: float = 5.0) -> pd.Series:
    """Smoothed provider denial rate computed out-of-fold. Leave-one-out would leak the label
    (a denied claim lowers its own provider's rate), and trees pick that up."""
    fold = np.random.default_rng(seed).integers(0, folds, len(train))
    out = pd.Series(prior, index=train.index, dtype=float)
    for f in range(folds):
        hold = fold == f
        g = train[~hold].groupby("provider_id")["is_denied"].agg(["sum", "count"])
        rate = (g["sum"] + prior * k) / (g["count"] + k)
        out[hold] = train.loc[hold, "provider_id"].map(rate).fillna(prior).to_numpy()
    return out


def denial_features(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = con.execute("SELECT claim_id, member_id, provider_id, service_date, service_month, submit_date, procedure_code, "
                     "category, provider_specialty, plan, age, condition_count, in_network, prior_auth_required, "
                     "prior_auth_obtained, submit_lag_days, billed_amount, is_denied, denial_reason "
                     "FROM fact_claim").df()
    df = df.sort_values(["submit_date", "claim_id"]).reset_index(drop=True)
    key = ["member_id", "provider_id", "procedure_code", "service_date"]
    df["dup_candidate"] = (df.groupby(key).cumcount() > 0).astype(int)   # an earlier submission exists
    df["log_billed"] = np.log1p(df["billed_amount"])
    # pending claims count as earlier submissions above, but have no outcome to learn from or score against
    return df[df["is_denied"].notna()].astype({"is_denied": "int64"}).reset_index(drop=True)


def rank_denial_worklist(scored: pd.DataFrame, limit: int = 15) -> pd.DataFrame:
    """Rank raw scores before display rounding; exact ties use claim ID."""
    return scored.sort_values(["p_denial", "claim_id"], ascending=[False, True]).head(limit).copy()


def train_denial_model(df: pd.DataFrame, test_months: int = 4, seed: int = 7) -> dict:
    months = sorted(df["service_month"].unique())
    cutoff = months[-test_months]
    train_mask = (df["service_month"] < cutoff).to_numpy()
    train, test = df[train_mask].copy(), df[~train_mask].copy()

    prior = train["is_denied"].mean()
    train["provider_denial_hist"] = _oof_provider_rate(train, prior, seed)      # out-of-fold: no row sees its own label
    grp = train.groupby("provider_id")["is_denied"].agg(["sum", "count"])
    rate = ((grp["sum"] + prior * 5) / (grp["count"] + 5))
    test["provider_denial_hist"] = test["provider_id"].map(rate).fillna(prior)

    def design(frame: pd.DataFrame, cols: list[str] | None = None):
        x = pd.get_dummies(frame[DENIAL_NUMERIC + DENIAL_CATEGORICAL], columns=DENIAL_CATEGORICAL, dtype=float)
        return x if cols is None else x.reindex(columns=cols, fill_value=0.0)

    xtr = design(train)
    xte = design(test, list(xtr.columns))
    model = HistGradientBoostingClassifier(max_iter=180, learning_rate=0.08, max_leaf_nodes=24,
                                           l2_regularization=1.0, random_state=seed)
    model.fit(xtr, train["is_denied"])
    p = model.predict_proba(xte)[:, 1]
    y = test["is_denied"].to_numpy()
    dollars = test["billed_amount"].to_numpy()
    rule = _rule_baseline(test).astype(float)

    test = test.assign(p_denial=p)
    deciles = pd.qcut(pd.Series(p).rank(method="first"), 10, labels=False)
    calib = [{"decile": int(d) + 1, "predicted": round(float(p[deciles == d].mean()), 4),
              "actual": round(float(y[deciles == d].mean()), 4), "claims": int((deciles == d).sum())}
             for d in range(10)]

    sample = test.sample(min(12000, len(test)), random_state=seed)
    imp = permutation_importance(model, design(sample, list(xtr.columns)), sample["is_denied"], scoring="roc_auc",
                                 n_repeats=3, random_state=seed)
    names = list(xtr.columns)
    agg: dict[str, float] = {}
    for n_, v in zip(names, imp.importances_mean):
        base = next((c for c in DENIAL_CATEGORICAL if n_.startswith(c + "_")), n_)
        agg[base] = agg.get(base, 0.0) + float(v)
    importance = sorted(({"feature": FEATURE_LABELS.get(k, k.replace("_", " ").capitalize()), "auc_drop": round(v, 4)}
                         for k, v in agg.items()), key=lambda r: -r["auc_drop"])[:8]

    metrics = {
        "train_rows": int(len(train)), "test_rows": int(len(test)), "test_from": str(pd.Timestamp(cutoff).date()),
        "base_rate": round(float(y.mean()), 4),
        "model": {"auc": round(float(roc_auc_score(y, p)), 4), "avg_precision": round(float(average_precision_score(y, p)), 4),
                  "brier": round(float(brier_score_loss(y, p)), 4),
                  "precision_top5pct": round(_precision_at(y, p, 0.05), 4),
                  "denied_dollars_captured_top10pct": round(_dollar_capture(y, dollars, p, 0.10), 4)},
        "rule_baseline": {"auc": round(float(roc_auc_score(y, rule)), 4),
                          "avg_precision": round(float(average_precision_score(y, rule)), 4),
                          "flag_rate": round(float(rule.mean()), 4),
                          "precision": round(float(y[rule == 1].mean()), 4) if rule.sum() else 0.0},
        "calibration": calib, "importance": importance,
    }
    drift_rows = drift.drift_table(train, test, DENIAL_NUMERIC, DENIAL_CATEGORICAL, FEATURE_LABELS)
    metrics["drift"] = {"rows": drift_rows, "training_claims": len(train), "held_out_claims": len(test), "watch_at": drift.PSI_WATCH, "act_at": drift.PSI_ACT,
                        "note": "PSI compares held-out months with training months. The 0.10 and 0.25 cut-offs are a rule of "
                                "thumb, not a standard. Numeric inputs with few training values use separate buckets for each known value and unseen values, so rare binary values are not lost in quantile bins. Missing values (including non-finite numeric values) are counted separately in each window. Outside training means beyond the training min/max for numeric inputs or absent from training categories. It uses present held-out values only and shows n/a when there is no comparison. A flagged input is a prompt to look, not proof the model is wrong. Synthetic data only."}
    metrics["drift"]["by_service_month"] = drift.drift_by_service_month(
        train, test, DENIAL_NUMERIC, DENIAL_CATEGORICAL, FEATURE_LABELS)
    metrics["training_denial_rate"] = round(float(prior), 4)
    metrics["performance_by_month"] = validation.performance_by_month(test, float(prior))
    top = rank_denial_worklist(test)
    ref = {c: float(train[c].median()) for c in DENIAL_NUMERIC}
    ref.update({c: train[c].mode().iloc[0] for c in DENIAL_CATEGORICAL})
    cols_all = DENIAL_NUMERIC + DENIAL_CATEGORICAL
    predict = lambda fr: model.predict_proba(design(fr, list(xtr.columns)))[:, 1]
    reasons = drift.reason_codes(predict, top[cols_all].reset_index(drop=True), ref, cols_all, FEATURE_LABELS)
    worklist = (top
                [["claim_id", "provider_id", "procedure_code", "category", "plan", "billed_amount", "p_denial", "is_denied"]]
                .assign(p_denial=lambda d: d["p_denial"].round(6), billed_amount=lambda d: d["billed_amount"].round(0)))
    worklist.insert(0, "rank", range(1, len(worklist) + 1))
    worklist = worklist.assign(reasons=pd.Series(reasons, index=worklist.index, dtype=object))
    return {"metrics": metrics, "worklist": worklist.to_dict("records"), "scored": test[["claim_id", "p_denial"]]}


def member_features(con: duckdb.DuckDBPyConnection, feature_months: int, label_months: int) -> pd.DataFrame:
    months = [r[0] for r in con.execute("SELECT DISTINCT month FROM member_months ORDER BY 1").fetchall()]
    f_set, l_set = months[:feature_months], months[-label_months:]
    f_lo, f_hi, l_lo, l_hi = f_set[0], f_set[-1], l_set[0], l_set[-1]
    q = f"""
    WITH enr AS (
        SELECT member_id,
               SUM(CASE WHEN month BETWEEN DATE '{f_lo}' AND DATE '{f_hi}' THEN 1 ELSE 0 END) AS f_months,
               SUM(CASE WHEN month BETWEEN DATE '{l_lo}' AND DATE '{l_hi}' THEN 1 ELSE 0 END) AS l_months
        FROM member_months GROUP BY 1),
    feat AS (
        SELECT member_id, COUNT(*) AS f_claims, SUM(paid_amount) AS f_paid,
               SUM((category = 'emergency')::INT) AS f_ed, SUM((category = 'inpatient')::INT) AS f_admit,
               SUM((category = 'imaging')::INT) AS f_imaging, SUM((category = 'lab')::INT) AS f_lab,
               SUM((category = 'behavioral')::INT) AS f_behav, SUM((category = 'infusion')::INT) AS f_infusion,
               SUM((procedure_code = '83036')::INT) AS f_a1c, SUM((procedure_code = '93000')::INT) AS f_ecg,
               SUM(is_denied) AS f_denied
        FROM fact_claim WHERE service_month BETWEEN DATE '{f_lo}' AND DATE '{f_hi}' GROUP BY 1),
    lab AS (
        SELECT member_id, SUM(paid_amount) AS l_paid FROM fact_claim
        WHERE service_month BETWEEN DATE '{l_lo}' AND DATE '{l_hi}' GROUP BY 1)
    SELECT m.member_id, m.plan, m.age, (m.sex = 'F')::INT AS female, e.f_months, e.l_months,
           COALESCE(f.f_claims, 0) AS f_claims, COALESCE(f.f_paid, 0) AS f_paid, COALESCE(f.f_ed, 0) AS f_ed,
           COALESCE(f.f_admit, 0) AS f_admit, COALESCE(f.f_imaging, 0) AS f_imaging, COALESCE(f.f_lab, 0) AS f_lab,
           COALESCE(f.f_behav, 0) AS f_behav, COALESCE(f.f_infusion, 0) AS f_infusion, COALESCE(f.f_a1c, 0) AS f_a1c,
           COALESCE(f.f_ecg, 0) AS f_ecg, COALESCE(f.f_denied, 0) AS f_denied,
           COALESCE(l.l_paid, 0) AS l_paid
    FROM dim_member m JOIN enr e USING (member_id) LEFT JOIN feat f USING (member_id) LEFT JOIN lab l USING (member_id)
    WHERE e.f_months >= 6 AND e.l_months = {label_months}
    ORDER BY m.member_id
    """
    return con.execute(q).df()


def outreach_capacity(y: np.ndarray, model: np.ndarray, baseline: np.ndarray,
                      shares: tuple[float, ...] = (0.01, 0.05, 0.10, 0.20)) -> list[dict]:
    """What a fixed outreach list of each size would contain: members listed,
    how many turned out high-cost, and the share of all high-cost members that
    is, for the model and for ranking by prior spend. Ties keep input order."""
    total = int(y.sum())
    rows = []
    for share in shares:
        n = max(1, int(len(y) * share))
        hits = [int(y[np.argsort(-score, kind="stable")[:n]].sum()) for score in (model, baseline)]
        rows.append({"share": share, "members": n, "model_hits": hits[0], "baseline_hits": hits[1],
                     "model_precision": round(hits[0] / n, 4), "baseline_precision": round(hits[1] / n, 4),
                     "model_capture": round(hits[0] / total, 4) if total else None,
                     "baseline_capture": round(hits[1] / total, 4) if total else None,
                     "high_cost_members": total})
    return rows


TIER_EDGES = (("Top 5%", 0.0, 0.05), ("5% to 20%", 0.05, 0.20), ("20% to 50%", 0.20, 0.50), ("Bottom 50%", 0.50, 1.0))


def _against(score: float, interval: list[float]) -> str:
    """Where a mean score sits relative to the interval around the observed share."""
    return "below" if score < interval[0] else "above" if score > interval[1] else "inside"


def risk_tiers(y: np.ndarray, p: np.ndarray, spend: np.ndarray) -> list[dict]:
    """Split scored members into tiers by model risk rank and set the mean model
    score beside the observed high-cost share (with a 95% Wilson interval), so
    over- or under-prediction shows. Also the mean label-window paid per member
    and the tier's share of all of it. Ties keep input order."""
    order = np.argsort(-p, kind="stable")
    total = float(spend.sum())
    rows = []
    for name, lo, hi in TIER_EDGES:
        idx = order[int(round(len(y) * lo)):int(round(len(y) * hi))]
        if not len(idx):
            continue
        n, hits = len(idx), int(y[idx].sum())
        rows.append({"tier": name, "members": n, "high_cost": hits, "observed_rate": round(hits / n, 4),
                     "observed_ci": wilson_interval(hits, n), "mean_score": round(float(p[idx].mean()), 4),
                     "score_vs_observed": _against(float(p[idx].mean()), wilson_interval(hits, n)),
                     "mean_paid": round(float(spend[idx].mean()), 2),
                     "paid_share": round(float(spend[idx].sum()) / total, 4) if total else None})
    return rows


def train_high_cost_model(con: duckdb.DuckDBPyConnection, feature_months: int = 14, label_months: int = 6,
                          top_share: float = 0.05, seed: int = 11) -> dict:
    df = member_features(con, feature_months, label_months)
    df["f_paid_pm"] = df["f_paid"] / df["f_months"]
    thresh = float(df["l_paid"].quantile(1 - top_share))
    df["label"] = (df["l_paid"] >= thresh).astype(int)
    x = pd.get_dummies(df.drop(columns=["member_id", "l_paid", "label", "l_months"]), columns=["plan"], dtype=float)
    tr, te = train_test_split(df.index, test_size=0.3, random_state=seed, stratify=df["label"])
    model = HistGradientBoostingClassifier(max_iter=150, learning_rate=0.07, max_leaf_nodes=12, l2_regularization=2.0,
                                           random_state=seed)
    model.fit(x.loc[tr], df.loc[tr, "label"])
    p = model.predict_proba(x.loc[te])[:, 1]
    y = df.loc[te, "label"].to_numpy()
    spend = df.loc[te, "l_paid"].to_numpy()
    naive = df.loc[te, "f_paid_pm"].to_numpy()          # baseline: rank by prior spend per month
    order = np.argsort(-p, kind="stable")
    n_dec = max(1, len(te) // 10)

    def lift(score):
        top = np.argsort(-score, kind="stable")[:n_dec]
        return float(y[top].mean() / y.mean())

    def spend_share(score):
        top = np.argsort(-score, kind="stable")[:n_dec]
        return float(spend[top].sum() / spend.sum())

    cum = np.cumsum(y[order]) / y.sum()
    curve = [{"pct_members": round(float(i / len(te)), 3), "capture": round(float(cum[i - 1]), 4)}
             for i in np.linspace(1, len(te), 25, dtype=int)]
    scored = df.loc[te, ["member_id", "plan", "age", "f_paid", "f_ed", "f_admit", "l_paid"]].copy()
    scored["risk"] = p
    outreach = (scored.sort_values("risk", ascending=False).head(10)
                .assign(high_cost=lambda d: d["l_paid"] >= thresh,          # before l_paid is rounded
                        risk=lambda d: d["risk"].round(3), f_paid=lambda d: d["f_paid"].round(0),
                        l_paid=lambda d: d["l_paid"].round(0)).to_dict("records"))
    metrics = {"members_scored": int(len(te)), "feature_months": feature_months, "label_months": label_months,
               "top_share": top_share, "threshold_paid_label_window": round(thresh, 2),
               "auc": round(float(roc_auc_score(y, p)), 4), "avg_precision": round(float(average_precision_score(y, p)), 4),
               "base_rate": round(float(y.mean()), 4),
               "lift_top_decile": round(lift(p), 2), "lift_top_decile_baseline": round(lift(naive), 2),
               "auc_baseline_prior_spend": round(float(roc_auc_score(y, naive)), 4),
               "spend_share_top_decile": round(spend_share(p), 4),
               "spend_share_top_decile_baseline": round(spend_share(naive), 4),
               "capture_curve": curve, "tiers": risk_tiers(y, p, spend), "capacity": outreach_capacity(y, p, naive)}
    return {"metrics": metrics, "outreach": outreach, "scored": scored,
            "eval": {"y": y, "p": p, "naive": naive}}   # arrays for validation, not written to results.json


def forecast_pmpm(con: duckdb.DuckDBPyConnection, horizon: int = 3, holdout: int = 3) -> dict:
    s = con.execute("SELECT month, SUM(paid) / SUM(member_months) AS pmpm FROM mart_monthly_plan GROUP BY 1 ORDER BY 1").df()
    months = pd.to_datetime(s["month"])
    y = s["pmpm"].to_numpy()
    t = np.arange(len(y))

    def design(idx, mo):
        return np.column_stack([np.ones(len(idx)), idx, np.cos(2 * np.pi * (mo - 1) / 12), np.sin(2 * np.pi * (mo - 1) / 12)])

    mo = months.dt.month.to_numpy()
    cut = len(y) - holdout
    beta_bt, *_ = np.linalg.lstsq(design(t[:cut], mo[:cut]), y[:cut], rcond=None)
    pred_bt = design(t[cut:], mo[cut:]) @ beta_bt
    mape = float(np.mean(np.abs((y[cut:] - pred_bt) / y[cut:])))
    # seasonal-naive baseline: predict each held-out month with the same month a year earlier
    history_by_month = dict(zip(months.dt.to_period("M"), y))
    heldout_baseline = [history_by_month.get(m - 12) for m in months.iloc[cut:].dt.to_period("M")]
    snaive_mape = (float(np.mean(np.abs((y[cut:] - heldout_baseline) / y[cut:])))
                  if all(v is not None for v in heldout_baseline) else None)
    backtest = [{"month": m.strftime("%Y-%m"), "actual": round(float(actual), 2),
                 "model": round(float(pred), 2),
                 "seasonal_naive": round(float(base), 2) if base is not None else None}
                for m, actual, pred, base in zip(months.iloc[cut:], y[cut:], pred_bt, heldout_baseline)]
    # rolling-origin check, one month ahead: refit at every origin with at least a year of history
    roll_m, roll_s, inside, roll_err = [], [], [], []
    for c in range(12, len(y)):
        target_month = months.iloc[c].to_period("M")
        base = history_by_month.get(target_month - 12)
        if base is None or months.iloc[c - 1].to_period("M") != target_month - 1:
            continue
        b_, *_ = np.linalg.lstsq(design(t[:c], mo[:c]), y[:c], rcond=None)
        pred_c = float((design(t[c:c + 1], mo[c:c + 1]) @ b_)[0])
        roll_m.append(abs(y[c] - pred_c) / y[c])
        roll_s.append(abs(y[c] - base) / y[c])
        # does the next month land inside the 80% band the model would have published at this origin?
        sd_c = float((y[:c] - design(t[:c], mo[:c]) @ b_).std(ddof=4))
        inside.append(abs(y[c] - pred_c) <= 1.28 * sd_c)
        roll_err.append(y[c] - pred_c)
    # the in-sample residual SD is too small for out-of-sample months, so the published band uses the larger of it and the
    # root-mean-square one-month-ahead error. That RMSE comes from the same origins, so its coverage is not a fresh test.
    one_step_rmse = float(np.sqrt(np.mean(np.square(roll_err)))) if roll_err else None
    rolling = {"origins": len(roll_m), "mape_model": round(float(np.mean(roll_m)), 4),
               "mape_seasonal_naive": round(float(np.mean(roll_s)), 4),
               "band_inside": int(sum(inside)), "band_coverage": round(float(np.mean(inside)), 3),
               "band_nominal": 0.8, "one_step_rmse": round(one_step_rmse, 3)} if roll_m else None
    beta, *_ = np.linalg.lstsq(design(t, mo), y, rcond=None)
    resid = y - design(t, mo) @ beta
    sd_in = float(resid.std(ddof=4))
    sd = max(sd_in, one_step_rmse) if one_step_rmse is not None else sd_in
    if rolling:
        rolling["in_sample_sd"] = round(sd_in, 3)
        rolling["band_widened"] = bool(sd > sd_in)
        rolling["band_sd_published"] = round(sd, 3)
        rolling["widened_band_inside_same_origins"] = int(sum(abs(e) <= 1.28 * sd for e in roll_err))
    f_idx = np.arange(len(y), len(y) + horizon)
    f_months = pd.date_range(months.iloc[-1] + pd.offsets.MonthBegin(1), periods=horizon, freq="MS")
    f_pred = design(f_idx, f_months.month.to_numpy()) @ beta
    return {"history": [{"month": m.strftime("%Y-%m"), "pmpm": round(float(v), 2)} for m, v in zip(months, y)],
            "forecast": [{"month": m.strftime("%Y-%m"), "pmpm": round(float(v), 2), "low": round(float(v - 1.28 * sd), 2),
                          "high": round(float(v + 1.28 * sd), 2)} for m, v in zip(f_months, f_pred)],
            "backtest": backtest, "backtest_mape": round(mape, 4), "backtest_months": holdout,
            "rolling_origin_1m": rolling,
            "backtest_mape_seasonal_naive": None if snaive_mape is None else round(snaive_mape, 4),
            "trend_per_month": round(float(beta[1]), 3),
            "method": "OLS on linear trend plus one annual harmonic; 80% band = +/-1.28 x the larger of the in-sample residual SD and the one-month-ahead RMSE"}
