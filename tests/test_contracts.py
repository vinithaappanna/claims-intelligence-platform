import shutil

import pandas as pd
import pytest

from claimsiq import contracts, pipeline
from claimsiq.config import GenConfig


@pytest.fixture()
def raw(tmp_path, small_cfg):
    results, con = pipeline.build_results(GenConfig(n_members=300, n_providers=40, seed=3), tmp_path / "raw", tmp_path / "w.duckdb")
    con.close()
    return tmp_path / "raw"


def _edit(raw, table, fn):
    p = raw / f"{table}.csv"
    df = pd.read_csv(p, dtype=str, keep_default_na=False)
    fn(df)
    df.to_csv(p, index=False)


def test_generated_extract_satisfies_contracts_and_pipeline_reports_them(built):
    results, _ = built
    rep = results["contracts"]
    assert rep["all_passed"] and {t["table"] for t in rep["tables"]} == {"claims", "members", "providers", "procedures"}
    claims = next(t for t in rep["tables"] if t["table"] == "claims")
    assert 0 < claims["bad_row_rate"] <= 0.02          # the deliberate corruption is visible, within tolerance
    assert all(t["bad_rows"] == 0 for t in rep["tables"] if t["table"] != "claims")


def test_renamed_or_missing_column_is_a_structural_breach(raw):
    _edit(raw, "claims", lambda d: d.rename(columns={"paid_amount": "paid"}, inplace=True))
    rep = contracts.check_raw_dir(raw)
    t = next(t for t in rep["tables"] if t["table"] == "claims")
    assert not rep["all_passed"] and any("missing columns" in s and "paid_amount" in s for s in t["structural"])
    with pytest.raises(contracts.ContractBreach):
        contracts.enforce(raw)


def test_reordered_columns_fail(raw):
    p = raw / "members.csv"
    df = pd.read_csv(p, dtype=str, keep_default_na=False)
    df[list(df.columns[::-1])].to_csv(p, index=False)
    t = next(t for t in contracts.check_raw_dir(raw)["tables"] if t["table"] == "members")
    assert any("different order" in s for s in t["structural"])


def test_dimension_tables_tolerate_no_bad_rows(raw):
    _edit(raw, "members", lambda d: d.__setitem__("plan", d["plan"].where(d.index != 0, "GOLD")))
    t = next(t for t in contracts.check_raw_dir(raw)["tables"] if t["table"] == "members")
    assert not t["passed"] and t["rules"]["plan:not_in_enum"] == 1


def test_duplicate_dimension_key_is_structural(raw):
    _edit(raw, "providers", lambda d: d.__setitem__("provider_id", d["provider_id"].where(d.index != 1, d.loc[0, "provider_id"])))
    t = next(t for t in contracts.check_raw_dir(raw)["tables"] if t["table"] == "providers")
    assert not t["passed"] and any("duplicate" in s for s in t["structural"])


def test_claims_feed_fails_when_bad_rate_exceeds_tolerance_but_not_for_a_few(raw):
    def corrupt(n):
        def f(d):
            d.loc[:n - 1, "claim_status"] = "pending"
        return f
    _edit(raw, "claims", corrupt(3))
    ok = next(t for t in contracts.check_raw_dir(raw)["tables"] if t["table"] == "claims")
    assert ok["rules"]["claim_status:not_in_enum"] == 3
    _edit(raw, "claims", corrupt(len(pd.read_csv(raw / "claims.csv")) // 10))
    bad = next(t for t in contracts.check_raw_dir(raw)["tables"] if t["table"] == "claims")
    assert not bad["passed"] and bad["bad_row_rate"] > 0.02


def test_orphan_reference_and_missing_file_are_reported(raw):
    _edit(raw, "claims", lambda d: d.__setitem__("member_id", d["member_id"].where(d.index != 5, "M99999")))
    t = next(t for t in contracts.check_raw_dir(raw)["tables"] if t["table"] == "claims")
    assert t["rules"]["member_id:no_match_in_members.member_id"] >= 1
    (raw / "procedures.csv").unlink()
    rep = contracts.check_raw_dir(raw)
    assert not rep["all_passed"] and any(t["structural"] == ["file not found"] for t in rep["tables"])


def test_cli_exit_status(raw, capsys):
    assert contracts.main([str(raw)]) == 0
    assert "all passed" in capsys.readouterr().out
    (raw / "claims.csv").write_text("claim_id\nC0000001\n")
    assert contracts.main([str(raw)]) == 1
    assert "BREACHED" in capsys.readouterr().out
