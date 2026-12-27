"""Model validation: bootstrap uncertainty and subgroup error diagnostics.

Everything here is deterministic (fixed seeds) and describes model behavior on
held-out synthetic data. Subgroup results are a diagnostic: a small gap does not
show a model is fair, and a large one does not show it is biased in the real world.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

AGE_BINS = [-1, 17, 34, 49, 64, 200]
AGE_LABELS = ["0-17", "18-34", "35-49", "50-64", "65+"]


def top_decile_lift(y: np.ndarray, score: np.ndarray) -> float:
    n = max(1, len(y) // 10)
    top = np.argsort(-score, kind="stable")[:n]
    base = y.mean()
    return float(y[top].mean() / base) if base > 0 else float("nan")


def auc(y: np.ndarray, score: np.ndarray) -> float:
    return float(roc_auc_score(y, score))


def paired_bootstrap(y: np.ndarray, model: np.ndarray, baseline: np.ndarray, stat, n_boot: int = 200,
                     seed: int = 5, alpha: float = 0.05) -> dict:
    """Point estimates plus percentile CIs for model, baseline and their difference.

    Rows are resampled together, so the difference CI respects that both scores
    are evaluated on the same people or claims. Resamples with one class are skipped.
    """
    y, model, baseline = map(np.asarray, (y, model, baseline))
    rng = np.random.default_rng(seed)
    n = len(y)
    m_s, b_s, d_s = [], [], []
    for _ in range(n_boot):
        idx = rng.integers(0, n, n)
        yy = y[idx]
        if yy.min() == yy.max():
            continue
        m, b = stat(yy, model[idx]), stat(yy, baseline[idx])
        if np.isnan(m) or np.isnan(b):
            continue
        m_s.append(m), b_s.append(b), d_s.append(m - b)
    lo, hi = 100 * alpha / 2, 100 * (1 - alpha / 2)

    def ci(v):
        return [round(float(np.percentile(v, lo)), 4), round(float(np.percentile(v, hi)), 4)] if v else [None, None]

    m0, b0 = float(stat(y, model)), float(stat(y, baseline))
    return {"model": round(m0, 4), "model_ci": ci(m_s), "baseline": round(b0, 4), "baseline_ci": ci(b_s),
            "diff": round(m0 - b0, 4), "diff_ci": ci(d_s),
            "share_resamples_model_better": round(float(np.mean(np.array(d_s) > 0)), 3) if d_s else None,
            "n_boot_used": len(d_s)}


def subgroup_diagnostic(df: pd.DataFrame, group_col: str, y_col: str = "is_denied", p_col: str = "p_denial",
                        min_claims: int = 300) -> list[dict]:
    """Per-group base rate, mean predicted risk, calibration gap and AUC.

    `calibration_gap_pp` = mean predicted minus actual rate, in percentage points.
    Report actual outcome counts and say why AUC is unavailable: one
    outcome class is absent, or there are fewer than `min_claims` claims.
    """
    out = []
    for g, d in df.groupby(group_col, observed=True, sort=True):
        y = d[y_col].to_numpy()
        p = d[p_col].to_numpy()
        count = len(d)
        denied = int(y.sum())
        other = count - denied
        auc_status = "no_denials" if not denied else "no_non_denials" if not other else "low_volume" if count < min_claims else "available"
        out.append({"group": str(g), "claims": count, "denials": denied, "non_denials": other,
                    "actual_rate": round(float(y.mean()), 4),
                    "mean_predicted": round(float(p.mean()), 4),
                    "calibration_gap_pp": round(float((p.mean() - y.mean()) * 100), 2),
                    "auc": round(float(roc_auc_score(y, p)), 4) if auc_status == "available" else None,
                    "auc_status": auc_status, "low_volume": count < min_claims})
    return out


def performance_by_month(test: pd.DataFrame, train_rate: float, y_col: str = "is_denied",
                         p_col: str = "p_denial") -> list[dict]:
    """Error on each held-out service month. The reference predicts the training
    denial rate for every claim, so `brier_skill` above zero means the model's
    squared error is lower than that constant guess in the same month. AUC is
    None for a month with only one outcome. Descriptive, no intervals."""
    out = []
    for month, rows in test.groupby("service_month", sort=True):
        y = rows[y_col].to_numpy(dtype=float)
        p = rows[p_col].to_numpy(dtype=float)
        brier = float(np.mean((p - y) ** 2))
        reference = float(np.mean((train_rate - y) ** 2))
        out.append({"month": str(pd.Timestamp(month))[:7], "claims": int(len(y)), "denials": int(y.sum()),
                    "actual_rate": round(float(y.mean()), 4), "mean_predicted": round(float(p.mean()), 4),
                    "auc": round(float(auc(y, p)), 4) if 0 < y.sum() < len(y) else None,
                    "brier": round(brier, 4), "brier_train_rate": round(reference, 4),
                    "brier_skill": round(1 - brier / reference, 4) if reference > 0 else None})
    return out


def binomial_upper_tail(k: int, n: int, p: float) -> float:
    """Exact P(X >= k) for X ~ Binomial(n, p)."""
    if k <= 0:
        return 1.0
    if k > n or p <= 0:
        return 0.0
    if p >= 1:
        return 1.0
    log_p, log_q = math.log(p), math.log1p(-p)
    return min(1.0, math.fsum(
        math.exp(math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * log_p + (n - i) * log_q)
        for i in range(k, n + 1)))


def benjamini_hochberg(p_values: list[float], q: float = 0.05) -> list[bool]:
    """Which p-values pass the Benjamini-Hochberg step-up rule at false discovery rate q, in input order."""
    m = len(p_values)
    cut = 0.0
    for rank, p in enumerate(sorted(p_values), 1):
        if p <= q * rank / m:
            cut = p
    return [bool(cut) and p <= cut for p in p_values]


def wilson_interval(successes: int, n: int, z: float = 1.96) -> list[float] | None:
    """Wilson score interval for a proportion (95% by default). None when n is 0. It treats the n claims as
    independent draws, which understates uncertainty if claims cluster by member or provider."""
    if n <= 0:
        return None
    p = successes / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(float(max(0.0, centre - half)), 4), round(float(min(1.0, centre + half)), 4)]


def review_flag_diagnostic(df: pd.DataFrame, group_col: str, review_frac: float = 0.10, y_col: str = "is_denied",
                           p_col: str = "p_denial", min_claims: int = 300) -> dict:
    """Who a fixed review budget would flag. The overall top `review_frac` of claims by score
    is flagged (a hypothetical review scenario), then each group reports its share of flagged
    claims, its flag rate, precision among its flagged claims, and what share
    of its actual denials the flagging budget captures. Exact score ties keep
    input row order. The diagnostic reports ties left outside the budget and exact
    retrospective bounds on denials captured if only the cutoff tie choice changes.
    The bounds use observed outcomes; they are not an interval for future performance.

    `flag_rate_ratio` is the group's flag rate divided by the overall flag rate: 1.0 means the
    group is flagged at the overall rate. It is a diagnostic of where a score threshold lands, not a
    test of fairness: groups can differ in true denial rate, and a ratio near 1.0 does not show the
    model is fair. Groups under `min_claims` are marked `low_volume` and get no precision or capture rate. `precision_ci` is
    a 95% Wilson interval on that precision, treating flagged claims as independent draws (claims that
    cluster by member or provider make it too narrow).
    """
    if not 0 < review_frac < 1:
        raise ValueError("review_frac must be between 0 and 1")
    n = len(df)
    if n == 0:
        return {"review_frac": review_frac, "threshold": None, "cutoff_ties_excluded": 0,
                "flagged": 0, "denials": 0, "flagged_denials": 0,
                "cutoff_denials_range": None, "groups": []}
    k = max(1, int(n * review_frac))
    scores = df[p_col].to_numpy()
    order = np.argsort(-scores, kind="stable")
    cutoff = float(scores[order[k - 1]])
    flag = np.zeros(n, dtype=bool)
    flag[order[:k]] = True
    tied = scores == cutoff
    labels = df[y_col].to_numpy(dtype=bool)
    tied_total = int(tied.sum())
    tied_slots = int((tied & flag).sum())
    tied_denials = int((tied & labels).sum())
    denials_above = int(((scores > cutoff) & labels).sum())
    tie_range = ([denials_above + max(0, tied_slots - (tied_total - tied_denials)),
                  denials_above + min(tied_slots, tied_denials)] if tied_slots < tied_total else None)
    work = df.assign(_flag=flag)
    overall_rate = k / n
    groups = []
    for g, d in work.groupby(group_col, observed=True, sort=True):
        f = int(d["_flag"].sum())
        rate = f / len(d)
        denied = int(d[y_col].sum())
        flagged_denials = int(d.loc[d["_flag"], y_col].sum())
        enough_claims = len(d) >= min_claims
        groups.append({"group": str(g), "claims": int(len(d)), "flagged": f,
                       "share_of_flagged": round(f / k, 4), "flag_rate": round(rate, 4),
                       "flag_rate_ratio": round(rate / overall_rate, 3),
                       "denials": denied, "flagged_denials": flagged_denials,
                       "denial_capture_rate": round(flagged_denials / denied, 4) if denied and enough_claims else None,
                       "precision": round(flagged_denials / f, 4) if f and enough_claims else None,
                       "precision_ci": wilson_interval(flagged_denials, f) if f and enough_claims else None,
                       "low_volume": not enough_claims})
    return {"review_frac": review_frac, "threshold": round(cutoff, 4),
            "cutoff_ties_excluded": tied_total - tied_slots,
            "flagged": k, "denials": int(labels.sum()), "flagged_denials": int(labels[flag].sum()),
            "cutoff_denials_range": tie_range, "groups": groups}


def build(denial_df: pd.DataFrame, denial_scored: pd.DataFrame, high_eval: dict, n_boot: int = 200) -> dict:
    """Assemble the validation block stored in results.json."""
    d = denial_df[["claim_id", "plan", "age", "is_denied"]].merge(denial_scored, on="claim_id", how="inner")
    d["age_band"] = pd.cut(d["age"], AGE_BINS, labels=AGE_LABELS)
    y_d = d["is_denied"].to_numpy()
    # baseline for the denial model is the three-rule score, not recomputed here; the headline
    # comparison for denials uses the plain AUC interval of the model alone (baseline = 0.5 constant)
    denial_ci = paired_bootstrap(y_d, d["p_denial"].to_numpy(), np.full(len(d), 0.5), auc, n_boot)
    hc = {
        "auc": paired_bootstrap(high_eval["y"], high_eval["p"], high_eval["naive"], auc, n_boot),
        "top_decile_lift": paired_bootstrap(high_eval["y"], high_eval["p"], high_eval["naive"], top_decile_lift, n_boot),
    }
    return {
        "n_boot": n_boot, "interval": "95% percentile bootstrap",
        "denial_auc": {k: denial_ci[k] for k in ("model", "model_ci", "n_boot_used")},
        "high_cost": hc,
        "subgroups": {"plan": subgroup_diagnostic(d, "plan"), "age_band": subgroup_diagnostic(d, "age_band")},
        "review_flags": {"plan": review_flag_diagnostic(d, "plan"), "age_band": review_flag_diagnostic(d, "age_band")},
        "notes": ["Intervals reflect resampling of this synthetic held-out set only; they do not cover generator or real-world shift.",
                  "Subgroup rows are a diagnostic of error and calibration by group. They are not a test of fairness, and "
                  "small gaps do not show the model is fair."],
    }
