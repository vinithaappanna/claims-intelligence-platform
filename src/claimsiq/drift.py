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


def psi_numeric(train: pd.Series, test: pd.Series, bins: int = 10) -> float:
    """PSI with bin edges from the training quantiles. Constant or empty inputs give 0.0."""
    tr, te = train.dropna().to_numpy(float), test.dropna().to_numpy(float)
    if len(tr) == 0 or len(te) == 0:
        return 0.0
    q = np.unique(np.quantile(tr, np.linspace(0, 1, bins + 1)))
    edges = np.concatenate([[-np.inf], q[1:-1], [np.inf]])   # interior training quantiles; constant input gives one bin
    a = np.histogram(tr, edges)[0] / len(tr)
    b = np.histogram(te, edges)[0] / len(te)
    a, b = np.clip(a, _EPS, None), np.clip(b, _EPS, None)
    return float(np.sum((b - a) * np.log(b / a)))


def psi_categorical(train: pd.Series, test: pd.Series) -> float:
    cats = sorted(set(train.dropna().astype(str)) | set(test.dropna().astype(str)))
    if not len(train.dropna()) or not len(test.dropna()):
        return 0.0
    a = train.astype(str).value_counts(normalize=True).reindex(cats, fill_value=0).to_numpy()
    b = test.astype(str).value_counts(normalize=True).reindex(cats, fill_value=0).to_numpy()
    a, b = np.clip(a, _EPS, None), np.clip(b, _EPS, None)
    return float(np.sum((b - a) * np.log(b / a)))


def status(psi: float) -> str:
    return "act" if psi >= PSI_ACT else "watch" if psi >= PSI_WATCH else "stable"


def drift_table(train: pd.DataFrame, test: pd.DataFrame, numeric: list[str], categorical: list[str],
                labels: dict[str, str] | None = None) -> list[dict]:
    """One row per feature, highest PSI first (ties by name for determinism)."""
    labels = labels or {}
    rows = []
    for c in numeric:
        v = psi_numeric(train[c], test[c])
        rows.append({"feature": labels.get(c, c), "kind": "numeric", "psi": round(v, 4), "status": status(v)})
    for c in categorical:
        v = psi_categorical(train[c], test[c])
        rows.append({"feature": labels.get(c, c), "kind": "categorical", "psi": round(v, 4), "status": status(v)})
    return sorted(rows, key=lambda r: (-r["psi"], r["feature"]))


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
    out = []
    for i in range(len(frame)):
        ranked = sorted(((c, float(drops[c][i])) for c in columns), key=lambda kv: (-kv[1], kv[0]))
        out.append([{"feature": labels.get(c, c), "risk_drop_pp": round(d * 100, 1)}
                    for c, d in ranked[:top] if d >= min_drop])
    return out
