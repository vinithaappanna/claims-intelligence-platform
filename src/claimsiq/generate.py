"""Synthetic claims generator with hidden structure the pipeline has to find.

Nothing here is real. Members, providers and claims are random draws, shaped so that
the analytics have something true to discover:

* utilization and cost rise with chronic-condition burden and age,
* a handful of providers bill high and carry sloppy paperwork,
* denials come from causes (missing prior auth, out-of-network, late filing,
  duplicates, coding) rather than coin flips,
* spend drifts upward over time with winter seasonality,
* a small share of raw rows is corrupted so the data-quality layer has real work.

The generator returns the clean ground truth plus the corrupted "raw" extract that the
ETL sees, and the exact list of injected defects so tests can check the DQ layer.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import PLANS, REGIONS, GenConfig

CONDITIONS = ("diabetes", "chf", "copd", "hypertension", "depression", "autoimmune")
SPECIALTIES = ("primary_care", "emergency", "radiology", "laboratory", "surgery",
               "behavioral_health", "physical_therapy", "infusion")

# code, description, category, specialty, base allowed $, base weight, prior-auth probability
PROCEDURES = [
    ("99213", "Office visit, established, moderate", "evaluation", "primary_care", 110, 10.0, 0.0),
    ("99214", "Office visit, established, high", "evaluation", "primary_care", 165, 6.0, 0.0),
    ("99283", "ED visit, moderate severity", "emergency", "emergency", 520, 0.5, 0.0),
    ("99285", "ED visit, high severity", "emergency", "emergency", 1100, 0.25, 0.0),
    ("99223", "Inpatient admission, high", "inpatient", "emergency", 1850, 0.2, 0.1),
    ("93000", "Electrocardiogram", "diagnostic", "primary_care", 60, 1.6, 0.0),
    ("71046", "Chest X-ray, 2 views", "imaging", "radiology", 95, 1.5, 0.0),
    ("70553", "MRI brain with and without contrast", "imaging", "radiology", 1450, 0.5, 0.85),
    ("73721", "MRI knee without contrast", "imaging", "radiology", 1200, 0.6, 0.8),
    ("74177", "CT abdomen and pelvis with contrast", "imaging", "radiology", 1300, 0.5, 0.7),
    ("80053", "Comprehensive metabolic panel", "lab", "laboratory", 25, 6.0, 0.0),
    ("85025", "Complete blood count", "lab", "laboratory", 18, 5.0, 0.0),
    ("83036", "Hemoglobin A1c", "lab", "laboratory", 30, 2.0, 0.0),
    ("27447", "Total knee replacement", "surgery", "surgery", 14500, 0.12, 0.95),
    ("47562", "Laparoscopic cholecystectomy", "surgery", "surgery", 8500, 0.12, 0.9),
    ("90837", "Psychotherapy, 60 min", "behavioral", "behavioral_health", 160, 2.2, 0.0),
    ("97110", "Therapeutic exercise (PT)", "rehab", "physical_therapy", 95, 3.0, 0.25),
    ("J1745", "Infliximab injection", "infusion", "infusion", 4200, 0.02, 0.98),
]
PROC_DF = pd.DataFrame(PROCEDURES, columns=["procedure_code", "description", "category", "specialty",
                                             "base_allowed", "weight", "pa_prob"])

# Condition effects: multiplier on a procedure's selection weight
COND_BOOST = {
    "diabetes": {"83036": 6.0, "99214": 1.6, "80053": 1.8},
    "chf": {"93000": 4.0, "99223": 6.0, "99285": 3.0, "71046": 2.0},
    "copd": {"71046": 3.5, "99283": 2.0, "99223": 3.0},
    "hypertension": {"93000": 1.6, "80053": 1.5, "99214": 1.3},
    "depression": {"90837": 5.0},
    "autoimmune": {"J1745": 90.0, "99214": 1.4, "73721": 1.5},
}
DIAGNOSIS = {  # one illustrative primary diagnosis per category/condition (not authoritative coding)
    "evaluation": "Z00.00", "emergency": "R07.9", "inpatient": "I50.9", "diagnostic": "I10",
    "imaging": "M25.561", "lab": "E11.9", "surgery": "M17.11", "behavioral": "F32.A",
    "rehab": "M54.5", "infusion": "K50.90",
}
PLAN_MEMBER_SHARE = {"HMO": 0.22, "PPO": 0.38, "EPO": 0.15, "HDHP": 0.25}
PLAN_COST_SHARE = {"HMO": 0.10, "PPO": 0.20, "EPO": 0.15, "HDHP": 0.35}
PLAN_OON_PROB = {"HMO": 0.04, "PPO": 0.16, "EPO": 0.06, "HDHP": 0.12}


def _months(cfg: GenConfig) -> pd.PeriodIndex:
    return pd.period_range(cfg.start_month, periods=cfg.n_months, freq="M")


def make_members(rng: np.random.Generator, cfg: GenConfig) -> pd.DataFrame:
    n = cfg.n_members
    plan = rng.choice(PLANS, n, p=[PLAN_MEMBER_SHARE[p] for p in PLANS])
    age = np.clip(rng.gamma(shape=4.5, scale=9.5, size=n).astype(int) + 1, 0, 90)
    sex = rng.choice(["F", "M"], n, p=[0.52, 0.48])
    region = rng.choice(REGIONS, n, p=[0.24, 0.28, 0.22, 0.26])
    # condition probabilities rise with age
    age_f = np.clip((age - 20) / 60, 0, 1.2)
    base = {"diabetes": 0.04, "chf": 0.01, "copd": 0.02, "hypertension": 0.08, "depression": 0.07, "autoimmune": 0.012}
    slope = {"diabetes": 0.22, "chf": 0.10, "copd": 0.12, "hypertension": 0.38, "depression": 0.08, "autoimmune": 0.03}
    flags = {c: (rng.random(n) < base[c] + slope[c] * age_f).astype(int) for c in CONDITIONS}
    members = pd.DataFrame({"member_id": [f"M{ i:05d}" for i in range(n)], "plan": plan, "age": age,
                            "sex": sex, "region": region, **{f"has_{c}": v for c, v in flags.items()}})
    members["member_id"] = members["member_id"].str.replace(" ", "", regex=False)
    members["condition_count"] = members[[f"has_{c}" for c in CONDITIONS]].sum(axis=1)
    months = _months(cfg)
    # enrollment spans: most are enrolled throughout, ~12% leave, ~10% join late
    start_idx = np.zeros(n, dtype=int)
    end_idx = np.full(n, len(months) - 1)
    late = rng.random(n) < 0.10
    start_idx[late] = rng.integers(1, max(2, len(months) // 2), late.sum())
    leave = rng.random(n) < 0.12
    end_idx[leave] = rng.integers(len(months) // 2, len(months) - 1, leave.sum())
    members["enroll_start"] = [str(months[i]) for i in start_idx]
    members["enroll_end"] = [str(months[i]) for i in end_idx]
    return members


def make_providers(rng: np.random.Generator, cfg: GenConfig) -> pd.DataFrame:
    n = cfg.n_providers
    spec_p = np.array([0.32, 0.08, 0.10, 0.08, 0.14, 0.12, 0.10, 0.06])
    specialty = rng.choice(SPECIALTIES, n, p=spec_p / spec_p.sum())
    region = rng.choice(REGIONS, n)
    in_network = rng.random(n) < 0.86
    price = np.exp(rng.normal(0, 0.12, n))
    charge_ratio = np.exp(rng.normal(np.log(2.4), 0.12, n))
    sloppy = rng.random(n) < 0.08          # paperwork problems: late filing, missing prior auth
    upcoder = rng.random(n) < 0.05         # bills higher-severity codes more often, at higher charges
    charge_ratio = np.where(upcoder, charge_ratio * 1.45, charge_ratio)
    return pd.DataFrame({"provider_id": [f"P{i:04d}" for i in range(n)], "specialty": specialty, "region": region,
                         "in_network": in_network.astype(int), "price_index": price.round(3),
                         "charge_ratio": charge_ratio.round(3), "_sloppy": sloppy.astype(int),
                         "_upcoder": upcoder.astype(int)})


def make_claims(rng: np.random.Generator, cfg: GenConfig, members: pd.DataFrame,
                providers: pd.DataFrame) -> pd.DataFrame:
    months = _months(cfg)
    m_idx = {str(m): i for i, m in enumerate(months)}
    n_m = len(members)
    start = members["enroll_start"].map(m_idx).to_numpy()
    end = members["enroll_end"].map(m_idx).to_numpy()
    age_mult = 0.6 + np.clip(members["age"].to_numpy() / 60, 0, 1.6)
    frailty = rng.gamma(1.6, 1 / 1.6, n_m)        # persistent member-level utilization differences
    lam_member = 0.55 * age_mult * (1 + 0.55 * members["condition_count"].to_numpy()) * frailty

    rows_member, rows_month = [], []
    for mi in range(len(months)):
        active = (start <= mi) & (end >= mi)
        season = 1.0 + 0.12 * np.cos((months[mi].month - 1) / 12 * 2 * np.pi)      # winter peak
        trend = 1.0 + 0.007 * mi
        lam = lam_member * season * trend * active
        k = rng.poisson(lam)
        idx = np.repeat(np.arange(n_m), k)
        rows_member.append(idx)
        rows_month.append(np.full(idx.size, mi))
    mem_i = np.concatenate(rows_member)
    mon_i = np.concatenate(rows_month)
    n = mem_i.size

    # procedure choice per claim
    base_w = PROC_DF["weight"].to_numpy()
    codes = PROC_DF["procedure_code"].tolist()
    w = np.tile(base_w, (n_m, 1))
    for c in CONDITIONS:
        flag = members[f"has_{c}"].to_numpy()
        for code, mult in COND_BOOST[c].items():
            w[:, codes.index(code)] *= np.where(flag == 1, mult, 1.0)
    cdf = np.cumsum(w / w.sum(axis=1, keepdims=True), axis=1)
    u = rng.random(n)
    proc_i = (u[:, None] > cdf[mem_i]).sum(axis=1).clip(0, len(codes) - 1)
    proc = PROC_DF.iloc[proc_i].reset_index(drop=True)

    # provider choice: same region, matching specialty
    region_of = members["region"].to_numpy()[mem_i]
    prov_idx = np.empty(n, dtype=int)
    pr_region = providers["region"].to_numpy()
    pr_spec = providers["specialty"].to_numpy()
    for reg in sorted(set(region_of)):
        for spec in SPECIALTIES:
            sel = np.where((region_of == reg) & (proc["specialty"].to_numpy() == spec))[0]
            if sel.size == 0:
                continue
            pool = np.where((pr_region == reg) & (pr_spec == spec))[0]
            if pool.size == 0:
                pool = np.where(pr_spec == spec)[0]
            prov_idx[sel] = rng.choice(pool, sel.size)
    prov = providers.iloc[prov_idx].reset_index(drop=True)

    plan = members["plan"].to_numpy()[mem_i]
    oon_member = rng.random(n) < np.vectorize(PLAN_OON_PROB.get)(plan)
    in_network = (prov["in_network"].to_numpy() == 1) & ~oon_member
    upcoder = prov["_upcoder"].to_numpy() == 1
    sloppy = prov["_sloppy"].to_numpy() == 1

    # upcoding: evaluation visits swapped to the higher-severity code, ED moderate to high
    code = proc["procedure_code"].to_numpy().copy()
    swap = upcoder & (rng.random(n) < 0.35)
    code = np.where(swap & (code == "99213"), "99214", code)
    code = np.where(swap & (code == "99283"), "99285", code)
    proc = PROC_DF.set_index("procedure_code").loc[code].reset_index()

    trend = 1.0 + 0.006 * mon_i
    allowed = (proc["base_allowed"].to_numpy() * prov["price_index"].to_numpy() * trend
               * np.exp(rng.normal(0, 0.14, n)))
    allowed = np.where(in_network, allowed, allowed * 1.3)       # out-of-network pays more per unit
    billed = allowed * prov["charge_ratio"].to_numpy() * np.exp(rng.normal(0, 0.05, n))

    day = rng.integers(1, 28, n)
    service_date = pd.to_datetime([f"{months[i]}-{d:02d}" for i, d in zip(mon_i, day)])
    lag = np.clip(rng.gamma(2.2, 5.0, n), 1, None) + np.where(sloppy, rng.gamma(2.0, 25.0, n), 0.0)
    late_tail = rng.random(n) < 0.012
    lag = np.where(late_tail, lag + rng.uniform(90, 200, n), lag)
    submit_date = service_date + pd.to_timedelta(lag.round().astype(int), unit="D")

    pa_required = rng.random(n) < proc["pa_prob"].to_numpy()
    pa_missing_p = np.where(sloppy, 0.40, 0.12)
    pa_obtained = pa_required & (rng.random(n) >= pa_missing_p)
    pa_missing = pa_required & ~pa_obtained
    late = lag > 90
    coding_issue = rng.random(n) < (0.012 + 0.03 * upcoder)
    nec_issue = rng.random(n) < 0.015 + 0.004 * (proc["category"].to_numpy() == "imaging")

    logit = (-3.6 + 3.4 * pa_missing + 1.5 * (~in_network) + 2.8 * late + 2.4 * coding_issue + 2.1 * nec_issue
             + 0.5 * sloppy)
    p_deny = 1 / (1 + np.exp(-logit))
    denied = rng.random(n) < p_deny
    reason = np.full(n, "", dtype=object)
    # attribute reason to the strongest present cause, otherwise a generic one
    cause_order = [("Missing prior authorization", pa_missing), ("Timely filing exceeded", late),
                   ("Out-of-network provider", ~in_network), ("Coding error", coding_issue),
                   ("Medical necessity not met", nec_issue)]
    for name, mask in reversed(cause_order):
        reason = np.where(denied & mask, name, reason)
    reason = np.where(denied & (reason == ""), "Medical necessity not met", reason)

    cost_share = np.vectorize(PLAN_COST_SHARE.get)(plan)
    cost_share = np.where(in_network, cost_share, np.minimum(0.6, cost_share + 0.25))
    member_resp = allowed * cost_share
    paid = np.where(denied, 0.0, allowed - member_resp)
    member_resp = np.where(denied, 0.0, member_resp)
    adjudication_days = np.clip(rng.gamma(2.0, 6.0, n), 1, None).round().astype(int)

    claims = pd.DataFrame({
        "claim_id": [f"C{i:07d}" for i in range(n)],
        "member_id": members["member_id"].to_numpy()[mem_i],
        "provider_id": prov["provider_id"].to_numpy(),
        "service_date": service_date, "submit_date": submit_date,
        "procedure_code": code, "diagnosis_code": [DIAGNOSIS[c] for c in proc["category"]],
        "place_of_service": np.where(proc["category"].isin(["emergency", "inpatient"]), "hospital", "office"),
        "billed_amount": billed.round(2), "allowed_amount": allowed.round(2),
        "paid_amount": np.round(paid, 2), "member_responsibility": np.round(member_resp, 2),
        "in_network": in_network.astype(int), "prior_auth_required": pa_required.astype(int),
        "prior_auth_obtained": pa_obtained.astype(int),
        "claim_status": np.where(denied, "denied", "paid"), "denial_reason": reason,
        "adjudication_date": submit_date + pd.to_timedelta(adjudication_days, unit="D"),
    })
    # resubmitted duplicates: same service, new claim id, submitted later, usually denied as duplicate
    n_dup = int(0.012 * len(claims))
    src = claims.sample(n_dup, random_state=int(rng.integers(0, 2**31 - 1))).copy()
    src["claim_id"] = [f"C{len(claims) + i:07d}" for i in range(n_dup)]
    src["submit_date"] = src["submit_date"] + pd.to_timedelta(rng.integers(3, 30, n_dup), unit="D")
    src["adjudication_date"] = src["submit_date"] + pd.to_timedelta(rng.integers(3, 20, n_dup), unit="D")
    dup_denied = rng.random(n_dup) < 0.9
    src["claim_status"] = np.where(dup_denied, "denied", src["claim_status"])
    src["denial_reason"] = np.where(dup_denied, "Duplicate claim", src["denial_reason"])
    src.loc[dup_denied, ["paid_amount", "member_responsibility"]] = 0.0
    claims = pd.concat([claims, src], ignore_index=True)
    claims["service_date"] = pd.to_datetime(claims["service_date"])
    return claims.sort_values(["service_date", "claim_id"]).reset_index(drop=True)


DEFECTS = ("negative_billed", "missing_member", "future_service_date", "paid_exceeds_allowed", "duplicate_claim_id",
           "unknown_procedure")


def corrupt(rng: np.random.Generator, claims: pd.DataFrame, rate: float) -> tuple[pd.DataFrame, dict]:
    """Return a raw extract with a known number of each defect, and the defect counts.

    Each defect is applied to its own distinct rows so counts are exact and testable.
    """
    raw = claims.copy()
    raw["service_date"] = raw["service_date"].dt.strftime("%Y-%m-%d")
    raw["submit_date"] = pd.to_datetime(raw["submit_date"]).dt.strftime("%Y-%m-%d")
    raw["adjudication_date"] = pd.to_datetime(raw["adjudication_date"]).dt.strftime("%Y-%m-%d")
    n = len(raw)
    per = max(1, int(n * rate / len(DEFECTS)))
    chosen = rng.choice(n, per * len(DEFECTS), replace=False)
    groups = dict(zip(DEFECTS, np.split(chosen, len(DEFECTS))))
    raw.loc[groups["negative_billed"], "billed_amount"] = -raw.loc[groups["negative_billed"], "billed_amount"].abs()
    raw.loc[groups["missing_member"], "member_id"] = ""
    raw.loc[groups["future_service_date"], "service_date"] = "2031-01-15"
    g = groups["paid_exceeds_allowed"]
    raw.loc[g, "paid_amount"] = (raw.loc[g, "allowed_amount"] * 1.5 + 5).round(2)
    raw.loc[g, "claim_status"] = "paid"
    raw.loc[g, "denial_reason"] = ""
    raw.loc[groups["unknown_procedure"], "procedure_code"] = "XXXXX"
    dup = raw.loc[groups["duplicate_claim_id"]].copy()       # exact repeated rows of the same claim id
    raw = pd.concat([raw, dup], ignore_index=True)
    counts = {k: int(len(v)) for k, v in groups.items()}
    return raw, counts


def apply_cutoff(claims: pd.DataFrame, cutoff: str) -> tuple[pd.DataFrame, int]:
    """The extract as it would look on `cutoff`. No date is moved.

    A claim decided after the cut-off is kept and shown as pending: no decision date, no
    denial reason and no allowed, paid or member amounts (stored as 0, meaning not yet known).
    A service not yet submitted by the cut-off cannot be in a claims extract, so it is left
    out and counted. Returns the claims and that count.
    """
    limit = pd.Timestamp(cutoff)
    submitted = claims["submit_date"] <= limit
    out = claims[submitted].reset_index(drop=True)
    pending = out["adjudication_date"] > limit
    out.loc[pending, "claim_status"] = "pending"
    out.loc[pending, "denial_reason"] = ""
    out.loc[pending, ["allowed_amount", "paid_amount", "member_responsibility"]] = 0.0
    out.loc[pending, "adjudication_date"] = pd.NaT
    return out, int((~submitted).sum())


def generate(cfg: GenConfig):
    rng = np.random.default_rng(cfg.seed)
    members = make_members(rng, cfg)
    providers = make_providers(rng, cfg)
    claims = make_claims(rng, cfg, members, providers)
    claims, not_submitted = apply_cutoff(claims, cfg.data_cutoff)
    raw, defects = corrupt(rng, claims, cfg.dirty_rate)
    return {"members": members, "providers": providers, "claims_clean": claims, "claims_raw": raw,
            "procedures": PROC_DF, "defects": defects,
            "not_submitted_at_cutoff": not_submitted}
