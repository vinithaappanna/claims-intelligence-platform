import numpy as np
import pandas as pd
import pytest

from claimsiq import validation as v


def test_top_decile_lift_perfect_and_random_scores():
    y = np.array([1] * 10 + [0] * 90)
    assert v.top_decile_lift(y, y.astype(float)) == pytest.approx(10.0)      # all top-10 are positives, base rate 0.1
    # ties break by row order (stable sort), so a constant score is only meaningful on shuffled rows
    assert v.top_decile_lift(y[::-1], np.zeros(100)) == pytest.approx(0.0)
    assert v.top_decile_lift(np.zeros(50), np.arange(50.0)) != v.top_decile_lift(np.zeros(50), np.arange(50.0))  # no positives: nan


def test_paired_bootstrap_is_deterministic_and_ordered():
    rng = np.random.default_rng(0)
    y = (rng.random(600) < 0.2).astype(int)
    good = y + rng.normal(0, 0.6, 600)
    bad = rng.normal(0, 1, 600)
    a = v.paired_bootstrap(y, good, bad, v.auc, n_boot=80, seed=1)
    b = v.paired_bootstrap(y, good, bad, v.auc, n_boot=80, seed=1)
    assert a == b
    assert a["model_ci"][0] <= a["model"] <= a["model_ci"][1]
    assert a["diff_ci"][0] > 0 and a["share_resamples_model_better"] > 0.95   # clearly better model separates


def test_identical_scores_give_difference_interval_around_zero():
    rng = np.random.default_rng(3)
    y = (rng.random(500) < 0.3).astype(int)
    s = rng.random(500)
    r = v.paired_bootstrap(y, s, s.copy(), v.auc, n_boot=60)
    assert r["diff"] == 0 and r["diff_ci"] == [0.0, 0.0]


def test_bootstrap_skips_single_class_resamples():
    y = np.array([0] * 99 + [1])
    s = np.arange(100, dtype=float)
    r = v.paired_bootstrap(y, s, -s, v.auc, n_boot=50, seed=2)
    assert r["n_boot_used"] < 50          # resamples without the lone positive are dropped, not scored


def test_subgroup_diagnostic_gap_and_low_volume():
    df = pd.DataFrame({"g": ["a"] * 400 + ["b"] * 10,
                       "is_denied": [1] * 40 + [0] * 360 + [1, 0] * 5,
                       "p_denial": [0.2] * 400 + [0.5] * 10})
    out = {r["group"]: r for r in v.subgroup_diagnostic(df, "g", min_claims=300)}
    assert out["a"]["actual_rate"] == 0.1 and out["a"]["calibration_gap_pp"] == 10.0   # predicted 20% vs actual 10%
    assert out["a"]["auc"] == 0.5             # constant predictions carry no ranking information
    assert out["b"]["low_volume"] is True and out["b"]["auc"] is None


def test_validation_block_in_pipeline_results(built):
    val = built[0]["validation"]
    assert val["n_boot"] >= 100 and "not a test of fairness" in " ".join(val["notes"])
    lo, hi = val["denial_auc"]["model_ci"]
    assert lo < val["denial_auc"]["model"] < hi
    assert {r["group"] for r in val["subgroups"]["plan"]} == {"HMO", "PPO", "EPO", "HDHP"}
    assert [r["group"] for r in val["subgroups"]["age_band"]] == v.AGE_LABELS or len(val["subgroups"]["age_band"]) >= 3
    hc = val["high_cost"]["top_decile_lift"]
    assert hc["diff_ci"][0] <= hc["diff"] <= hc["diff_ci"][1]


def test_subgroup_claims_sum_to_test_rows(built):
    r = built[0]
    for key in ("plan", "age_band"):
        assert sum(x["claims"] for x in r["validation"]["subgroups"][key]) == r["denial_model"]["test_rows"]


def test_forecast_reports_seasonal_naive_and_rolling_origin(built):
    f = built[0]["forecast"]
    assert 0 < f["backtest_mape_seasonal_naive"] < 0.5
    ro = f["rolling_origin_1m"]
    assert ro["origins"] >= 5 and 0 < ro["mape_model"] < 0.5 and 0 < ro["mape_seasonal_naive"] < 0.5
    assert 0 <= ro["band_inside"] <= ro["origins"] and ro["band_nominal"] == 0.8
    assert ro["band_coverage"] == round(ro["band_inside"] / ro["origins"], 3)


def test_band_coverage_is_computed_from_each_origins_own_fit_not_the_published_band():
    import numpy as np
    import pandas as pd
    import duckdb
    from claimsiq import models
    # trend + annual shape + modest noise (fixed seed): the band should cover most months; bounds only, no exact value
    rng = np.random.default_rng(3)
    months = pd.date_range("2024-01-01", periods=30, freq="MS")
    pmpm = 100 + 2 * np.arange(30) + 8 * np.cos(2 * np.pi * (months.month - 1) / 12) + rng.normal(0, 3, 30)
    con = duckdb.connect(":memory:")
    df = pd.DataFrame({"month": months.strftime("%Y-%m-%d"), "paid": pmpm * 1000.0, "member_months": 1000})
    con.register("d", df)
    con.execute("CREATE TABLE mart_monthly_plan AS SELECT * FROM d")
    ro = models.forecast_pmpm(con)["rolling_origin_1m"]
    assert ro["origins"] == 18 and 0.5 <= ro["band_coverage"] <= 1.0      # an honest band should cover most months


def test_dashboard_discloses_baseline_and_fairness_caveat(built):
    from claimsiq import dashboard
    html = dashboard.render(built[0])
    assert "seasonal-naive" in html and "diagnostic" in html
    assert "show the model is fair" in html or "not a test of fairness" in html


def test_review_flag_diagnostic_math_and_guards():
    import numpy as np
    import pandas as pd
    import pytest
    from claimsiq.validation import review_flag_diagnostic
    n = 20
    df = pd.DataFrame({"g": ["a"] * 10 + ["b"] * 10,
                       "p_denial": np.linspace(0.95, 0.0, n), "is_denied": [1, 1, 0, 1] + [0] * 16})
    out = review_flag_diagnostic(df, "g", review_frac=0.2, min_claims=5)
    assert out["flagged"] == 4 and out["threshold"] == round(float(df["p_denial"].iloc[3]), 4)
    a, b = out["groups"]
    assert (a["flagged"], b["flagged"]) == (4, 0)                 # the top four scores all sit in group a
    assert a["share_of_flagged"] == 1.0 and a["flag_rate"] == 0.4 and a["flag_rate_ratio"] == 2.0
    assert a["precision"] == 0.75 and b["precision"] is None      # no flagged claims in b
    assert b["flag_rate_ratio"] == 0.0
    low = review_flag_diagnostic(df, "g", review_frac=0.2, min_claims=50)
    assert all(g["low_volume"] and g["precision"] is None for g in low["groups"])
    with pytest.raises(ValueError):
        review_flag_diagnostic(df, "g", review_frac=0)
    assert review_flag_diagnostic(df.iloc[0:0], "g")["groups"] == []
    assert review_flag_diagnostic(df, "g", review_frac=0.2, min_claims=5) == out   # deterministic


def test_review_flags_are_in_results_and_dashboard_template(built):
    from pathlib import Path
    r = built[0]
    for key in ("plan", "age_band"):
        rf = r["validation"]["review_flags"][key]
        assert sum(g["claims"] for g in rf["groups"]) == r["denial_model"]["test_rows"]
        assert sum(g["flagged"] for g in rf["groups"]) == rf["flagged"]
    src = (Path(__file__).resolve().parents[1] / "src" / "claimsiq" / "dashboard.py").read_text()
    assert 'id="t_flag"' in src and "not a test of fairness" in src      # the panel exists and keeps its caveat


def test_wilson_interval_known_values_and_review_flag_ci():
    from claimsiq.validation import wilson_interval, review_flag_diagnostic
    assert wilson_interval(0, 0) is None
    lo, hi = wilson_interval(50, 100)
    assert abs(lo - 0.4038) < 1e-3 and abs(hi - 0.5962) < 1e-3          # textbook Wilson for 50/100
    assert wilson_interval(0, 10)[0] == 0.0 and wilson_interval(10, 10)[1] == 1.0
    n_small, n_big = wilson_interval(5, 10), wilson_interval(500, 1000)
    assert (n_small[1] - n_small[0]) > (n_big[1] - n_big[0])             # more data, narrower
    import numpy as np, pandas as pd
    rng = np.random.default_rng(0)
    df = pd.DataFrame({"g": ["a"] * 500 + ["b"] * 500, "p_denial": rng.random(1000), "is_denied": rng.random(1000) < 0.3})
    out = review_flag_diagnostic(df, "g", review_frac=0.2, min_claims=100)
    for g in out["groups"]:
        assert g["precision_ci"][0] <= g["precision"] <= g["precision_ci"][1]
    assert review_flag_diagnostic(df, "g", review_frac=0.2, min_claims=5000)["groups"][0]["precision_ci"] is None


def test_published_band_uses_the_larger_of_in_sample_sd_and_one_step_rmse():
    import numpy as np
    import pandas as pd
    import duckdb
    from claimsiq import models
    # a series whose level jumps: the in-sample fit is smooth but one-month-ahead misses are large
    rng = np.random.default_rng(5)
    months = pd.date_range("2024-01-01", periods=30, freq="MS")
    pmpm = 100 + 2 * np.arange(30) + np.where(np.arange(30) % 7 == 0, 25, 0) + rng.normal(0, 1, 30)
    con = duckdb.connect(":memory:")
    con.register("d", pd.DataFrame({"month": months.strftime("%Y-%m-%d"), "paid": pmpm * 1000.0, "member_months": 1000}))
    con.execute("CREATE TABLE mart_monthly_plan AS SELECT * FROM d")
    f = models.forecast_pmpm(con)
    ro = f["rolling_origin_1m"]
    assert ro["band_sd_published"] == max(ro["in_sample_sd"], ro["one_step_rmse"]) and ro["band_widened"] == (ro["one_step_rmse"] > ro["in_sample_sd"])
    half = (f["forecast"][0]["high"] - f["forecast"][0]["low"]) / 2
    assert abs(half - 1.28 * ro["band_sd_published"]) < 0.02                       # the drawn band matches the stated SD
    assert 0 <= ro["widened_band_inside_same_origins"] <= ro["origins"]


def test_review_capture_reports_denials_and_discloses_cutoff_ties():
    df = pd.DataFrame({"g": ["A", "A", "A", "B", "B", "A", "C", "C"],
                       "is_denied": [1, 0, 1, 1, 0, 1, 0, 0],
                       "p_denial": [.9, .8, .8, .8, .1, .2, .1, .1]})
    data = v.review_flag_diagnostic(df, "g", review_frac=.25, min_claims=2)
    assert data["flagged"] == 2 and data["cutoff_ties_excluded"] == 2
    a, b, c = data["groups"]
    assert (a["flagged_denials"], a["denials"], a["precision"], a["denial_capture_rate"]) == (1, 3, .5, .3333)
    assert (b["flagged_denials"], b["denials"], b["denial_capture_rate"], b["precision"]) == (0, 1, 0, None)
    assert c["denial_capture_rate"] is None  # no actual denials
    small = v.review_flag_diagnostic(df, "g", review_frac=.25, min_claims=5)
    assert all(r["denial_capture_rate"] is None for r in small["groups"])


def test_review_capture_reconciles_across_groupings_and_is_on_models_tab(built):
    from claimsiq import dashboard
    results = built[0]
    groups = results["validation"]["review_flags"]
    counts = lambda group: tuple(sum(r[key] for r in group["groups"]) for key in ("denials", "flagged_denials"))
    assert counts(groups["plan"]) == counts(groups["age_band"])
    assert counts(groups["plan"])[0] > counts(groups["plan"])[1] > 0
    assert "Denials captured (flagged / actual)" in dashboard.render(results)


def test_cutoff_denial_bounds_match_every_possible_selection_of_tied_slots():
    from itertools import combinations

    df = pd.DataFrame({"g": ["x"] * 8, "is_denied": [1, 0, 1, 0, 1, 1, 0, 1],
                       "p_denial": [.92, .9, .8, .8, .8, .8, .8, .1]})
    for slots in range(1, 5):
        out = v.review_flag_diagnostic(df, "g", review_frac=(2 + slots) / 8)
        possible = [1 + sum(df.loc[list(rows), "is_denied"]) for rows in combinations(range(2, 7), slots)]
        assert out["cutoff_denials_range"] == [min(possible), max(possible)]
        assert out["denials"] == 5 and out["flagged_denials"] in possible
        assert out["cutoff_ties_excluded"] == 5 - slots
    assert v.review_flag_diagnostic(df, "g", review_frac=7 / 8)["cutoff_denials_range"] is None
    assert v.review_flag_diagnostic(df.iloc[:0], "g")["cutoff_denials_range"] is None


def test_cutoff_denial_bounds_can_be_equal_even_with_excluded_ties():
    df = pd.DataFrame({"g": ["x"] * 4, "is_denied": [0, 1, 1, 0], "p_denial": [.9, .8, .8, .1]})
    out = v.review_flag_diagnostic(df, "g", review_frac=.5)
    assert out["cutoff_ties_excluded"] == 1 and out["cutoff_denials_range"] == [1, 1]


def test_subgroup_auc_explains_missing_classes_separately_from_low_volume():
    df = pd.DataFrame({'g': ['paid'] * 4 + ['denied'] * 4 + ['low'] * 2 + ['ok'] * 4,
                       'is_denied': [0] * 4 + [1] * 4 + [0, 1] + [0, 1, 0, 1],
                       'p_denial': [.03, .02, .01, .04] + [.9] * 4 + [.1, .9] + [.1, .9, .2, .8]})
    rows = {r['group']: r for r in v.subgroup_diagnostic(df, 'g', min_claims=3)}
    assert (rows['paid']['auc_status'], rows['denied']['auc_status']) == ('no_denials', 'no_non_denials')
    assert rows['paid']['auc'] is rows['denied']['auc'] is None
    assert not rows['paid']['low_volume'] and not rows['denied']['low_volume']
    assert rows['low']['auc_status'] == 'low_volume' and rows['low']['auc'] is None
    assert (rows['ok']['auc_status'], rows['ok']['auc'], rows['ok']['denials'], rows['ok']['non_denials']) == ('available', 1.0, 2, 2)


def test_subgroup_counts_reconcile_to_the_held_out_review_diagnostics(built):
    result = built[0]
    for group in ('plan', 'age_band'):
        rows = result['validation']['subgroups'][group]
        flags = result['validation']['review_flags'][group]
        assert sum(r['denials'] for r in rows) == flags['denials']
        assert sum(r['denials'] + r['non_denials'] for r in rows) == result['denial_model']['test_rows']
        assert all(r['denials'] + r['non_denials'] == r['claims'] for r in rows)


def test_performance_by_month_compares_with_the_training_rate():
    import pandas as pd
    from claimsiq.validation import performance_by_month

    rows = pd.DataFrame({"service_month": ["2026-08-01", "2026-07-01", "2026-07-01", "2026-08-01"],
                         "is_denied": [0, 1, 0, 0], "p_denial": [0.5, 0.9, 0.1, 0.5]})
    july, august = performance_by_month(rows, train_rate=0.5)
    assert (july["month"], july["claims"], july["denials"], july["auc"]) == ("2026-07", 2, 1, 1.0)
    assert (july["brier"], july["brier_train_rate"], july["brier_skill"]) == (0.01, 0.25, 0.96)
    assert august["auc"] is None and august["brier_skill"] == 0.0


def test_outreach_capacity_counts_hits_for_each_list_size():
    import numpy as np
    from claimsiq.models import outreach_capacity

    y = np.array([1, 0, 1, 0, 0, 0, 0, 0, 0, 0])
    rows = outreach_capacity(y, model=np.linspace(1, 0, 10), baseline=np.linspace(0, 1, 10), shares=(0.1, 0.3))
    assert [(r["members"], r["model_hits"], r["baseline_hits"], r["model_capture"]) for r in rows] == [
        (1, 1, 0, 0.5), (3, 2, 0, 1.0)]


def test_binomial_tail_and_benjamini_hochberg_known_values():
    from claimsiq.validation import benjamini_hochberg, binomial_upper_tail

    assert binomial_upper_tail(0, 10, 0.3) == 1.0 and binomial_upper_tail(11, 10, 0.3) == 0.0
    assert abs(binomial_upper_tail(9, 10, 0.5) - 11 / 1024) < 1e-12
    assert abs(binomial_upper_tail(2, 3, 0.25) - 10 / 64) < 1e-12
    # thresholds at q=0.05, m=4 are .0125, .025, .0375, .05; the step-up rule keeps .02 and .03 under .0375
    assert benjamini_hochberg([0.03, 0.9, 0.001, 0.02]) == [True, False, True, True]
    assert benjamini_hochberg([0.04, 0.6]) == [False, False]
    assert benjamini_hochberg([]) == []
