import duckdb
import pytest

from claimsiq import insights


def _con(members, claims):
    """members: (id, plan, age, conditions); claims: (member, allowed, paid). One enrolled month."""
    con = duckdb.connect()
    con.execute("CREATE TABLE dim_member (member_id VARCHAR, plan VARCHAR, age INT, condition_count INT)")
    con.executemany("INSERT INTO dim_member VALUES (?,?,?,?)", members)
    con.execute("CREATE TABLE member_months AS SELECT member_id, plan, DATE '2026-01-01' AS month FROM dim_member")
    con.execute("CREATE TABLE fact_claim (member_id VARCHAR, service_month DATE, allowed_amount DOUBLE, paid_amount DOUBLE)")
    con.executemany("INSERT INTO fact_claim VALUES (?, DATE '2026-01-01', ?, ?)", claims)
    return con


def test_a_gap_explained_by_mix_disappears():
    # HMO is mostly young, PPO mostly old; cost depends only on age, not on plan
    members = [("a", "HMO", 25, 0), ("b", "HMO", 25, 0), ("c", "HMO", 70, 0),
               ("d", "PPO", 25, 0), ("e", "PPO", 70, 0), ("f", "PPO", 70, 0)]
    claims = [(m, 100.0 if age == 25 else 400.0, 50.0) for m, _, age, _ in members]
    rows = insights.risk_adjusted_plans(_con(members, claims), replicates=50)["rows"]
    assert [r["allowed_pmpm"] for r in rows] == [200.0, 300.0]
    assert [r["observed_to_expected"] for r in rows] == [1.0, 1.0]
    assert [r["adjusted_allowed_pmpm"] for r in rows] == [250.0, 250.0]


def test_a_gap_within_the_same_cell_remains():
    members = [("a", "HMO", 40, 1), ("b", "PPO", 40, 1), ("c", "PPO", 40, 5)]
    rows = insights.risk_adjusted_plans(_con(members, [("a", 100.0, 80.0), ("b", 300.0, 200.0)]), replicates=50)["rows"]
    # the (35-49, 1 condition) cell averages 200; member c has its own cell with no spend
    assert [r["observed_to_expected"] for r in rows] == [0.5, 1.5]
    assert rows[1]["expected_allowed_pmpm"] == 100.0


def test_built_pipeline_reconciles_and_is_deterministic(built):
    results, con = built
    ra = results["risk_adjusted_plans"]
    assert insights.risk_adjusted_plans(con, seed=11) == ra
    observed = sum(r["allowed_pmpm"] * r["member_months"] for r in ra["rows"])
    expected = sum(r["expected_allowed_pmpm"] * r["member_months"] for r in ra["rows"])
    assert observed == pytest.approx(expected, rel=1e-4)
    window = sorted({r["month"] for r in results["monthly"]})[-12:]
    for row in ra["rows"]:
        monthly = [r for r in results["monthly"] if r["plan"] == row["plan"] and r["month"] in window]
        assert sum(r["member_months"] for r in monthly) == row["member_months"]
        assert sum(r["paid"] for r in monthly) / row["member_months"] == pytest.approx(row["paid_pmpm"], abs=0.01)
        assert row["low"] <= row["observed_to_expected"] <= row["high"]
