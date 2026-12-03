import pandas as pd

from claimsiq import incremental as inc


def df(rows):
    cols = ["claim_id", "member_id", "submit_date", "claim_status", "paid_amount", "denial_reason", "adjudication_date"]
    return pd.DataFrame(rows, columns=cols, dtype=str)


A = ["C0000001", "M1", "2025-01-05", "paid", "100.0", "", "2025-01-20"]
B = ["C0000002", "M2", "2025-01-06", "denied", "0", "auth", "2025-01-21"]


def test_new_then_replay_is_a_no_op():
    con = inc.new_ledger()
    first = inc.apply_batch(con, df([A, B]), "b1")
    assert (first["new"], first["revised"], first["unchanged"]) == (2, 0, 0)
    again = inc.apply_batch(con, df([A, B]), "b1-replay")
    assert (again["new"], again["revised"], again["unchanged"]) == (0, 0, 2)
    assert con.execute("SELECT count(*) FROM loaded_claims").fetchone()[0] == 2


def test_revision_replaces_row_and_counts():
    con = inc.new_ledger()
    inc.apply_batch(con, df([A, B]), "b1")
    changed = A[:4] + ["90.0"] + A[5:]
    out = inc.apply_batch(con, df([changed]), "fix")
    assert out["revised"] == 1 and out["new"] == 0
    assert con.execute("SELECT paid_amount FROM loaded_claims WHERE claim_id='C0000001'").fetchone()[0] == "90.0"
    assert con.execute("SELECT count(*) FROM loaded_claims").fetchone()[0] == 2
    assert con.execute("SELECT revisions, last_batch FROM ledger WHERE claim_id='C0000001'").fetchone() == (1, "fix")


def test_duplicate_inside_batch_first_wins():
    con = inc.new_ledger()
    dup = A[:4] + ["5.0"] + A[5:]
    out = inc.apply_batch(con, df([A, dup]), "b1")
    assert out["duplicate_in_batch"] == 1 and out["new"] == 1
    assert con.execute("SELECT paid_amount FROM loaded_claims").fetchone()[0] == "100.0"


def test_monthly_batches_and_unparseable_bucket():
    bad = ["C0000003", "M3", "not-a-date", "paid", "1", "", ""]
    names = [m for m, _ in inc.monthly_batches(df([A, B, bad]))]
    assert names == ["2025-01", "unparseable"]


def test_demo_run_on_generated_extract(small_cfg, tmp_path):
    from claimsiq import generate, ingest
    ingest.write_raw(generate.generate(small_cfg), tmp_path)
    out = inc.run(tmp_path)
    assert out["replay"]["new"] == 0 and out["replay"]["revised"] == 0
    assert out["same_claim_ids_as_full_load"] and out["claims_revised"] > 0
