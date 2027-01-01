"""Data-quality report: what was rejected and why, plus reconciliation and a pass/fail gate list.

Gates reconcile staging, the clean fact table, and the monthly dashboard mart.
"""
from __future__ import annotations

import duckdb

from .config import GEN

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



def monthly_mart_mismatch_count(con: duckdb.DuckDBPyConnection) -> int:
    """Count plan-months where the mart grain, claim counts, or cent totals disagree."""
    return con.execute("""
        WITH enrolled AS (
          SELECT month, plan, COUNT(*) AS member_months FROM member_months GROUP BY 1, 2
        ), facts AS (
          SELECT service_month AS month, plan, COUNT(*) AS claims, SUM(is_denied) AS denied_claims,
                 ROUND(SUM(billed_amount), 2) AS billed, ROUND(SUM(allowed_amount), 2) AS allowed,
                 ROUND(SUM(paid_amount), 2) AS paid
          FROM fact_claim GROUP BY 1, 2
        ), expected AS (
          SELECT month, plan, enrolled.member_months, COALESCE(facts.claims, 0) AS claims,
                 COALESCE(facts.denied_claims, 0) AS denied_claims, COALESCE(facts.billed, 0) AS billed,
                 COALESCE(facts.allowed, 0) AS allowed, COALESCE(facts.paid, 0) AS paid
          FROM enrolled FULL OUTER JOIN facts USING (month, plan)
        ), actual AS (
          SELECT month, plan, COUNT(*) AS row_count, MAX(member_months) AS member_months,
                 MAX(claims) AS claims, MAX(denied_claims) AS denied_claims,
                 ROUND(MAX(billed), 2) AS billed, ROUND(MAX(allowed), 2) AS allowed, ROUND(MAX(paid), 2) AS paid
          FROM mart_monthly_plan GROUP BY 1, 2
        )
        SELECT COUNT(*) FROM expected e FULL OUTER JOIN actual a USING (month, plan)
        WHERE a.row_count IS DISTINCT FROM 1 OR e.member_months IS NULL
           OR e.member_months IS DISTINCT FROM a.member_months OR e.claims IS DISTINCT FROM a.claims
           OR e.denied_claims IS DISTINCT FROM a.denied_claims OR e.billed IS DISTINCT FROM a.billed
           OR e.allowed IS DISTINCT FROM a.allowed OR e.paid IS DISTINCT FROM a.paid
    """).fetchone()[0]


class QualityGateError(RuntimeError):
    """Raised before model training and publication when a quality gate fails."""


def enforce(report: dict) -> None:
    failed = [g['gate'] for g in report['gates'] if not g['passed']]
    if failed:
        raise QualityGateError('Failed quality gates: ' + '; '.join(failed))


def quality_report(con: duckdb.DuckDBPyConnection, cutoff: str = GEN.data_cutoff) -> dict:
    raw_rows = con.execute("SELECT COUNT(*) FROM raw_claims").fetchone()[0]
    clean_rows = con.execute("SELECT COUNT(*) FROM fact_claim").fetchone()[0]
    rejects = con.execute("SELECT dq_reason, COUNT(*), COALESCE(SUM(ABS(billed_amount)), 0) FROM dq_rejects "
                          "GROUP BY 1 ORDER BY 2 DESC, 1").fetchall()
    rules = [{"rule": r, "description": RULE_DESCRIPTIONS.get(r, ""), "rows": n, "billed_dollars": round(d, 2)}
             for r, n, d in rejects]
    reject_rows = sum(r["rows"] for r in rules)

    def scalar(sql: str) -> int:
        return int(con.execute(sql).fetchone()[0])

    mismatch_count = monthly_mart_mismatch_count(con)
    reject_rate = reject_rows / raw_rows if raw_rows else None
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
        ("Monthly mart matches enrollment and claims by plan and service month", mismatch_count == 0),
        ("No claim date falls after the data cut-off",
         scalar(f"SELECT COUNT(*) FROM fact_claim WHERE GREATEST(service_date, submit_date, COALESCE(adjudication_date, submit_date)) > DATE '{cutoff}'") == 0),
        ("Pending claims carry no decision date, reason or payment",
         scalar("SELECT COUNT(*) FROM fact_claim WHERE is_pending = 1 AND (adjudication_date IS NOT NULL OR denial_reason IS NOT NULL OR allowed_amount <> 0 OR paid_amount <> 0)") == 0),
        ("Raw extract is nonempty and reject rate is under 2%", reject_rate is not None and reject_rate < 0.02),
    ]
    return {"raw_rows": raw_rows, "clean_rows": clean_rows, "rejected_rows": reject_rows,
            "reject_rate": round(reject_rate, 5) if reject_rate is not None else None, "rules": rules,
            "monthly_mart_mismatches": mismatch_count,
            "gates": [{"gate": g, "passed": bool(ok)} for g, ok in gates],
            "all_passed": all(ok for _g, ok in gates)}
