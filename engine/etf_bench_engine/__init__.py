"""etf_bench_engine: Versioned, deterministic daily ETF benchmark backtest engine."""
from pathlib import Path

__version__ = (Path(__file__).parent / "VERSION").read_text(encoding="utf-8").strip()

from .config import (
    RuleProfile,
    LIVE_BASELINE_PROFILE,
    SLIPPAGE_TIERS,
    TIME_WINDOWS,
    POOL_BASELINES,
)
from .data_loader import DataBundle, load_data_bundle
from .strategy_api import BaseStrategy, StrategyContext, StrategyOrderPlan
from .engine import BacktestEngine, BacktestResult
from .metrics import (
    evaluate_strategy,
    compute_scorecard,
    compute_hard_gates,
    compute_correlation_matrices,
    compute_dsr,
    compute_block_bootstrap_pvalue,
)
from .manifest import build_run_manifest, verify_manifest_comparability, compute_engine_core_sha256

__all__ = [
    "__version__",
    "RuleProfile",
    "LIVE_BASELINE_PROFILE",
    "SLIPPAGE_TIERS",
    "TIME_WINDOWS",
    "POOL_BASELINES",
    "DataBundle",
    "load_data_bundle",
    "BaseStrategy",
    "StrategyContext",
    "StrategyOrderPlan",
    "BacktestEngine",
    "BacktestResult",
    "evaluate_strategy",
    "compute_scorecard",
    "compute_hard_gates",
    "compute_correlation_matrices",
    "compute_dsr",
    "compute_block_bootstrap_pvalue",
    "build_run_manifest",
    "verify_manifest_comparability",
    "compute_engine_core_sha256",
]
