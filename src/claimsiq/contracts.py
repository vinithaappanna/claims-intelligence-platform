"""Data contracts for the raw extract, checked BEFORE the ETL runs.

A contract is the agreement between the system that produces a file and the pipeline that
reads it. Two kinds of breach are treated differently:

* Structural breaches (a column missing, renamed or reordered, an empty file, a duplicate key
  in a dimension table) always fail: the ETL cannot be trusted to read the file at all.
* Row-level breaches (a bad date, a value outside an allowed list, a key that matches nothing)
  are counted per rule. The claims feed is expected to carry a small share of deliberately
  corrupted rows, which the staging layer rejects and reports, so the claims contract allows up
  to `max_bad_row_rate` of rows to breach. Dimension tables allow none.

The contract says what the file may contain. It does not prove the values are true. Synthetic data only.
Run it: `PYTHONPATH=src python -m claimsiq.contracts [raw_dir]` (exit 1 on any breach; CI runs it).
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

import pandas as pd

from .config import PLANS, RAW_DIR, REGIONS

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MONTH_RE = re.compile(r"^\d{4}-\d{2}$")
SPECIALTIES = ("behavioral_health", "emergency", "infusion", "laboratory", "physical_therapy",
               "primary_care", "radiology", "surgery")
FLAG = ("0", "1")


def _col(name, kind="str", nullable=False, enum=None, pattern=None, minimum=None):
    return {"name": name, "kind": kind, "nullable": nullable, "enum": enum, "pattern": pattern, "minimum": minimum}


CONTRACTS = {
    "claims": {
        "key": "claim_id", "max_bad_row_rate": 0.02, "min_rows": 1,
        "columns": [
            _col("claim_id", pattern=r"^C\d{7}$"), _col("member_id"), _col("provider_id"),
            _col("service_date", "date"), _col("submit_date", "date"), _col("procedure_code"),
            _col("diagnosis_code"), _col("place_of_service", enum=("hospital", "office")),
            _col("billed_amount", "number", minimum=0), _col("allowed_amount", "number", minimum=0),
            _col("paid_amount", "number", minimum=0), _col("member_responsibility", "number", minimum=0),
            _col("in_network", enum=FLAG), _col("prior_auth_required", enum=FLAG), _col("prior_auth_obtained", enum=FLAG),
            _col("claim_status", enum=("paid", "denied", "pending")),
            _col("denial_reason", nullable=True, enum=("Coding error", "Duplicate claim", "Medical necessity not met",
                                                      "Missing prior authorization", "Out-of-network provider",
                                                      "Timely filing exceeded")),
            _col("adjudication_date", "date", nullable=True),
        ],
        "references": {"member_id": "members.member_id", "provider_id": "providers.provider_id",
                       "procedure_code": "procedures.procedure_code"},
    },
    "members": {
        "key": "member_id", "max_bad_row_rate": 0.0, "min_rows": 1,
        "columns": [
            _col("member_id"), _col("plan", enum=PLANS), _col("age", "number", minimum=0),
            _col("sex", enum=("F", "M")), _col("region", enum=REGIONS),
            *[_col(c, enum=FLAG) for c in ("has_diabetes", "has_chf", "has_copd", "has_hypertension",
                                           "has_depression", "has_autoimmune")],
            _col("condition_count", "number", minimum=0), _col("enroll_start", "month"), _col("enroll_end", "month"),
        ],
        "references": {},
    },
    "providers": {
        "key": "provider_id", "max_bad_row_rate": 0.0, "min_rows": 1,
        "columns": [_col("provider_id"), _col("specialty", enum=SPECIALTIES), _col("region", enum=REGIONS),
                    _col("in_network", enum=FLAG), _col("price_index", "number", minimum=0),
                    _col("charge_ratio", "number", minimum=0)],
        "references": {},
    },
    "procedures": {
        "key": "procedure_code", "max_bad_row_rate": 0.0, "min_rows": 1,
        "columns": [_col("procedure_code"), _col("description"), _col("category"), _col("specialty", enum=SPECIALTIES),
                    _col("base_allowed", "number", minimum=0), _col("weight", "number", minimum=0),
                    _col("pa_prob", "number", minimum=0)],
        "references": {},
    },
}


def _valid_date(v: str) -> bool:
    if not DATE_RE.match(v):
        return False
    try:
        date.fromisoformat(v)
    except ValueError:
        return False
    return True


def _cell_problem(spec: dict, v: str) -> str | None:
    """None when the cell honours the column contract, else a short rule name."""
    if v == "":
        return None if spec["nullable"] else "null"
    if spec["enum"] is not None and v not in spec["enum"]:
        return "not_in_enum"
    if spec["pattern"] and not re.match(spec["pattern"], v):
        return "bad_pattern"
    kind = spec["kind"]
    if kind == "date" and not _valid_date(v):
        return "bad_date"
    if kind == "month" and not MONTH_RE.match(v):
        return "bad_month"
    if kind == "number":
        try:
            x = float(v)
        except ValueError:
            return "not_numeric"
        if x != x or (spec["minimum"] is not None and x < spec["minimum"]):
            return "below_minimum"
    return None


def check_table(name: str, df: pd.DataFrame, contract: dict, ref_values: dict[str, set] | None = None) -> dict:
    """Check one table (all cells read as text). Returns structural errors, per-rule counts and a verdict."""
    structural: list[str] = []
    want = [c["name"] for c in contract["columns"]]
    got = list(df.columns)
    if got != want:
        missing, extra = [c for c in want if c not in got], [c for c in got if c not in want]
        if missing:
            structural.append(f"missing columns: {missing}")
        if extra:
            structural.append(f"unexpected columns: {extra}")
        if not missing and not extra:
            structural.append("columns are in a different order than the contract")
    if len(df) < contract["min_rows"]:
        structural.append(f"fewer than {contract['min_rows']} rows")
    if structural:
        return {"table": name, "rows": len(df), "structural": structural, "rules": {}, "bad_rows": None,
                "bad_row_rate": None, "passed": False}
    bad = pd.Series(False, index=df.index)
    rules: dict[str, int] = {}
    for spec in contract["columns"]:
        probs = df[spec["name"]].map(lambda v: _cell_problem(spec, v))
        hit = probs.notna()
        for p, n in probs[hit].value_counts().items():
            rules[f"{spec['name']}:{p}"] = int(n)
        bad |= hit
    dup = df[contract["key"]].duplicated(keep="first")
    if dup.any():
        rules[f"{contract['key']}:duplicate_key"] = int(dup.sum())
        bad |= dup
        if contract["max_bad_row_rate"] == 0.0:
            structural.append(f"duplicate values in key {contract['key']}")
    for col, target in contract["references"].items():
        valid = (ref_values or {}).get(target, set())
        orphan = ~df[col].isin(valid) & (df[col] != "")
        if orphan.any():
            rules[f"{col}:no_match_in_{target}"] = int(orphan.sum())
            bad |= orphan
    rate = float(bad.mean()) if len(df) else 0.0
    ok = not structural and rate <= contract["max_bad_row_rate"]
    return {"table": name, "rows": len(df), "structural": structural, "rules": dict(sorted(rules.items())),
            "bad_rows": int(bad.sum()), "bad_row_rate": round(rate, 5),
            "allowed_bad_row_rate": contract["max_bad_row_rate"], "passed": ok}


def check_raw_dir(raw_dir: Path = RAW_DIR, contracts: dict = CONTRACTS) -> dict:
    tables, missing = {}, []
    for name in contracts:
        p = Path(raw_dir) / f"{name}.csv"
        if p.exists():
            tables[name] = pd.read_csv(p, dtype=str, keep_default_na=False)
        else:
            missing.append(name)
    refs = {f"{n}.{contracts[n]['key']}": set(t[contracts[n]["key"]]) for n, t in tables.items()
            if contracts[n]["key"] in t.columns}
    results = [check_table(n, t, contracts[n], refs) for n, t in tables.items()]
    results += [{"table": n, "rows": 0, "structural": ["file not found"], "rules": {}, "bad_rows": None,
                 "bad_row_rate": None, "passed": False} for n in missing]
    return {"tables": results, "all_passed": all(r["passed"] for r in results),
            "note": "Checks the shape and allowed values of the raw files. It does not show the values are true."}


class ContractBreach(RuntimeError):
    pass


def enforce(raw_dir: Path = RAW_DIR) -> dict:
    """Run the contracts; raise ContractBreach if any table breaches. Returns the report when clean."""
    rep = check_raw_dir(raw_dir)
    if not rep["all_passed"]:
        bad = [r["table"] for r in rep["tables"] if not r["passed"]]
        raise ContractBreach(f"data contract breached for: {bad}")
    return rep


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    rep = check_raw_dir(Path(argv[0]) if argv else RAW_DIR)
    for r in rep["tables"]:
        rate = "n/a" if r["bad_row_rate"] is None else f"{r['bad_row_rate']:.2%} bad rows (allowed {r['allowed_bad_row_rate']:.2%})"
        print(f"{'PASS' if r['passed'] else 'FAIL'}  {r['table']:<11} {r['rows']:>7,} rows  {rate}")
        for s in r["structural"]:
            print("   structural:", s)
        if not r["passed"]:
            for k, v in r["rules"].items():
                print(f"   {k}: {v}")
    print("contracts:", "all passed" if rep["all_passed"] else "BREACHED")
    return 0 if rep["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
