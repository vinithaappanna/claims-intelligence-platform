"""Feature drift between the training window and the held-out window, and per-claim reason codes.

Both are descriptions of model behavior on synthetic data:
* PSI (population stability index) compares a feature's distribution in the held-out months with
  the training months. The 0.10 and 0.25 cut-offs are a widely used rule of thumb, not a standard,
  and are labeled that way wherever they appear.
* Reason codes show which inputs, replaced one at a time by the training reference value, lower
  a claim's predicted risk the most. They describe the model's sensitivity. They are not causes
  and not a finding about the claim or the provider.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

PSI_WATCH, PSI_ACT = 0.10, 0.25   # rule-of-thumb cut-offs
_EPS = 1e-4


def _psi(a, b) -> float:
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    a = np.clip(a / a.sum(), _EPS, None)
    b = np.clip(b / b.sum(), _EPS, None)
    return float(np.sum((b - a) * np.log(b / a)))


def psi_numeric(train: pd.Series, test: pd.Series, bins: int = 10) -> float | None:
    """Training quantile bins, or exact buckets for a few distinct training values.

    Keep missing and non-finite values separate in either mode.
    """
    if train.empty or test.empty:
        return None
    tr, te = (s.to_numpy(dtype=float, na_value=np.nan) for s in (train, test))
    tr_ok, te_ok = tr[np.isfinite(tr)], te[np.isfinite(te)]

    if not len(tr_ok):
        return _psi([0, len(tr)], [len(te_ok), len(te) - len(te_ok)])
    unique, frequencies = np.unique(tr_ok, return_counts=True)
    if len(unique) == 1:
        # A single catch-all bin would miss a move away from the training value.
        value = unique[0]

        def counts(x):
            return [np.count_nonzero(x < value), np.count_nonzero(x == value), np.count_nonzero(x > value)]
    elif len(unique) <= bins:
        # Quantile edges can collapse on sparse binary or count inputs, erasing
        # changes in rare values. Keep one bucket per known value plus unseen values.
        known_counts = [np.count_nonzero(te_ok == value) for value in unique]
        return _psi(frequencies.tolist() + [0, len(tr) - len(tr_ok)],
                    known_counts + [len(te_ok) - sum(known_counts), len(te) - len(te_ok)])
    else:
        q = np.unique(np.quantile(tr_ok, np.linspace(0, 1, bins + 1)))
        edges = np.concatenate([[-np.inf], q[1:-1], [np.inf]])

        def counts(x):
            return np.histogram(x, edges)[0].tolist()

    return _psi(counts(tr_ok) + [len(tr) - len(tr_ok)], counts(te_ok) + [len(te) - len(te_ok)])


def psi_categorical(train: pd.Series, test: pd.Series) -> float | None:
    if train.empty or test.empty:
        return None
    a, b = (s.dropna().astype(str).value_counts() for s in (train, test))
    cats = sorted(set(a.index) | set(b.index))
    # A missing value is distinct from strings such as "None" or "nan".
    return _psi(a.reindex(cats, fill_value=0).tolist() + [int(train.isna().sum())],
                b.reindex(cats, fill_value=0).tolist() + [int(test.isna().sum())])


def status(psi: float | None) -> str:
    if psi is None:
        return "unavailable"
    return "act" if psi >= PSI_ACT else "watch" if psi >= PSI_WATCH else "stable"


def _outside_training(train: pd.Series, test: pd.Series, kind: str) -> tuple[int | None, int]:
    """Held-out values beyond the numeric range or outside training categories."""
    if kind == "numeric":
        a, b = (s.to_numpy(dtype=float, na_value=np.nan) for s in (train, test))
        a, b = a[np.isfinite(a)], b[np.isfinite(b)]
        outside = np.count_nonzero((b < a.min()) | (b > a.max())) if len(a) else None
    else:
        a, b = (s.dropna().astype(str) for s in (train, test))
        outside = (~b.isin(a.unique())).sum() if len(a) else None
    return int(outside) if outside is not None and len(b) else None, len(b)


def drift_table(train: pd.DataFrame, test: pd.DataFrame, numeric: list[str], categorical: list[str],
                labels: dict[str, str] | None = None) -> list[dict]:
    """One row per feature, highest PSI first; unavailable comparisons last."""
    def missing_share(series, kind):
        if series.empty:
            return None
        mask = (~np.isfinite(series.to_numpy(dtype=float, na_value=np.nan))
                if kind == "numeric" else series.isna())
        return float(mask.mean())

    labels = labels or {}
    rows = []
    for kind, columns, measure in (("numeric", numeric, psi_numeric), ("categorical", categorical, psi_categorical)):
        for c in columns:
            v = measure(train[c], test[c])
            outside, present = _outside_training(train[c], test[c], kind)
            rows.append({"feature": labels.get(c, c), "kind": kind, "psi": None if v is None else round(v, 4),
                         "status": status(v),
                         "train_missing_share": missing_share(train[c], kind),
                         "held_out_missing_share": missing_share(test[c], kind),
                         "held_out_present": present, "held_out_outside_training": outside,
                         "held_out_outside_training_share": outside / present if outside is not None else None})
    return sorted(rows, key=lambda r: (r["psi"] is None, -(r["psi"] or 0), r["feature"]))


def drift_by_service_month(train: pd.DataFrame, held_out: pd.DataFrame,
                           numeric: list[str], categorical: list[str],
                           labels: dict[str, str] | None = None) -> list[dict]:
    """Compare each held-out month against the same training reference."""
    return [{"month": pd.Timestamp(month).strftime("%Y-%m"), "claims": len(cohort),
             "rows": drift_table(train, cohort, numeric, categorical, labels)}
            for month, cohort in held_out.groupby("service_month", sort=True, observed=True)]


def reason_codes(predict, frame: pd.DataFrame, reference: dict, columns: list[str],
                 labels: dict[str, str] | None = None, top: int = 3, min_drop: float = 0.005) -> list[list[dict]]:
    """For each row, the inputs whose replacement by `reference[col]` lowers predicted risk most.

    `predict(frame) -> array of probabilities`. Only drops of at least `min_drop` (absolute probability)
    are listed, so a claim with no single dominant input gets an empty list rather than noise.
    """
    labels = labels or {}
    base = np.asarray(predict(frame), dtype=float)
    drops = {}
    for c in columns:
        alt = frame.copy()
        alt[c] = reference[c]
        drops[c] = base - np.asarray(predict(alt), dtype=float)
    def display_value(value):
        if pd.isna(value):
            return None
        if isinstance(value, np.generic):
            value = value.item()
        return None if isinstance(value, float) and not np.isfinite(value) else value

    out = []
    for i in range(len(frame)):
        ranked = sorted(((c, float(drops[c][i])) for c in columns), key=lambda kv: (-kv[1], kv[0]))
        out.append([{"feature": labels.get(c, c), "risk_drop_pp": round(d * 100, 1),
                     "input_value": display_value(frame[c].iloc[i]),
                     "training_reference": display_value(reference[c])}
                    for c, d in ranked[:top] if d >= min_drop])
    return out
