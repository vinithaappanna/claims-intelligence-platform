import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from claimsiq import generate, ingest, pipeline  # noqa: E402
from claimsiq.config import GenConfig  # noqa: E402

SMALL = GenConfig(n_members=1500, n_providers=80, seed=11)


@pytest.fixture(scope="session")
def small_cfg():
    return SMALL


@pytest.fixture(scope="session")
def built(tmp_path_factory):
    """Run the whole pipeline once on a small synthetic population."""
    d = tmp_path_factory.mktemp("claims")
    results, con = pipeline.build_results(SMALL, d / "raw", d / "w.duckdb")
    yield results, con
    con.close()
