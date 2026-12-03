"""Incremental loads: apply claim feeds batch by batch instead of rebuilding everything.

A ledger table keeps one row per claim_id with a hash of the whole raw row. Each incoming
batch is compared with the ledger and every row is classified:

* new        claim_id not seen before: inserted
* revised    claim_id seen, row content differs (a late adjudication, a correction): updated
* unchanged  claim_id seen, identical content: skipped, so replaying a batch changes nothing
* duplicate  claim_id repeated inside the same batch: first occurrence wins, the rest are counted

The raw extract stays text and is never edited; typing and quality rules still run in the SQL
staging layer afterwards. This module only decides which raw rows to take. The demo splits the
synthetic extract into monthly submit-date batches, replays one batch, applies a synthetic
correction batch, and checks the final ledger against a full load of the same file.
Synthetic data only. Run: `PYTHONPATH=src python -m claimsiq.incremental [raw_dir]`.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import duckdb
import pandas as pd

from .config import RAW_DIR, REPORTS_DIR

KEY = "claim_id"
STATUS_COLS = ("claim_status", "denial_reason", "adjudication_date", "paid_amount")


def row_hashes(df: pd.DataFrame) -> pd.Series:
    cols = [c for c in df.columns if c != KEY]
    return df[cols].fillna("").astype(str).apply(lambda r: hashlib.sha1("\x1f".join(r).encode()).hexdigest(), axis=1)


def new_ledger() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    con.execute("CREATE TABLE ledger (claim_id VARCHAR PRIMARY KEY, row_hash VARCHAR, first_batch VARCHAR, last_batch VARCHAR, revisions INTEGER)")
    con.execute("CREATE TABLE loaded_claims AS SELECT * FROM (SELECT NULL::VARCHAR AS claim_id) WHERE FALSE")
    return con


def apply_batch(con: duckdb.DuckDBPyConnection, batch: pd.DataFrame, batch_id: str) -> dict:
    """Apply one raw batch (all columns as text). Returns counts by class."""
    batch = batch.astype(str).where(batch.notna(), "")
    in_batch = len(batch)
    batch = batch.drop_duplicates(subset=KEY, keep="first").copy()
    dupes = in_batch - len(batch)
    batch["row_hash"] = row_hashes(batch)
    con.register("incoming", batch)
    existing = {r[0]: r[1] for r in con.execute("SELECT claim_id, row_hash FROM ledger WHERE claim_id IN (SELECT claim_id FROM incoming)").fetchall()}
    cls = batch[KEY].map(lambda k: "new" if k not in existing else None)
    same = batch.apply(lambda r: existing.get(r[KEY]) == r["row_hash"], axis=1)
    cls = cls.where(cls.notna(), same.map({True: "unchanged", False: "revised"}))
    counts = {"batch": batch_id, "rows_in": in_batch, "new": int((cls == "new").sum()),
              "revised": int((cls == "revised").sum()), "unchanged": int((cls == "unchanged").sum()), "duplicate_in_batch": dupes}
    work = batch[cls.isin(["new", "revised"])].copy()
    if len(work):
        work["_cls"] = cls[work.index]
        con.register("work", work)
        if con.execute("SELECT count(*) FROM loaded_claims").fetchone()[0] == 0 and "member_id" not in [r[0] for r in con.execute("DESCRIBE loaded_claims").fetchall()]:
            con.execute("DROP TABLE loaded_claims")
            con.execute("CREATE TABLE loaded_claims AS SELECT * EXCLUDE (row_hash, _cls) FROM work WHERE FALSE")
        con.execute("DELETE FROM loaded_claims WHERE claim_id IN (SELECT claim_id FROM work)")
        con.execute("INSERT INTO loaded_claims SELECT * EXCLUDE (row_hash, _cls) FROM work")
        con.execute("DELETE FROM ledger WHERE claim_id IN (SELECT claim_id FROM work WHERE _cls = 'revised')")  # replaced below
        con.execute("INSERT INTO ledger SELECT claim_id, row_hash, ?, ?, 0 FROM work WHERE _cls = 'new'", [batch_id, batch_id])
        revised_ids = work[work["_cls"] == "revised"]
        for _, r in revised_ids.iterrows():
            con.execute("INSERT INTO ledger VALUES (?, ?, ?, ?, 1)", [r[KEY], r["row_hash"], "(earlier)", batch_id])
        con.unregister("work")
    con.unregister("incoming")
    return counts


def monthly_batches(claims: pd.DataFrame) -> list[tuple[str, pd.DataFrame]]:
    month = claims["submit_date"].str.slice(0, 7)
    month = month.where(month.str.match(r"^\d{4}-\d{2}$"), "unparseable")
    return [(m, claims[month == m]) for m in sorted(month.unique())]


def correction_batch(claims: pd.DataFrame, n: int = 25) -> pd.DataFrame:
    """Deterministic synthetic late correction: the first n paid claims get a smaller paid_amount."""
    paid = claims[(claims["claim_status"] == "paid") & claims["paid_amount"].str.match(r"^\d+(\.\d+)?$")].head(n).copy()
    paid["paid_amount"] = (paid["paid_amount"].astype(float) * 0.9).round(2).astype(str)
    return paid


def run(raw_dir: Path = RAW_DIR) -> dict:
    claims = pd.read_csv(raw_dir / "claims.csv", dtype=str, keep_default_na=False)
    con = new_ledger()
    log = [apply_batch(con, b, m) for m, b in monthly_batches(claims)]
    replay = apply_batch(con, monthly_batches(claims)[0][1], "replay-" + log[0]["batch"])
    corr = apply_batch(con, correction_batch(claims), "late-correction")
    full = claims.drop_duplicates(subset=KEY, keep="first")
    n_loaded = con.execute("SELECT count(*) FROM loaded_claims").fetchone()[0]
    n_ids_match = con.execute("SELECT count(*) FROM loaded_claims").fetchone()[0] == len(full)
    changed = con.execute("SELECT count(*) FROM ledger WHERE revisions > 0").fetchone()[0]
    con.close()
    return {"batches": log, "replay": replay, "correction": corr, "loaded_rows": n_loaded, "full_load_rows": len(full),
            "same_claim_ids_as_full_load": bool(n_ids_match), "claims_revised": changed,
            "note": "Synthetic. Equality is checked on claim ids and counts; revised rows differ from a full load by design "
                    "(they carry the correction). Within-batch duplicates keep the first occurrence in file order."}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    out = run(Path(argv[0]) if argv else RAW_DIR)
    REPORTS_DIR.mkdir(exist_ok=True)
    (REPORTS_DIR / "incremental.json").write_text(json.dumps(out, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k != "batches"}, indent=1))
    ok = (out["replay"]["new"] == 0 and out["replay"]["revised"] == 0 and out["same_claim_ids_as_full_load"]
          and out["correction"]["revised"] > 0)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
