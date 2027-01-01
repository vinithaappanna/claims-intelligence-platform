import duckdb
import pytest

from claimsiq import pipeline, quality


@pytest.fixture
def mart():
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE member_months AS SELECT DATE '2025-01-01' AS month, plan FROM (VALUES ('HMO'), ('PPO'), ('EPO')) t(plan);
            CREATE TABLE fact_claim AS
            SELECT DATE '2025-01-01' AS service_month, plan, 0 AS is_denied,
                   120.00 AS billed_amount, 100.00 AS allowed_amount, 90.00 AS paid_amount
            FROM (VALUES ('HMO'), ('PPO')) t(plan);
            CREATE TABLE mart_monthly_plan AS
            SELECT month, plan, 1 AS member_months, (plan != 'EPO')::INT AS claims, 0 AS denied_claims,
                   CASE WHEN plan = 'EPO' THEN 0.00 ELSE 120.00 END AS billed,
                   CASE WHEN plan = 'EPO' THEN 0.00 ELSE 100.00 END AS allowed,
                   CASE WHEN plan = 'EPO' THEN 0.00 ELSE 90.00 END AS paid
            FROM member_months;
        """)
        yield con


def test_monthly_mart_accepts_an_enrolled_bucket_without_claims(mart):
    assert quality.monthly_mart_mismatch_count(mart) == 0


def test_monthly_mart_checks_cent_totals_local_to_each_plan(mart):
    mart.execute("UPDATE mart_monthly_plan SET paid = paid + CASE WHEN plan = 'HMO' THEN 0.01 ELSE -0.01 END WHERE plan IN ('HMO', 'PPO')")
    assert mart.execute('SELECT SUM(paid) FROM mart_monthly_plan').fetchone()[0] == 180
    assert quality.monthly_mart_mismatch_count(mart) == 2


@pytest.mark.parametrize('mutation', [
    "DELETE FROM mart_monthly_plan WHERE plan = 'EPO'",
    "INSERT INTO mart_monthly_plan SELECT * FROM mart_monthly_plan WHERE plan = 'PPO'",
    "UPDATE mart_monthly_plan SET denied_claims = 1 WHERE plan = 'PPO'",
    "UPDATE mart_monthly_plan SET member_months = NULL WHERE plan = 'PPO'",
])
def test_monthly_mart_rejects_missing_duplicate_and_changed_rows(mart, mutation):
    mart.execute(mutation)
    assert quality.monthly_mart_mismatch_count(mart) == 1


def test_failed_quality_gate_preserves_previous_dashboard_and_report(monkeypatch, tmp_path):
    from unittest.mock import Mock

    dashboard = tmp_path / 'index.html'
    report = tmp_path / 'results.json'
    for path in (dashboard, report):
        path.write_text('prior publication')
    con = Mock()
    feature_builder = Mock()
    monkeypatch.setattr(pipeline, 'REPORTS_DIR', tmp_path)
    monkeypatch.setattr(pipeline.generate, 'generate', lambda cfg: {})
    monkeypatch.setattr(pipeline.ingest, 'write_raw', lambda *args: None)
    monkeypatch.setattr(pipeline.contracts, 'enforce', lambda *args: {})
    monkeypatch.setattr(pipeline.ingest, 'run_etl', lambda *args: con)
    monkeypatch.setattr(pipeline.models, 'denial_features', feature_builder)
    monkeypatch.setattr(quality, 'quality_report', lambda con, cutoff: {'gates': [{'gate': 'Monthly mart', 'passed': False}]})
    with pytest.raises(quality.QualityGateError, match='Monthly mart'):
        pipeline.main(['--out', str(dashboard)])
    for path in (dashboard, report):
        assert path.read_text() == 'prior publication'
    feature_builder.assert_not_called()
    con.close.assert_called_once()
