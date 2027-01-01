import json

from claimsiq import dashboard, generate
from claimsiq.config import GenConfig


def test_generator_is_deterministic():
    cfg = GenConfig(n_members=300, n_providers=80, seed=5)
    a, b = generate.generate(cfg), generate.generate(cfg)
    assert a["claims_raw"].equals(b["claims_raw"])
    assert a["defects"] == b["defects"]


def test_different_seed_changes_data():
    a = generate.generate(GenConfig(n_members=300, n_providers=80, seed=5))
    b = generate.generate(GenConfig(n_members=300, n_providers=80, seed=6))
    assert not a["claims_raw"].equals(b["claims_raw"])


def test_etl_rejects_exactly_the_injected_defects(built):
    results, _ = built
    q = results["quality"]
    found = {r["rule"]: r["rows"] for r in q["rules"]}
    assert found == q["injected_defects"]
    assert q["raw_rows"] == q["clean_rows"] + q["rejected_rows"]


def test_all_quality_gates_pass(built):
    q = built[0]["quality"]
    assert q["all_passed"], [g for g in q["gates"] if not g["passed"]]


def test_fact_table_invariants(built):
    _, con = built
    one = lambda s: con.execute(s).fetchone()[0]
    assert one("SELECT COUNT(*) - COUNT(DISTINCT claim_id) FROM fact_claim") == 0
    assert one("SELECT COUNT(*) FROM fact_claim WHERE paid_amount > allowed_amount + 0.01") == 0
    assert one("SELECT COUNT(*) FROM fact_claim WHERE is_denied = 1 AND paid_amount <> 0") == 0


def test_denial_model_beats_rules_without_leakage(built):
    d = built[0]["denial_model"]
    assert d["model"]["auc"] > d["rule_baseline"]["auc"] + 0.03
    assert d["model"]["auc"] < 0.95            # implausibly high AUC would signal target leakage
    assert "denial_reason" not in {r["feature"] for r in d["importance"]}


def test_denial_model_is_time_split(built):
    d = built[0]["denial_model"]
    assert d["train_rows"] > 0 and d["test_rows"] > 0
    assert d["test_from"] > "2025-01"


def test_high_cost_model_beats_random(built):
    assert built[0]["high_cost_model"]["lift_top_decile"] > 1.5


def test_forecast_shape(built):
    f = built[0]["forecast"]
    assert len(f["forecast"]) == 2        # two months, none past the data cut-off
    assert 0 <= f["backtest_mape"] < 0.5


def test_recommendations_are_ranked_and_assumptions_stated(built):
    recs = built[0]["recommendations"]
    assert len(recs) >= 5
    impacts = [r["annual_impact_usd"] for r in recs]
    assert impacts == sorted(impacts, reverse=True)
    assert all(r["assumption"] for r in recs)


def test_results_are_valid_json_without_nan(built):
    text = json.dumps(built[0], default=str, allow_nan=False)
    assert "NaN" not in text


def test_dashboard_embeds_results_and_tabs(built):
    html = dashboard.render(built[0])
    for tab in ("overview", "cost", "denials", "providers", "members", "models", "quality", "recs"):
        assert f"tab-{tab}" in html or f"'{tab}'" in html
    assert "Synthetic data, no PHI" in html
    assert "NaN" not in html


def test_plan_filter_data_is_consistent(built):
    """The dashboard plan selector recomputes from these rows: plan slices must add up to the total."""
    r = built[0]
    by_plan = {}
    for row in r["monthly"]:
        by_plan[row["plan"]] = by_plan.get(row["plan"], 0) + row["paid"]
    assert len(by_plan) >= 3
    assert abs(sum(by_plan.values()) - r["kpis"]["paid"]) < 1.0
    assert len({round(v) for v in by_plan.values()}) == len(by_plan)   # slices differ, so filtering changes the view


def test_dashboard_supports_plan_deep_link(built):
    assert "URLSearchParams(location.search).get('plan')" in dashboard.render(built[0])


def test_recommendations_are_scenarios_with_safety_caveats(built):
    recs = built[0]["recommendations"]
    text = " ".join(f"{r['title']} {r['action']}" for r in recs).lower()
    assert "block submission" not in text and "low-acuity emergency" not in text
    assert all(r.get("caveat") for r in recs)
    html = dashboard.render(built[0])
    assert "not collectible savings" in html and "hypothetical scenario value" in html


def test_denied_dollars_are_converted_before_sizing(built):
    _, con = built
    r = {x["id"]: x for x in built[0]["recommendations"]}
    denied_pa = con.execute("SELECT SUM(billed_amount) FROM fact_claim WHERE denial_reason='Missing prior authorization'").fetchone()[0]
    assert r["pa-precheck"]["annual_impact_usd"] < denied_pa * 0.6   # below the raw billed-dollar figure


def test_dashboard_makes_no_avoidability_claim_from_aggregates(built):
    html = dashboard.render(built[0])
    assert "points at avoidable visits" not in html
    assert "does not show whether any visit was avoidable" in html


def test_psi_is_zero_for_identical_and_large_for_shifted():
    import numpy as np
    import pandas as pd
    from claimsiq import drift
    rng = np.random.default_rng(0)
    a = pd.Series(rng.normal(0, 1, 5000))
    assert drift.psi_numeric(a, a) == 0.0
    assert drift.psi_numeric(a, pd.Series(rng.normal(0, 1, 5000))) < 0.05
    assert drift.psi_numeric(a, pd.Series(rng.normal(1.5, 1, 5000))) > drift.PSI_ACT
    assert drift.psi_numeric(pd.Series([3.0] * 50), pd.Series([3.0] * 50)) == 0.0     # constant input
    assert drift.psi_numeric(pd.Series([], dtype=float), a) is None
    c1, c2 = pd.Series(["A"] * 80 + ["B"] * 20), pd.Series(["A"] * 40 + ["B"] * 60)
    assert drift.psi_categorical(c1, c1) == 0.0 and drift.psi_categorical(c1, c2) > drift.PSI_ACT
    assert [drift.status(x) for x in (0.05, 0.1, 0.3)] == ["stable", "watch", "act"]


def test_reason_codes_rank_inputs_by_risk_drop_and_skip_small_effects():
    import numpy as np
    import pandas as pd
    from claimsiq import drift
    predict = lambda fr: 0.1 + 0.5 * (fr["a"].to_numpy() > 0) + 0.2 * (fr["b"].to_numpy() > 0) + 0.001 * (fr["c"].to_numpy() > 0)
    fr = pd.DataFrame({"a": [1, 0, 1], "b": [1, 1, 0], "c": [1, 1, 1]})
    out = drift.reason_codes(predict, fr, {"a": 0, "b": 0, "c": 0}, ["a", "b", "c"], {"a": "A"})
    assert [r["feature"] for r in out[0]] == ["A", "b"] and out[0][0]["risk_drop_pp"] == 50.0
    assert out[0][0] == {"feature": "A", "risk_drop_pp": 50.0, "input_value": 1, "training_reference": 0}
    assert [r["feature"] for r in out[1]] == ["b"]          # a is already at reference; c is under the 0.5pp floor
    assert [r["feature"] for r in out[2]] == ["A"]
    assert "c" not in {r["feature"] for rows in out for r in rows}


def test_pipeline_reports_drift_and_reason_codes_with_caveats(built):
    r = built[0]
    dr = r["denial_model"]["drift"]
    assert dr["rows"] and all(x["psi"] >= 0 for x in dr["rows"]) and "rule of thumb" in dr["note"]
    assert [x["psi"] for x in dr["rows"]] == sorted((x["psi"] for x in dr["rows"]), reverse=True)
    assert dr["training_claims"] > 0 and dr["held_out_claims"] > 0
    assert all(0 <= x[key] <= 1 for x in dr["rows"] for key in ("train_missing_share", "held_out_missing_share"))
    w = r["denial_worklist"]
    assert len(w) == 15 and all(isinstance(x["reasons"], list) and len(x["reasons"]) <= 3 for x in w)
    assert any(x["reasons"] for x in w)
    assert [x["rank"] for x in w] == list(range(1, 16))


def test_dashboard_labels_reason_codes_as_model_behavior_not_causes(built):
    from claimsiq import dashboard
    import inspect
    src = inspect.getsource(dashboard)
    assert "not causes" in src and "rule of thumb" in src


def test_psi_detects_constant_value_and_missingness_changes():
    import pandas as pd
    from claimsiq import drift

    assert drift.psi_numeric(pd.Series([3.] * 20), pd.Series([4.] * 20)) > drift.PSI_ACT
    assert drift.psi_numeric(pd.Series([3.] * 20), pd.Series([3.] * 10 + [None] * 10)) > drift.PSI_ACT
    assert drift.psi_numeric(pd.Series([None] * 20, dtype=float), pd.Series([4.] * 20)) > drift.PSI_ACT
    train = pd.Series(["nan", None] * 10)
    assert drift.psi_categorical(train, train) == 0.0
    assert drift.psi_categorical(train, pd.Series(["nan"] * 20)) > drift.PSI_ACT
    assert drift.psi_categorical(pd.Series([None] * 20), pd.Series([None] * 20)) == 0.0


def test_empty_drift_window_is_unavailable_not_stable():
    import pandas as pd
    from claimsiq import drift

    frame = pd.DataFrame({"score": [1.], "plan": ["PPO"]})
    rows = drift.drift_table(frame.iloc[:0], frame, ["score"], ["plan"])
    assert [(r["psi"], r["status"], r["train_missing_share"], r["held_out_missing_share"])
            for r in rows] == [(None, "unavailable", None, 0.0)] * 2


def test_drift_reports_missing_shares_using_all_rows_in_each_window():
    import pandas as pd
    from claimsiq import drift

    train = pd.DataFrame({"age": [1., float("inf"), None, 2.], "plan": ["PPO", "nan", None, "HMO"]})
    holdout = pd.DataFrame({"age": [3., 4.], "plan": [None, "PPO"]})
    rows = {r["feature"]: r for r in drift.drift_table(train, holdout, ["age"], ["plan"])}
    assert rows["age"]["train_missing_share"] == 0.5 and rows["age"]["held_out_missing_share"] == 0
    assert rows["plan"]["train_missing_share"] == 0.25 and rows["plan"]["held_out_missing_share"] == 0.5


def test_reason_codes_include_categorical_and_missing_reference_values():
    import json
    import numpy as np
    import pandas as pd
    from claimsiq import drift

    frame = pd.DataFrame({"plan": ["PPO"], "lag": [np.nan]})
    def predict(rows):
        return 0.1 + 0.4 * rows["plan"].eq("PPO") + 0.2 * rows["lag"].isna()
    reasons = drift.reason_codes(predict, frame, {"plan": "HMO", "lag": np.int64(5)}, ["plan", "lag"])[0]
    assert [(r["input_value"], r["training_reference"]) for r in reasons] == [("PPO", "HMO"), (None, 5)]
    json.dumps(reasons, allow_nan=False)


def test_worklist_uses_unrounded_scores_and_deterministic_tie_break_at_cutoff():
    import pandas as pd
    from claimsiq.models import rank_denial_worklist

    scored = pd.DataFrame({"claim_id": ["C", "B", "D", "A"],
                           "p_denial": [0.881232, 0.881233, 0.881234, 0.881233]})
    assert scored["p_denial"].round(4).nunique() == 1
    for rows in (scored, scored.iloc[::-1]):
        assert rank_denial_worklist(rows, limit=2)["claim_id"].tolist() == ["D", "A"]


def test_forecast_holdout_rows_match_actual_and_previous_year_pmpm(built):
    import pytest
    from datetime import date

    f = built[0]['forecast']
    by_month = {r['month']: r['pmpm'] for r in f['history']}
    heldout = f['backtest']
    assert [r['month'] for r in heldout] == list(by_month)[-f['backtest_months']:]
    for row in heldout:
        month = date.fromisoformat(row['month'] + '-01')
        prior = month.replace(year=month.year - 1).strftime('%Y-%m')
        assert row['actual'] == by_month[row['month']]
        assert row['seasonal_naive'] == by_month[prior]
    for estimate, mape in [('model', 'backtest_mape'), ('seasonal_naive', 'backtest_mape_seasonal_naive')]:
        from_rows = sum(abs(r[estimate] - r['actual']) / r['actual'] for r in heldout) / len(heldout)
        assert from_rows == pytest.approx(f[mape], abs=0.0002)  # published dollar values are rounded


def test_forecast_uses_a_calendar_year_not_twelve_rows_for_baseline():
    import duckdb
    from claimsiq.models import forecast_pmpm

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE mart_monthly_plan AS
            SELECT m AS month, 100 AS member_months, 10000 + 100 * date_part('month', m) AS paid
            FROM generate_series(DATE '2025-01-01', DATE '2026-06-01', INTERVAL 1 MONTH) t(m)
            WHERE m != DATE '2025-05-01'
        """)
        f = forecast_pmpm(con)
    assert [r['seasonal_naive'] for r in f['backtest']] == [104.0, None, 106.0]
    assert f['backtest_mape_seasonal_naive'] is None


def test_numeric_psi_detects_drift_in_rare_binary_and_unseen_values():
    import pandas as pd
    from claimsiq import drift

    train = pd.Series([0.] * 99 + [1.])
    same = pd.Series([1.] + [0.] * 99)
    shifted = pd.Series([0.] * 60 + [1.] * 40)
    unseen = pd.Series([0.] * 60 + [2.] * 40)
    assert drift.psi_numeric(train, same) == 0.0
    assert drift.psi_numeric(train, shifted) > drift.PSI_ACT
    assert drift.psi_numeric(train, unseen) > drift.PSI_ACT
    assert drift.psi_numeric(train, pd.Series([0.] * 99 + [None])) > 0


def test_drift_outside_training_distinguishes_range_novel_categories_and_missing():
    import numpy as np
    import pandas as pd
    from claimsiq import drift

    train = pd.DataFrame({'amount': [0., 10., np.nan, np.inf], 'plan': ['a', 'b', None, 'a'],
                          'no_reference': [np.nan] * 4, 'no_test_values': [1.] * 4})
    test = pd.DataFrame({'amount': [-1., 0., 5., 10., 11., np.inf], 'plan': ['a', 'c', None, 'b', 'c', None],
                         'no_reference': [1.] * 6, 'no_test_values': [np.nan] * 6})
    rows = {r['feature']: r for r in drift.drift_table(
        train, test, ['amount', 'no_reference', 'no_test_values'], ['plan'])}
    for name, count, present, share in [('amount', 2, 5, 0.4), ('plan', 2, 4, 0.5),
                                         ('no_reference', None, 6, None), ('no_test_values', None, 0, None)]:
        row = rows[name]
        assert (row['held_out_outside_training'], row['held_out_present'],
                row['held_out_outside_training_share']) == (count, present, share)


def test_monthly_drift_uses_one_training_reference_and_keeps_months_separate():
    import pandas as pd
    from claimsiq import drift

    train = pd.DataFrame({'x': [0, 1] * 50})
    held_out = pd.DataFrame({'service_month': pd.to_datetime(['2026-03-01'] * 10 + ['2026-02-01'] * 6),
                             'x': [1] * 10 + [0, 1] * 3})
    feb, mar = drift.drift_by_service_month(train, held_out, ['x'], [])
    assert (feb['month'], feb['claims'], feb['rows'][0]['psi']) == ('2026-02', 6, 0)
    assert (mar['month'], mar['claims'], mar['rows'][0]['status']) == ('2026-03', 10, 'act')
    assert drift.drift_by_service_month(train, held_out.iloc[:0], ['x'], []) == []


def test_filing_alert_table_matches_fact_claim_and_plans_add_up(built):
    results, con = built
    fa = results["filing_alerts"]
    rows = {(r["plan"], r["alert_day"]): r for r in fa["rows"]}
    plans = sorted({p for p, _ in rows} - {"All plans"})
    for day in (30, 45, 60, 75):
        all_row = rows[("All plans", day)]
        open_n, late_n = con.execute(
            "SELECT COUNT(*) FILTER (WHERE submit_lag_days > ?), COUNT(*) FILTER (WHERE submit_lag_days > 90) "
            "FROM fact_claim", [day]).fetchone()
        assert (all_row["open_claims"], all_row["late_claims"]) == (open_n, late_n)
        for key in ("open_claims", "late_claims", "timely_filing_denials"):
            assert sum(rows[(p, day)][key] for p in plans) == all_row[key]
        assert all_row["timely_filing_denials"] <= all_row["late_claims"] <= all_row["open_claims"]
        total = con.execute("SELECT COUNT(*) FROM fact_claim WHERE denial_reason = 'Timely filing exceeded'").fetchone()[0]
        assert all_row["timely_filing_denials"] + all_row["denials_at_or_under_limit"] == total
    queue = [rows[("All plans", d)] for d in (30, 45, 60, 75)]
    assert [r["open_claims"] for r in queue] == sorted((r["open_claims"] for r in queue), reverse=True)
    assert len({r["late_claims"] for r in queue}) == 1


def test_dashboard_explains_the_filing_alert_limits(built):
    from claimsiq import dashboard

    html = dashboard.render(built[0])
    assert "When should a filing alert fire?" in html
    assert "late share is likely understated" in html


def test_provider_denial_screen_matches_fact_claim_and_excludes_self_from_peers(built):
    results, con = built
    screen = results["provider_screen"]
    assert 0 < screen["providers_screened"]
    for row in screen["flagged"]:
        claims, denials = con.execute("SELECT COUNT(*), SUM(is_denied) FROM fact_claim WHERE provider_id = ? AND is_pending = 0",
                                      [row["provider_id"]]).fetchone()
        assert (row["claims"], row["denials"]) == (claims, denials) and claims >= screen["min_claims"]
        peer_n, peer_d = con.execute(
            "SELECT COUNT(*), SUM(f.is_denied) FROM fact_claim f JOIN dim_provider p USING (provider_id) "
            "WHERE p.specialty = ? AND f.provider_id <> ? AND f.is_pending = 0", [row["specialty"], row["provider_id"]]).fetchone()
        assert abs(row["peer_rate"] - peer_d / peer_n) < 1e-12 and row["low"] > row["peer_rate"]


def test_dashboard_labels_the_provider_screen_as_a_review_list(built):
    from claimsiq import dashboard

    html = dashboard.render(built[0])
    assert "Denial rate clearly above specialty peers" in html and "not a finding about a provider" in html


def test_provider_screen_marks_which_flags_survive_multiple_testing(built):
    from claimsiq import dashboard
    from claimsiq.validation import benjamini_hochberg, binomial_upper_tail

    results, con = built
    screen = results["provider_screen"]
    rows = con.execute(
        "SELECT f.provider_id, p.specialty, COUNT(*), SUM(f.is_denied) FROM fact_claim f "
        "JOIN dim_provider p USING (provider_id) WHERE f.is_pending = 0 GROUP BY 1, 2 ORDER BY 1").fetchall()
    totals = {}
    for _, specialty, n, d in rows:
        t = totals.setdefault(specialty, [0, 0])
        t[0] += n
        t[1] += d
    tested = [(pid, binomial_upper_tail(int(d), int(n), (totals[s][1] - d) / (totals[s][0] - n)))
              for pid, s, n, d in rows if n >= screen["min_claims"] and totals[s][0] > n]
    assert len(tested) == screen["providers_screened"]
    passing = {pid for (pid, _), keep in zip(tested, benjamini_hochberg([p for _, p in tested])) if keep}
    assert {r["provider_id"] for r in screen["flagged"] if r["survives_adjustment"]} == passing & {
        r["provider_id"] for r in screen["flagged"]}
    assert screen["surviving"] == sum(r["survives_adjustment"] for r in screen["flagged"])
    assert "Passes multiple-testing check" in dashboard.render(results)


def test_risk_tiers_partition_members_and_report_observed_against_score():
    import numpy as np

    from claimsiq.models import risk_tiers

    p = np.linspace(1.0, 0.0, 40)
    y = np.array([1, 1] + [0] * 38)
    spend = np.array([500.0, 300.0] + [200.0 / 38] * 38)
    rows = risk_tiers(y, p[::1], spend)
    assert [r["members"] for r in rows] == [2, 6, 12, 20]
    assert [r["high_cost"] for r in rows] == [2, 0, 0, 0]
    assert rows[0]["observed_rate"] == 1.0 and rows[0]["paid_share"] == 0.8 and rows[0]["mean_paid"] == 400.0
    assert rows[0]["observed_ci"][0] < 1.0
    assert rows[3]["score_vs_observed"] == "above"          # no one in the bottom half was high-cost
    shuffled = np.random.default_rng(0).permutation(40)
    assert risk_tiers(y[shuffled], p[shuffled], spend[shuffled]) == rows


def test_built_risk_tiers_cover_every_scored_member(built):
    m = built[0]["high_cost_model"]
    assert sum(r["members"] for r in m["tiers"]) == m["members_scored"]


def test_prior_auth_gap_plans_add_up_to_all_plans(built):
    rows = built[0]["prior_auth"]
    assert rows
    for total in (r for r in rows if r["plan"] == "All plans"):
        parts = [r for r in rows if r["plan"] != "All plans" and r["category"] == total["category"]]
        for key in ("required", "missing"):
            assert sum(r[key] for r in parts) == total[key]
        assert abs(sum(r["denied_billed_missing"] for r in parts) - total["denied_billed_missing"]) < 0.05
        lo, hi = total["interval_obtained"]
        assert lo <= total["denial_rate_obtained"] <= hi


def test_prior_auth_gap_counts_only_claims_that_required_it():
    import duckdb

    from claimsiq.insights import prior_auth_gap

    con = duckdb.connect()
    con.execute("CREATE TABLE fact_claim (plan VARCHAR, category VARCHAR, prior_auth_required INT, "
                "prior_auth_obtained INT, is_denied INT, billed_amount DOUBLE, is_pending INT DEFAULT 0)")
    con.execute("INSERT INTO fact_claim VALUES ('HMO','imaging',1,0,1,100,0), ('HMO','imaging',1,0,0,50,0), "
                "('HMO','imaging',1,1,0,70,0), ('HMO','imaging',0,0,1,999,0), ('HMO','imaging',1,0,NULL,500,1)")
    row = prior_auth_gap(con)[0]
    assert (row["plan"], row["required"], row["missing"], row["denied_billed_missing"]) == ("All plans", 3, 2, 100.0)
    assert row["denial_rate_missing"] == 0.5 and row["denial_rate_obtained"] == 0.0
    con.close()


def test_out_of_network_use_splits_dollars_and_denials():
    import duckdb

    from claimsiq.insights import out_of_network_use

    con = duckdb.connect()
    con.execute("CREATE TABLE fact_claim (plan VARCHAR, category VARCHAR, in_network INT, allowed_amount DOUBLE, is_denied INT, is_pending INT)")
    con.execute("INSERT INTO fact_claim VALUES ('HMO','lab',0,30,1,0), ('HMO','lab',1,10,0,0), ('HMO','lab',1,60,0,0), ('PPO','lab',1,5,0,0), ('HMO','lab',0,0,NULL,1)")
    rows = {(r["plan"], r["category"]): r for r in out_of_network_use(con)}
    hmo = rows[("HMO", "lab")]
    assert (hmo["claims"], hmo["oon_claims"], hmo["oon_allowed_share"], hmo["oon_mean_allowed"], hmo["in_mean_allowed"]) == (3, 1, 0.3, 30.0, 35.0)
    assert hmo["oon_denial_rate"] == 1.0 and hmo["in_denial_rate"] == 0.0
    assert rows[("PPO", "lab")]["oon_mean_allowed"] is None and rows[("All plans", "lab")]["claims"] == 4
    con.close()


def test_built_out_of_network_claims_add_up_across_plans(built):
    rows = built[0]["out_of_network"]
    for total in (r for r in rows if r["plan"] == "All plans"):
        parts = [r for r in rows if r["plan"] != "All plans" and r["category"] == total["category"]]
        for key in ("claims", "oon_claims"):
            assert sum(r[key] for r in parts) == total[key]


def test_claim_turnaround_measures_both_lags_per_plan_and_overall():
    import duckdb

    from claimsiq.insights import claim_turnaround

    con = duckdb.connect()
    con.execute("CREATE TABLE fact_claim (plan VARCHAR, category VARCHAR, service_date DATE, submit_date DATE, "
                "submit_lag_days INT, adjudication_date DATE, is_pending INT)")
    con.execute("INSERT INTO fact_claim VALUES "
                "('HMO','lab','2026-01-01','2026-01-05',4,'2026-01-15',0), "
                "('HMO','lab','2026-01-01','2026-01-09',8,'2026-02-18',0), "
                "('PPO','lab','2026-03-01','2026-03-03',2,'2026-03-23',0), ('PPO','lab','2026-03-01','2026-03-03',2,NULL,1)")
    out = claim_turnaround(con)
    rows = {r["plan"]: r for r in out["rows"]}
    assert (rows["All plans"]["claims"], rows["All plans"]["median_submit_days"], rows["All plans"]["median_decision_days"]) == (3, 4, 20)
    assert rows["HMO"]["median_decision_days"] == 25 and rows["HMO"]["over_30_share"] == 0.5
    assert rows["PPO"]["p90_decision_days"] == 20
    assert (out["last_service_date"], out["last_decision_date"]) == ("2026-03-01", "2026-03-23")
    assert out["pending"] == {"All plans": 1, "HMO": 0, "PPO": 1}
    con.close()


def test_built_turnaround_claims_add_up_across_plans(built):
    rows = built[0]["turnaround"]["rows"]
    for total in (r for r in rows if r["plan"] == "All plans"):
        assert total["claims"] == sum(r["claims"] for r in rows if r["plan"] != "All plans" and r["category"] == total["category"])
