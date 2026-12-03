"""
Shared pytest fixtures for testing the TSETMC Option Tick-Data Platform pipeline.
"""

from __future__ import annotations

from pathlib import Path
import pytest

from crawler.seed_fixtures import SeedGenerationSummary, generate_seed_fixtures
from etl.config import EtlConfig
from etl.pipeline import EtlRunSummary, run_etl_pipeline


@pytest.fixture(scope="session")
def pipeline_workspace(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """
    Generate a deterministic seed dataset and run the full ETL pipeline inside an
    isolated temporary directory once per pytest session.
    """
    root: Path = tmp_path_factory.mktemp("tsetmc_e2e")
    raw_dir = root / "raw"
    parquet_dir = root / "parquet"
    fixtures_dir = root / "fixtures"
    quality_dir = root / "quality"

    seed_summary: SeedGenerationSummary = generate_seed_fixtures(
        fixtures_dir=fixtures_dir,
        raw_dir=raw_dir,
        seed=14022026,
    )

    etl_cfg = EtlConfig(
        data_root=root,
        raw_data_dir=raw_dir,
        parquet_data_dir=parquet_dir,
        fixtures_dir=fixtures_dir,
        quality_reports_dir=quality_dir,
    )
    etl_cfg.ensure_directories()
    etl_summary: EtlRunSummary = run_etl_pipeline(config=etl_cfg, sync_db=False)

    return {
        "root": root,
        "raw_dir": raw_dir,
        "parquet_dir": parquet_dir,
        "fixtures_dir": fixtures_dir,
        "quality_dir": quality_dir,
        "etl_cfg": etl_cfg,
        "seed_summary": seed_summary,
        "etl_summary": etl_summary,
    }
