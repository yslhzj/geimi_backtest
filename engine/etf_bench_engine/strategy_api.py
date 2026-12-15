"""Strategy contract: enforces zero look-ahead (t <= T) and uniform output."""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Dict, Optional
import numpy as np


@dataclass
class StrategyOrderPlan:
    """Target allocation output by a strategy after day T close.

    - target_weights: dict[code, weight] with non-negative weights summing <= 1.0.
      Codes omitted from target_weights are liquidated to 0.
    - intraday_stop_prices: optional dict[code, stop_price] for T+0 assets ONLY,
      representing pre-open deterministic hard stop prices (computed strictly from
      t <= T data and optionally T+1 open). Never uses T+1 close.
    - intraday_take_profit_prices: optional dict[code, tp_price] for T+0 assets ONLY.
    """
    target_weights: Dict[str, float] = field(default_factory=dict)
    intraday_stop_prices: Dict[str, float] = field(default_factory=dict)
    intraday_take_profit_prices: Dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class StrategyContext:
    """Read-only snapshot passed to strategy at date T close (strictly t <= T)."""
    date_idx: int
    date: str
    pool_codes: tuple
    eligible_new_codes: frozenset     # codes passing ADV5 >= 20M & listed >= 120 bars at T
    positions: Dict[str, int]         # current unadjusted shares held at T close
    available_cash: float
    total_equity: float
    # Indexer helper into precomputed numpy panels (sliced strictly to [:date_idx + 1])
    _bundle: object = field(repr=False)

    def get_rolling_qfq_close(self, code: str, lookback: int) -> np.ndarray:
        """Return rolling QFQ close prices for [T - lookback + 1 .. T] normalized to T."""
        return self._bundle.get_rolling_qfq_series(code, "c", self.date_idx, lookback)

    def get_rolling_qfq_ohlc(self, code: str, lookback: int) -> Dict[str, np.ndarray]:
        """Return rolling QFQ o/h/l/c arrays for [T - lookback + 1 .. T] normalized to T."""
        return {
            k: self._bundle.get_rolling_qfq_series(code, k, self.date_idx, lookback)
            for k in ("o", "h", "l", "c")
        }

    def get_csi300_close(self, lookback: int) -> np.ndarray:
        """Return CSI 300 close series strictly up to date T."""
        return self._bundle.get_csi300_series("c", self.date_idx, lookback)

    def get_iopv_premium(self, code: str) -> Optional[float]:
        """Reserved hook for future IOPV premium rate data (returns None when absent)."""
        return None


class BaseStrategy(ABC):
    """Abstract base class every evaluated strategy must implement."""
    name: str = "unnamed_strategy"
    track: str = "rotation"  # "rotation" or "timing"

    def __init__(self, params: Optional[Dict] = None):
        self.params: Dict = dict(params or {})

    @abstractmethod
    def generate_plan(self, ctx: StrategyContext) -> StrategyOrderPlan:
        """Compute next-day target weights strictly using ctx (t <= T)."""
        raise NotImplementedError
