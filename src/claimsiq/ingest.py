"""ETL: raw CSV extract -> DuckDB staging -> clean fact table -> marts, all in SQL.

The raw extract is loaded as text and never edited. Typing, validation and joins
happen in sql/*.sql so the logic is reviewable as plain SQL.
"""
from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from .config import SQL_DIR


def write_raw(data: dict, raw_dir: Path) -> None:
    raw_dir.mkdir(parents=True, exist_ok=True)
    data["claims_raw"].to_csv(raw_dir / "claims.csv", index=False)
    data["members"].to_csv(raw_dir / "members.csv", index=False)
    data["providers"].drop(columns=["_sloppy", "_upcoder"]).to_csv(raw_dir / "providers.csv", index=False)
    data["procedures"].to_csv(raw_dir / "procedures.csv", index=False)


def _run_sql(con: duckdb.DuckDBPyConnection, name: str, **params) -> None:
    sql = (SQL_DIR / name).read_text()
    for k, v in params.items():
        sql = sql.replace("{" + k + "}", str(v))
    con.execute(sql)


def run_etl(raw_dir: Path, db_path: Path, first_month: str, last_month: str, as_of: str) -> duckdb.DuckDBPyConnection:
    """Load raw files, validate, build fact and marts. Returns an open connection."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    con = duckdb.connect(str(db_path))
    con.execute(f"CREATE TABLE raw_claims AS SELECT * FROM read_csv('{raw_dir / 'claims.csv'}', all_varchar=true)")
    con.execute(f"CREATE TABLE dim_member AS SELECT member_id, plan, age::INTEGER AS age, sex, region, "
                f"has_diabetes::INTEGER AS has_diabetes, has_chf::INTEGER AS has_chf, has_copd::INTEGER AS has_copd, "
                f"has_hypertension::INTEGER AS has_hypertension, has_depression::INTEGER AS has_depression, "
                f"has_autoimmune::INTEGER AS has_autoimmune, "
                f"condition_count::INTEGER AS condition_count, "
                f"(enroll_start || '-01')::DATE AS enroll_start, (enroll_end || '-01')::DATE AS enroll_end "
                f"FROM read_csv('{raw_dir / 'members.csv'}', header=true, all_varchar=true)")
    con.execute(f"CREATE TABLE dim_provider AS SELECT provider_id, specialty, region, in_network::INTEGER AS in_network, "
                f"price_index::DOUBLE AS price_index, charge_ratio::DOUBLE AS charge_ratio "
                f"FROM read_csv('{raw_dir / 'providers.csv'}', header=true, all_varchar=true)")
    con.execute(f"CREATE TABLE dim_procedure AS SELECT procedure_code, description, category, specialty, "
                f"base_allowed::DOUBLE AS base_allowed FROM read_csv('{raw_dir / 'procedures.csv'}', header=true, all_varchar=true)")
    _run_sql(con, "10_stage_claims.sql", as_of=as_of)
    _run_sql(con, "20_fact_claim.sql")
    _run_sql(con, "30_marts.sql", first_month=first_month + "-01", last_month=last_month + "-01")
    return con


def table(con: duckdb.DuckDBPyConnection, name: str) -> pd.DataFrame:
    df = con.execute(f"SELECT * FROM {name}").df()
    return df.sort_values(list(df.columns), kind="mergesort").reset_index(drop=True)   # stable row order
