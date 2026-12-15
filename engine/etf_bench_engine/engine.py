"""Frozen deterministic daily backtest engine (4-step unadjusted ledger state machine)."""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import math
import numpy as np
import pandas as pd

from .config import RuleProfile, LIVE_BASELINE_PROFILE
from .data_loader import DataBundle
from .strategy_api import BaseStrategy, StrategyContext, StrategyOrderPlan


@dataclass
class TradeRecord:
    date: str
    code: str
    side: str               # "BUY" or "SELL"
    reason: str             # "REBALANCE", "T0_INTRADAY_STOP", "T0_INTRADAY_TP"
    shares: int
    raw_price: float
    exec_price: float
    gross_amount: float
    commission: float
    net_cash_flow: float    # negative for BUY, positive for SELL


@dataclass
class BacktestResult:
    strategy_name: str
    pool_id: str
    start_date: str
    end_date: str
    profile: RuleProfile
    equity_curve: pd.DataFrame       # date, equity, available_cash, div_receivable, market_value, idle_cash_ratio, daily_ret, turnover
    trades: pd.DataFrame             # TradeRecord table
    diagnostics: Dict[str, float] = field(default_factory=dict)


class BacktestEngine:
    """Versioned, zero-lookahead, deterministic daily ETF backtest engine."""

    def __init__(self, bundle: DataBundle, profile: RuleProfile = LIVE_BASELINE_PROFILE):
        self.bundle = bundle
        self.profile = profile

    def _compute_commission(self, gross_amount: float) -> float:
        if gross_amount <= 0:
            return 0.0
        return max(gross_amount * self.profile.commission_rate, self.profile.min_commission)

    def _is_open_limit_locked(self, t_idx: int, ci: int, side: str) -> bool:
        """Check 10%/20% board-specific open limit-up (BUY) / limit-down (SELL) lock."""
        if t_idx <= 0:
            return False
        o_px = self.bundle.o[t_idx, ci]
        h_px = self.bundle.h[t_idx, ci]
        l_px = self.bundle.l[t_idx, ci]
        pre_c = self.bundle.val_close[t_idx - 1, ci]
        if not (np.isfinite(o_px) and np.isfinite(pre_c) and pre_c > 0):
            return True

        div_d = self.bundle.div_d[t_idx, ci]
        split_k = self.bundle.split_k[t_idx, ci]
        ref_pre = round((pre_c - div_d) / split_k, 3)
        if ref_pre <= 0:
            return False

        limit_pct = self.bundle.get_limit_pct(ci, str(self.bundle.dates[t_idx]))
        limit_up = round(ref_pre * (1.0 + limit_pct), 3)
        limit_down = round(ref_pre * (1.0 - limit_pct), 3)

        one_word = (abs(o_px - h_px) < 1e-6) and (abs(o_px - l_px) < 1e-6)
        if side == "BUY":
            if o_px >= limit_up - 1e-6:
                return True
            if one_word and (o_px / ref_pre - 1.0) >= (limit_pct - 0.005):
                return True
            return False
        else:  # SELL
            if o_px <= limit_down + 1e-6:
                return True
            if one_word and (o_px / ref_pre - 1.0) <= -(limit_pct - 0.005):
                return True
            return False

    def run(
        self,
        strategy: BaseStrategy,
        pool_id: str,
        start_date: str,
        end_date: str,
    ) -> BacktestResult:
        """Execute deterministic daily simulation over [start_date, end_date]."""
        b = self.bundle
        p = self.profile

        pool_codes = b.get_pool_codes(pool_id)
        pool_indices = np.array([b.code_to_idx[c] for c in pool_codes], dtype=np.int32)

        # Locate date index slice
        date_mask = (b.dates >= start_date) & (b.dates <= end_date)
        run_indices = np.flatnonzero(date_mask)
        if run_indices.size == 0:
            raise ValueError(f"No trading dates in [{start_date}, {end_date}]")

        # Ledger state
        available_cash: float = float(p.initial_cash)
        positions: Dict[str, int] = {}                # code -> unadjusted shares (> 0)
        t1_locked: Dict[str, int] = {}                # code -> shares bought today (for T+1)
        pending_divs: List[Tuple[int, float]] = []    # list of (settle_t_idx, amount)
        pending_plan: Optional[StrategyOrderPlan] = None
        pending_eligible_new: frozenset = frozenset()

        # Diagnostic counters
        lot_size_skip_count = 0
        target_buy_signal_count = 0
        suspended_hold_days = 0
        limit_blocked_orders = 0
        t1_blocked_sells = 0
        abnormal_vol_qdii_buys = 0
        total_buy_count = 0

        records: List[Dict] = []
        trades: List[TradeRecord] = []
        prev_equity = float(p.initial_cash)

        for step_num, t_idx in enumerate(run_indices):
            date_str = str(b.dates[t_idx])
            day_turnover_amt = 0.0

            # ------------------------------------------------------------------
            # STEP 1: Pre-open corporate actions (split_k, div_d -> receivable, settle due)
            # ------------------------------------------------------------------
            # 1a. Settle matured dividends into available_cash
            if pending_divs:
                still_pending = []
                for settle_idx, amt in pending_divs:
                    if t_idx >= settle_idx:
                        available_cash += amt
                    else:
                        still_pending.append((settle_idx, amt))
                pending_divs = still_pending

            # 1b. Apply split_k and record div_d for held positions (deterministic sorted order)
            for code in sorted(list(positions.keys())):
                sh = positions[code]
                if sh <= 0:
                    continue
                ci = b.code_to_idx[code]
                sk = b.split_k[t_idx, ci]
                dd = b.div_d[t_idx, ci]
                if dd > 0.0:
                    div_cash = sh * dd
                    if p.div_pay_lag_days <= 0:
                        available_cash += div_cash
                    else:
                        pending_divs.append((t_idx + p.div_pay_lag_days, div_cash))
                if abs(sk - 1.0) > 1e-9:
                    # Preserve integer shares on split (fractional residual paid as cash if any)
                    exact_new = sh * sk
                    new_sh = int(math.floor(exact_new + 1e-9))
                    positions[code] = new_sh

            # New trading day unlocks previous day's T+1 positions
            t1_locked.clear()

            # Compute open equity (trading open if tradable else LOCF valuation close)
            div_rec_total = sum(amt for _, amt in pending_divs)
            open_mv = 0.0
            for code, sh in positions.items():
                ci = b.code_to_idx[code]
                px = b.o[t_idx, ci] if b.is_tradable[t_idx, ci] else b.val_close[t_idx, ci]
                if np.isfinite(px):
                    open_mv += sh * px
            equity_open = available_cash + div_rec_total + open_mv

            # Track shares bought today for T+0 intraday conditional order eligibility
            bought_today_codes: set = set()

            # ------------------------------------------------------------------
            # STEP 2 & 3: Execute pending plan from T-1 close at T open
            # ------------------------------------------------------------------
            if pending_plan is not None and equity_open > 0:
                raw_tw = pending_plan.target_weights or {}
                # Sanitize weights: non-negative, deterministic sorted order, cap total <= 1.0
                clean_tw: Dict[str, float] = {}
                for code in sorted(raw_tw.keys()):
                    w = float(raw_tw[code])
                    if w > 1e-9 and code in b.code_to_idx:
                        clean_tw[code] = w
                w_sum = sum(clean_tw.values())
                if w_sum > 1.0 + 1e-9:
                    clean_tw = {k: v / w_sum for k, v in clean_tw.items()}

                all_action_codes = sorted(set(positions.keys()).union(set(clean_tw.keys())))

                # ---- STEP 2: SELL-FIRST ----
                for code in all_action_codes:
                    cur_sh = positions.get(code, 0)
                    if cur_sh <= 0:
                        continue
                    ci = b.code_to_idx[code]
                    tgt_w = clean_tw.get(code, 0.0)
                    o_px = b.o[t_idx, ci]
                    tradable = bool(
                        b.is_tradable[t_idx, ci]
                        and (b.amt_est[t_idx, ci] >= p.min_daily_amt_tradable)
                    )
                    if not tradable:
                        continue

                    cur_val = cur_sh * o_px
                    cur_w = cur_val / equity_open
                    is_full_exit = tgt_w <= 1e-9

                    if not is_full_exit:
                        tgt_val = tgt_w * equity_open
                        if tgt_val >= cur_val:
                            continue  # not a sell
                        diff_val = cur_val - tgt_val
                        diff_w = cur_w - tgt_w
                        # Min rebalance deadband for non-liquidation trims
                        if diff_w < p.min_rebalance_weight_diff and diff_val < p.min_rebalance_amount:
                            continue
                        tgt_sh = int(math.floor((tgt_val / o_px) / p.lot_size)) * p.lot_size
                        sell_sh = cur_sh - tgt_sh
                    else:
                        sell_sh = cur_sh

                    if sell_sh <= 0:
                        continue

                    # T+1 lock check
                    if b.is_a_t1[ci]:
                        sellable = cur_sh - t1_locked.get(code, 0)
                        if sellable <= 0:
                            t1_blocked_sells += 1
                            continue
                        sell_sh = min(sell_sh, sellable)

                    # Open limit-down check
                    if self._is_open_limit_locked(t_idx, ci, "SELL"):
                        limit_blocked_orders += 1
                        continue

                    exec_px = o_px * (1.0 - p.slippage_rate)
                    gross = sell_sh * exec_px
                    comm = self._compute_commission(gross)
                    net_cf = gross - comm

                    available_cash += net_cf
                    day_turnover_amt += gross
                    rem = cur_sh - sell_sh
                    if rem <= 0:
                        positions.pop(code, None)
                    else:
                        positions[code] = rem

                    trades.append(TradeRecord(
                        date=date_str, code=code, side="SELL", reason="REBALANCE",
                        shares=sell_sh, raw_price=o_px, exec_price=exec_px,
                        gross_amount=gross, commission=comm, net_cash_flow=net_cf,
                    ))

                # ---- STEP 3: BUY PRO-RATA SCALING (order-independent, cash >= 0) ----
                buy_candidates: List[Tuple[str, int, float, float]] = []  # (code, shares, o_px, est_cost)
                for code in sorted(clean_tw.keys()):
                    tgt_w = clean_tw[code]
                    if tgt_w <= 1e-9:
                        continue
                    ci = b.code_to_idx[code]
                    cur_sh = positions.get(code, 0)
                    # Asymmetric liquidity gate: only blocks new entries / additions
                    if code not in pending_eligible_new:
                        continue
                    tradable = bool(
                        b.is_tradable[t_idx, ci]
                        and (b.amt_est[t_idx, ci] >= p.min_daily_amt_tradable)
                    )
                    if not tradable:
                        continue
                    if self._is_open_limit_locked(t_idx, ci, "BUY"):
                        limit_blocked_orders += 1
                        continue

                    o_px = b.o[t_idx, ci]
                    exec_px = o_px * (1.0 + p.slippage_rate)
                    cur_val = cur_sh * o_px
                    cur_w = cur_val / equity_open
                    tgt_val = tgt_w * equity_open
                    if tgt_val <= cur_val:
                        continue

                    is_new_entry = (cur_sh == 0)
                    diff_val = tgt_val - cur_val
                    diff_w = tgt_w - cur_w
                    if (not is_new_entry) and (diff_w < p.min_rebalance_weight_diff) and (diff_val < p.min_rebalance_amount):
                        continue

                    target_buy_signal_count += 1
                    desired_sh = int(math.floor((diff_val / (exec_px * (1.0 + p.commission_rate))) / p.lot_size)) * p.lot_size
                    if desired_sh <= 0:
                        lot_size_skip_count += 1
                        continue
                    est_gross = desired_sh * exec_px
                    est_cost = est_gross + self._compute_commission(est_gross)
                    buy_candidates.append((code, desired_sh, o_px, est_cost))

                if buy_candidates:
                    total_buy_need = sum(x[3] for x in buy_candidates)
                    scale = 1.0 if total_buy_need <= available_cash else (available_cash / total_buy_need if total_buy_need > 0 else 0.0)
                    for code, desired_sh, o_px, _ in buy_candidates:
                        ci = b.code_to_idx[code]
                        exec_px = o_px * (1.0 + p.slippage_rate)
                        if scale < 1.0:
                            scaled_sh = int(math.floor((desired_sh * scale) / p.lot_size)) * p.lot_size
                        else:
                            scaled_sh = desired_sh
                        if scaled_sh <= 0:
                            lot_size_skip_count += 1
                            continue
                        # Guard against floating-point overshoot so available_cash >= 0 strictly
                        while scaled_sh > 0:
                            gross = scaled_sh * exec_px
                            comm = self._compute_commission(gross)
                            if gross + comm <= available_cash + 1e-9:
                                break
                            scaled_sh -= p.lot_size
                        if scaled_sh <= 0:
                            lot_size_skip_count += 1
                            continue

                        gross = scaled_sh * exec_px
                        comm = self._compute_commission(gross)
                        available_cash = max(0.0, available_cash - (gross + comm))
                        day_turnover_amt += gross
                        positions[code] = positions.get(code, 0) + scaled_sh
                        bought_today_codes.add(code)
                        total_buy_count += 1
                        if b.is_a_t1[ci]:
                            t1_locked[code] = t1_locked.get(code, 0) + scaled_sh
                        elif b.adv20[t_idx, ci] > 0 and b.amt_est[t_idx, ci] > 5.0 * b.adv20[t_idx, ci]:
                            abnormal_vol_qdii_buys += 1

                        trades.append(TradeRecord(
                            date=date_str, code=code, side="BUY", reason="REBALANCE",
                            shares=scaled_sh, raw_price=o_px, exec_price=exec_px,
                            gross_amount=gross, commission=comm, net_cash_flow=-(gross + comm),
                        ))

                # ---- STEP 3.5: T+0 INTRADAY DETERMINISTIC CONDITIONAL ORDERS ----
                # Strictly pre-open deterministic stop/TP price only; NEVER uses T close to trigger.
                stop_map = pending_plan.intraday_stop_prices or {}
                tp_map = pending_plan.intraday_take_profit_prices or {}
                if stop_map or tp_map:
                    for code in sorted(list(positions.keys())):
                        ci = b.code_to_idx[code]
                        if b.is_a_t1[ci]:
                            continue  # T+1 assets cannot exit same-day
                        if not b.is_tradable[t_idx, ci]:
                            continue
                        sh = positions.get(code, 0)
                        if sh <= 0:
                            continue
                        o_px = b.o[t_idx, ci]
                        h_px = b.h[t_idx, ci]
                        l_px = b.l[t_idx, ci]
                        stop_px = stop_map.get(code)
                        tp_px = tp_map.get(code)
                        hit_stop = (stop_px is not None) and np.isfinite(l_px) and (l_px <= stop_px)
                        hit_tp = (tp_px is not None) and np.isfinite(h_px) and (h_px >= tp_px)
                        # Conservative priority: if both hit on same bar, stop triggers first
                        if hit_stop:
                            raw_fill = min(o_px, float(stop_px))
                            reason = "T0_INTRADAY_STOP"
                        elif hit_tp:
                            raw_fill = max(o_px, float(tp_px))
                            reason = "T0_INTRADAY_TP"
                        else:
                            continue
                        exec_px = raw_fill * (1.0 - p.slippage_rate)
                        gross = sh * exec_px
                        comm = self._compute_commission(gross)
                        net_cf = gross - comm
                        available_cash += net_cf
                        day_turnover_amt += gross
                        positions.pop(code, None)
                        trades.append(TradeRecord(
                            date=date_str, code=code, side="SELL", reason=reason,
                            shares=sh, raw_price=raw_fill, exec_price=exec_px,
                            gross_amount=gross, commission=comm, net_cash_flow=net_cf,
                        ))

            # ------------------------------------------------------------------
            # STEP 4: Daily Close Mark-to-Market Valuation (LOCF on suspended days)
            # ------------------------------------------------------------------
            close_mv = 0.0
            for code, sh in positions.items():
                ci = b.code_to_idx[code]
                if not b.is_tradable[t_idx, ci]:
                    suspended_hold_days += 1
                px = b.val_close[t_idx, ci]
                if np.isfinite(px):
                    close_mv += sh * px

            div_rec_total = sum(amt for _, amt in pending_divs)
            equity = available_cash + div_rec_total + close_mv
            daily_ret = (equity / prev_equity - 1.0) if prev_equity > 0 else 0.0
            idle_cash_ratio = available_cash / equity if equity > 0 else 1.0
            turnover = day_turnover_amt / equity if equity > 0 else 0.0

            records.append({
                "date": date_str,
                "equity": equity,
                "available_cash": available_cash,
                "div_receivable": div_rec_total,
                "market_value": close_mv,
                "idle_cash_ratio": idle_cash_ratio,
                "daily_ret": daily_ret,
                "turnover": turnover,
            })
            prev_equity = equity

            # ------------------------------------------------------------------
            # STEP 5: After T close, call strategy strictly with t <= T context
            # ------------------------------------------------------------------
            if step_num < run_indices.size - 1:
                eligible_new = b.get_eligible_new_codes(t_idx, pool_indices, p)
                ctx = StrategyContext(
                    date_idx=int(t_idx),
                    date=date_str,
                    pool_codes=pool_codes,
                    eligible_new_codes=eligible_new,
                    positions=dict(positions),
                    available_cash=available_cash,
                    total_equity=equity,
                    _bundle=b,
                )
                pending_plan = strategy.generate_plan(ctx)
                pending_eligible_new = eligible_new

        eq_df = pd.DataFrame(records)
        trades_df = pd.DataFrame([t.__dict__ for t in trades]) if trades else pd.DataFrame(
            columns=["date", "code", "side", "reason", "shares", "raw_price", "exec_price", "gross_amount", "commission", "net_cash_flow"]
        )

        diagnostics = {
            "lot_size_skip_count": float(lot_size_skip_count),
            "target_buy_signal_count": float(target_buy_signal_count),
            "lot_size_skip_rate": float(lot_size_skip_count / target_buy_signal_count) if target_buy_signal_count > 0 else 0.0,
            "suspended_hold_days": float(suspended_hold_days),
            "limit_blocked_orders": float(limit_blocked_orders),
            "t1_blocked_sells": float(t1_blocked_sells),
            "avg_idle_cash_ratio": float(eq_df["idle_cash_ratio"].mean()),
            "annual_turnover": float(eq_df["turnover"].mean() * p.annual_trading_days),
            "total_trades": float(len(trades_df)),
            "abnormal_vol_qdii_buy_ratio": float(abnormal_vol_qdii_buys / total_buy_count) if total_buy_count > 0 else 0.0,
        }

        return BacktestResult(
            strategy_name=strategy.name,
            pool_id=pool_id,
            start_date=start_date,
            end_date=end_date,
            profile=p,
            equity_curve=eq_df,
            trades=trades_df,
            diagnostics=diagnostics,
        )
