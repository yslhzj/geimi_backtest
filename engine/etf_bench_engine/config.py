"""Frozen benchmark rules, time windows, slippage tiers, and pool baselines."""
from dataclasses import dataclass, asdict
from typing import Dict, Tuple


@dataclass(frozen=True)
class RuleProfile:
    """Immutable trading and accounting rule configuration."""
    profile_id: str = "LIVE_100K_FREE5_COMM0P5BPS_SLIP5BPS"
    initial_cash: float = 100_000.0
    lot_size: int = 100
    commission_rate: float = 0.00005          # 万0.5 (0.005%), 免5
    min_commission: float = 0.0               # 免最低5元
    slippage_rate: float = 0.0005             # 0.05% 主基准单边滑点
    min_rebalance_weight_diff: float = 0.02   # < 2.0% 权重变动
    min_rebalance_amount: float = 1_000.0     # 且 < 1,000 元不调仓（非新建/清仓）
    div_pay_lag_days: int = 4                 # 现金分红在途 4 个交易日
    min_adv5_amt: float = 20_000_000.0        # ADV5 >= 2,000 万元（仅拦新开/加仓）
    min_listed_days: int = 120                # 上市 >= 120 有效交易日
    min_daily_amt_tradable: float = 1_000_000.0  # 当日 amt_est < 100 万禁成交
    common_end_date: str = "2026-12-11"
    annual_trading_days: int = 242
    risk_free_rate: float = 0.02              # 年化无风险利率 2.0%
    max_dd_hard_gate: float = 0.35            # 9 年最大回撤一票否决红线 35%

    def with_overrides(self, **kwargs) -> "RuleProfile":
        data = asdict(self)
        data.update(kwargs)
        return RuleProfile(**data)

    def to_dict(self) -> Dict:
        return asdict(self)


LIVE_BASELINE_PROFILE = RuleProfile()

SLIPPAGE_TIERS: Dict[str, float] = {
    "live_primary": 0.0005,   # 0.05% 实盘主基准
    "conservative": 0.0015,   # 0.15% 保守 / 跨境底线 / 对齐上轮
    "stress": 0.0025,         # 0.25% 极端压力测试
}

TIME_WINDOWS: Dict[str, Tuple[str, str]] = {
    "main_9y": ("2018-01-01", "2026-12-11"),       # 主考评分窗（9年）
    "is_5y": ("2018-01-01", "2022-12-31"),         # 样本内（5年）
    "oos_4y": ("2023-01-01", "2026-12-11"),        # 样本外 / 现代生态窗（4年）
    "crash_16y": ("2010-01-01", "2026-12-11"),     # 极端股灾体检窗（16年）
}

# 10 万元可精确落地的按池主躺平基线（均已核实 2018-01-02 前上市且 10 万下可成交）
POOL_BASELINES: Dict[str, Dict[str, float]] = {
    "Pool-A": {"510300": 1.0},
    "Pool-A-4Core": {
        "510300": 0.25,  # 沪深300
        "510500": 0.25,  # 中证500
        "159915": 0.25,  # 创业板
        "510880": 0.25,  # 红利
    },
    "Pool-B": {
        "159941": 0.25,  # 纳指ETF广发
        "159920": 0.25,  # 恒生ETF华夏
        "518880": 0.25,  # 黄金ETF华安
        "511220": 0.25,  # 城投债ETF海富通
    },
    "Pool-C": {
        "510300": 0.40,  # 沪深300
        "159941": 0.20,  # 纳指ETF广发
        "518880": 0.20,  # 黄金ETF华安
        "511220": 0.20,  # 城投债ETF海富通
    },
}

CHINEXT_20PCT_EFFECTIVE_DATE = "2020-08-24"
