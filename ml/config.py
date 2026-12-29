"""
Central configuration for Phase 2 ML (Topic 7: Option Liquidity Probability Estimation).

Mirrors `etl/config.py` with a local `REPO_ROOT / "data"` fallback when `DATA_ROOT`
is unset so scripts work seamlessly both inside Docker (`/app/data`) and on host.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _default_data_root() -> Path:
    env_root = os.getenv("DATA_ROOT")
    if env_root:
        return Path(env_root)
    return REPO_ROOT / "data"


@dataclass(frozen=True)
class MLConfig:
    """Immutable runtime settings for ML cataloging, auditing, training, and inference."""

    database_url: str = field(
        default_factory=lambda: os.getenv(
            "DATABASE_URL",
            "postgresql://tsetmc_user:local-only-not-for-production@db:5432/tsetmc_options",
        )
    )
    data_root: Path = field(default_factory=_default_data_root)
    raw_data_dir: Path = field(
        default_factory=lambda: Path(os.getenv("RAW_DATA_DIR", str(_default_data_root() / "raw")))
    )
    parquet_data_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv("PARQUET_DATA_DIR", str(_default_data_root() / "parquet"))
        )
    )
    snapshot_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv("SNAPSHOT_DIR", str(_default_data_root() / "snapshot"))
        )
    )
    ml_artifacts_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv("ML_ARTIFACTS_DIR", str(_default_data_root() / "ml"))
        )
    )

    # Tehran Stock Exchange continuous trading session bounds (Asia/Tehran)
    session_start_hour: int = 9
    session_start_minute: int = 0
    session_end_hour: int = 12
    session_end_minute: int = 30

    # Target & snapshot grid settings
    horizon_minutes: int = 30
    snapshot_step_minutes: int = field(
        default_factory=lambda: max(1, int(os.getenv("ML_SNAPSHOT_STEP_MINUTES", "5")))
    )
    first_snapshot_offset_minutes: int = field(
        default_factory=lambda: max(0, int(os.getenv("ML_FIRST_SNAPSHOT_OFFSET_MIN", "5")))
    )

    # Chronological day-level split ratios
    train_ratio: float = 0.60
    calibration_ratio: float = 0.20
    test_ratio: float = 0.20

    # Readiness & reproducibility thresholds
    min_required_trading_days: int = 5
    recommended_trading_days: int = 15
    random_seed: int = 42
    calibration_bins: int = 10

    @property
    def session_start_total_minutes(self) -> int:
        return self.session_start_hour * 60 + self.session_start_minute

    @property
    def session_end_total_minutes(self) -> int:
        return self.session_end_hour * 60 + self.session_end_minute

    @property
    def session_duration_minutes(self) -> int:
        return self.session_end_total_minutes - self.session_start_total_minutes

    @property
    def cutoff_total_minutes(self) -> int:
        return self.session_end_total_minutes - self.horizon_minutes

    @property
    def cutoff_hour(self) -> int:
        return self.cutoff_total_minutes // 60

    @property
    def cutoff_minute(self) -> int:
        return self.cutoff_total_minutes % 60

    @property
    def snapshot_offsets_from_open(self) -> tuple[int, ...]:
        max_offset = self.session_duration_minutes - self.horizon_minutes
        if self.first_snapshot_offset_minutes > max_offset:
            return ()
        return tuple(
            range(
                self.first_snapshot_offset_minutes,
                max_offset + 1,
                self.snapshot_step_minutes,
            )
        )

    @property
    def audit_report_path(self) -> Path:
        return self.ml_artifacts_dir / "data_audit_report.json"

    @property
    def dataset_path(self) -> Path:
        return self.ml_artifacts_dir / "liquidity_dataset.parquet"

    @property
    def model_bundle_path(self) -> Path:
        return self.ml_artifacts_dir / "liquidity_model_bundle.joblib"

    @property
    def evaluation_report_path(self) -> Path:
        return self.ml_artifacts_dir / "evaluation_report.json"

    def ensure_directories(self) -> None:
        self.ml_artifacts_dir.mkdir(parents=True, exist_ok=True)


def get_ml_config(ensure_dirs: bool = True) -> MLConfig:
    cfg = MLConfig()
    if ensure_dirs:
        cfg.ensure_directories()
    return cfg
