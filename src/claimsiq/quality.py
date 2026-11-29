"""Data-quality report: what was rejected and why, plus reconciliation and a pass/fail gate list.

Gates are checked on the clean fact table; reject counts come from the staging verdicts.
"""
from __future__ import annotations

import duckdb

RULE_DESCRIPTIONS = {
    "duplicate_claim_id": "Same claim id appears more than once in the extract (later copies rejected)",
    "missing_member": "member_id blank",
    "unparseable_date": "service or submit date is not a valid date",
    "future_service_date": "service date after the end of the data window",
    "negative_billed": "billed amount negative or not numeric",
    "paid_exceeds_allowed": "paid amount larger than allowed amount",
    "unknown_procedure": "procedure code not in the procedure dimension",
    "orphan_member": "member_id not in the member dimension",
    "orphan_provider": "provider_id not in the provider dimension",
}


def quality_report(con: duckdb.DuckDBPyConnection) -> dict:
    raw_rows = con.execute("SELECT COUNT(*) FROM raw_claims").fetchone()[0]
    clean_rows = con.execute("SELECT COUNT(*) FROM fact_claim").fetchone()[0]
    rejects = con.execute("SELECT dq_reason, COUNT(*), COALESCE(SUM(ABS(billed_amount)), 0) FROM dq_rejects "
                          "GROUP BY 1 ORDER BY 2 DESC, 1").fetchall()
    rules = [{"rule": r, "description": RULE_DESCRIPTIONS.get(r, ""), "rows": n, "billed_dollars": round(d, 2)}
             for r, n, d in rejects]
    reject_rows = sum(r["rows"] for r in rules)

    def scalar(sql: str) -> int:
        return int(con.execute(sql).fetchone()[0])

    gates = [
        ("Row reconciliation: raw = clean + rejected", raw_rows == clean_rows + reject_rows),
        ("No duplicate claim ids in fact_claim", scalar("SELECT COUNT(*) - COUNT(DISTINCT claim_id) FROM fact_claim") == 0),
        ("No negative amounts in fact_claim", scalar("SELECT COUNT(*) FROM fact_claim WHERE billed_amount < 0 OR allowed_amount < 0 OR paid_amount < 0") == 0),
        ("Paid never exceeds allowed", scalar("SELECT COUNT(*) FROM fact_claim WHERE paid_amount > allowed_amount + 0.01") == 0),
        ("Allowed never exceeds billed (rounding tolerance)", scalar("SELECT COUNT(*) FROM fact_claim WHERE allowed_amount > billed_amount + 0.01") == 0),
        ("Denied claims pay zero", scalar("SELECT COUNT(*) FROM fact_claim WHERE is_denied = 1 AND paid_amount > 0") == 0),
        ("Every denied claim has a reason", scalar("SELECT COUNT(*) FROM fact_claim WHERE is_denied = 1 AND denial_reason IS NULL") == 0),
        ("Every claim maps to an enrolled member-month",
         scalar("SELECT COUNT(*) FROM fact_claim f LEFT JOIN member_months mm ON mm.member_id = f.member_id AND mm.month = f.service_month WHERE mm.member_id IS NULL") == 0),
        ("Reject rate under 2%", reject_rows / raw_rows < 0.02),
    ]
    return {"raw_rows": raw_rows, "clean_rows": clean_rows, "rejected_rows": reject_rows,
            "reject_rate": round(reject_rows / raw_rows, 5), "rules": rules,
            "gates": [{"gate": g, "passed": bool(ok)} for g, ok in gates],
            "all_passed": all(ok for _g, ok in gates)}
