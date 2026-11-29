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
    assert len(f["forecast"]) == 3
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
