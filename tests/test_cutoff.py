import pandas as pd

from claimsiq.generate import apply_cutoff


def test_later_decisions_become_pending_and_later_submissions_are_counted_out():
    d = pd.to_datetime
    claims = pd.DataFrame({
        "claim_id": ["a", "b", "c"], "claim_status": ["paid", "denied", "paid"],
        "denial_reason": ["", "Coding error", ""], "allowed_amount": [80.0, 50.0, 90.0],
        "paid_amount": [60.0, 0.0, 70.0], "member_responsibility": [20.0, 0.0, 20.0],
        "submit_date": d(["2026-12-01", "2026-12-20", "2027-01-05"]),
        "adjudication_date": d(["2026-12-31", "2027-01-02", "2027-01-20"])})
    out, not_submitted = apply_cutoff(claims, "2026-12-31")
    assert not_submitted == 1 and list(out["claim_id"]) == ["a", "b"]
    decided, pending = out.iloc[0], out.iloc[1]
    assert decided["claim_status"] == "paid" and decided["paid_amount"] == 60.0
    assert pending["claim_status"] == "pending" and pending["denial_reason"] == ""
    assert pd.isna(pending["adjudication_date"]) and pending["submit_date"] == d("2026-12-20")
    assert (pending["allowed_amount"], pending["paid_amount"], pending["member_responsibility"]) == (0, 0, 0)


def test_built_pipeline_has_no_claim_date_past_the_cutoff_and_pending_has_no_outcome(built):
    results, con = built
    cut = results["data_cutoff"]
    last = con.execute("SELECT MAX(GREATEST(service_date, submit_date, COALESCE(adjudication_date, submit_date))) "
                       "FROM fact_claim").fetchone()[0]
    assert str(last) <= cut
    pending, with_outcome = con.execute("SELECT COUNT(*), COUNT(is_denied) FROM fact_claim WHERE is_pending = 1").fetchone()
    assert pending == results["quality"]["pending_claims"] > 0 and with_outcome == 0
    assert max(r["month"] for r in results["forecast"]["forecast"]) <= cut[:7]
