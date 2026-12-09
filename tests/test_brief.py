import re

from claimsiq import brief, pipeline


def test_brief_numbers_match_results(built):
    r = built[0]
    text = brief.render(r)
    assert f"{r['kpis']['claims']:,} clean claims" in text
    assert f"{r['denial_model']['model']['auc']:.3f}" in text
    lo, hi = r["validation"]["denial_auc"]["model_ci"]
    assert f"{lo:.3f} to {hi:.3f}" in text
    assert f"{r['forecast']['backtest_mape_seasonal_naive']:.1%}" in text
    ro = r['forecast']['rolling_origin_1m']
    assert f"{ro['band_inside']} of {ro['origins']}" in text and "too narrow" in text


def test_brief_lists_every_recommendation_in_rank_order(built):
    r = built[0]
    text = brief.render(r)
    positions = [text.index(x["title"]) for x in sorted(r["recommendations"], key=lambda x: x["rank"])]
    assert positions == sorted(positions) and len(positions) == len(r["recommendations"])


def test_brief_keeps_caveats_and_has_no_em_dash(built):
    text = brief.render(built[0])
    for phrase in ("Synthetic data only", "hypothetical review scenarios", "not proof of fairness", "Not now"):
        assert phrase.lower() in text.lower() or phrase == "not proof of fairness" and "proof of fairness" in text
    assert "\u2014" not in text
    assert "Billed charges are not collectible dollars" in text


def test_interval_wording_follows_the_data(built):
    r = built[0]
    d = r["validation"]["high_cost"]["top_decile_lift"]["diff_ci"]
    text = brief.render(r)
    assert f"{d[0]:+.2f} to {d[1]:+.2f}" in text


def test_pipeline_main_writes_brief_next_to_dashboard(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "REPORTS_DIR", tmp_path / "reports")   # keep the repo's results.json untouched
    out = tmp_path / "site" / "index.html"
    assert pipeline.main(["--members", "800", "--out", str(out)]) == 0
    md = (out.parent / "product_brief.md").read_text()
    assert md.startswith("# ClaimsIQ product brief") and re.search(r"\| 1 \| ", md)
