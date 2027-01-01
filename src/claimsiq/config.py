"""Central configuration: sizes, seeds and the business assumptions behind every dollar estimate.

All data is synthetic. Assumptions are explicit so a reviewer can challenge them;
none of them are benchmarks from a real payer.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
DB_PATH = DATA_DIR / "claims.duckdb"
REPORTS_DIR = ROOT / "reports"
DOCS_DIR = ROOT / "docs"
SQL_DIR = ROOT / "sql"

PLANS = ("HMO", "PPO", "EPO", "HDHP")
REGIONS = ("Northeast", "Southeast", "Midwest", "West")


@dataclass(frozen=True)
class GenConfig:
    n_members: int = 6000
    n_providers: int = 320
    start_month: str = "2025-01"      # first service month (inclusive)
    n_months: int = 22
    data_cutoff: str = "2026-12-31"   # what the extract knows: later decisions are pending, later submissions absent
    seed: int = 20261129
    dirty_rate: float = 0.006         # share of raw rows deliberately corrupted for the DQ layer


@dataclass(frozen=True)
class Assumptions:
    """Levers used by the insight engine. Change them and every estimate follows."""
    pa_denial_overturn_rate: float = 0.60       # share of missing-PA denials a pre-submission check would prevent
    timely_filing_prevent_rate: float = 0.50    # share of late-filing denials preventable with submission alerts
    oon_steer_share: float = 0.25               # share of out-of-network spend steerable in network
    oon_discount: float = 0.30                  # in-network allowed is this much lower than out-of-network
    ed_lowacuity_redirect: float = 0.10         # share of low-acuity ED visits redirectable to primary/urgent care
    ed_savings_per_visit_pct: float = 0.70      # saving as a share of the ED allowed amount when redirected
    outreach_avoidable_pct: float = 0.08        # share of targeted high-cost members' spend avoidable via care management
    annualize_months: int = 12


GEN = GenConfig()
ASSUME = Assumptions()
