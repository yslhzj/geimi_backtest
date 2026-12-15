"""Golden Regression Test Suite for etf_bench_engine v1.0.0."""
from pathlib import Path
import hashlib
import unittest
import numpy as np
import pandas as pd

from etf_bench_engine.config import RuleProfile, LIVE_BASELINE_PROFILE
from etf_bench_engine.data_loader import build_data_bundle_from_frames, load_data_bundle
from etf_bench_engine.strategy_api import BaseStrategy, StrategyContext, StrategyOrderPlan
from etf_bench_engine.engine import BacktestEngine
from etf_bench_engine.metrics import (
    compute_basic_stats,
    compute_hard_gates,
    compute_scorecard,
    compute_dsr,
    compute_block_bootstrap_pvalue,
)
from etf_bench_engine.manifest import (
    build_run_manifest,
    verify_manifest_comparability,
    compute_engine_core_sha256,
)


def _make_synthetic_bundle(
    dates,
    rows_by_code,
    meta_rows,
):
    daily_rows = []
    for code, rows in rows_by_code.items():
        for r in rows:
            daily_rows.append({
                "code": code,
                "date": r["date"],
                "o": r["o"],
                "h": r.get("h", max(r["o"], r["c"])),
                "l": r.get("l", min(r["o"], r["c"])),
                "c": r["c"],
                "v": r.get("v", 1_000_000.0),
                "amt_est": r.get("amt_est", r.get("v", 1_000_000.0) * 100.0 * r["c"]),
                "split_k": r.get("split_k", 1.0),
                "div_d": r.get("div_d", 0.0),
                "cum_f": r.get("cum_f", 1.0),
                "is_ohlc_rounding_glitch": r.get("is_ohlc_rounding_glitch", False),
            })
    daily_df = pd.DataFrame(daily_rows)
    meta_df = pd.DataFrame(meta_rows)
    csi_df = pd.DataFrame({"date": dates, "c": np.linspace(4000.0, 4100.0, len(dates))})
    return build_data_bundle_from_frames(daily_df, meta_df, csi_df, common_end_date=dates[-1])


class _StaticWeightStrategy(BaseStrategy):
    name = "static_weight"

    def __init__(self, weights_by_date, stops_by_date=None, tps_by_date=None):
        super().__init__()
        self.weights_by_date = weights_by_date
        self.stops_by_date = stops_by_date or {}
        self.tps_by_date = tps_by_date or {}

    def generate_plan(self, ctx: StrategyContext) -> StrategyOrderPlan:
        return StrategyOrderPlan(
            target_weights=self.weights_by_date.get(ctx.date, {}),
            intraday_stop_prices=self.stops_by_date.get(ctx.date, {}),
            intraday_take_profit_prices=self.tps_by_date.get(ctx.date, {}),
        )


class GoldenRegressionTests(unittest.TestCase):
    def setUp(self):
        self.fast_profile = LIVE_BASELINE_PROFILE.with_overrides(
            min_adv5_amt=0.0,
            min_listed_days=1,
            min_daily_amt_tradable=0.0,
        )

    def test_01_exact_lot_commission_slippage_and_cash(self):
        """Hand-calculated 100,000 RMB buy of 3.33 RMB ETF with 0.05% slip & 0.005% comm."""
        dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
        bundle = _make_synthetic_bundle(
            dates,
            {"510300": [
                {"date": "2024-01-02", "o": 3.33, "c": 3.33},
                {"date": "2024-01-03", "o": 3.33, "c": 3.33},
                {"date": "2024-01-04", "o": 3.33, "c": 3.33},
            ]},
            [{"code": "510300", "name": "沪深300ETF", "index_name": "沪深300",
              "is_a_t1_stock": True, "is_unique_index_rep_all": True, "is_unique_index_rep_a_t1": True}],
        )
        strat = _StaticWeightStrategy({"2024-01-02": {"510300": 1.0}, "2024-01-03": {"510300": 1.0}})
        res = BacktestEngine(bundle, self.fast_profile).run(strat, "Pool-A", dates[0], dates[-1])

        self.assertEqual(len(res.trades), 1)
        tr = res.trades.iloc[0]
        exec_px = 3.33 * 1.0005
        expected_shares = int((100_000.0 / (exec_px * 1.00005)) // 100) * 100
        expected_gross = expected_shares * exec_px
        expected_comm = expected_gross * 0.00005
        expected_cash = 100_000.0 - expected_gross - expected_comm

        self.assertEqual(int(tr["shares"]), expected_shares)
        self.assertAlmostEqual(tr["commission"], expected_comm, places=6)
        self.assertAlmostEqual(res.equity_curve.iloc[1]["available_cash"], expected_cash, places=6)
        self.assertGreaterEqual(res.equity_curve["available_cash"].min(), 0.0)

    def test_02_split_zero_jump_and_doubled_shares(self):
        """split_k = 2.0 doubles shares & halves price with zero equity jump."""
        dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
        bundle = _make_synthetic_bundle(
            dates,
            {"510300": [
                {"date": "2024-01-02", "o": 4.00, "c": 4.00, "split_k": 1.0, "cum_f": 1.0},
                {"date": "2024-01-03", "o": 4.00, "c": 4.00, "split_k": 1.0, "cum_f": 1.0},
                {"date": "2024-01-04", "o": 2.00, "c": 2.00, "split_k": 2.0, "cum_f": 2.0},
            ]},
            [{"code": "510300", "name": "沪深300ETF", "index_name": "沪深300",
              "is_a_t1_stock": True, "is_unique_index_rep_all": True, "is_unique_index_rep_a_t1": True}],
        )
        strat = _StaticWeightStrategy({"2024-01-02": {"510300": 1.0}, "2024-01-03": {"510300": 1.0}})
        res = BacktestEngine(bundle, self.fast_profile).run(strat, "Pool-A", dates[0], dates[-1])

        eq_day1 = res.equity_curve.iloc[1]["equity"]
        eq_day2 = res.equity_curve.iloc[2]["equity"]
        self.assertAlmostEqual(eq_day1, eq_day2, places=6)
        self.assertAlmostEqual(res.equity_curve.iloc[2]["daily_ret"], 0.0, places=9)

    def test_03_dividend_four_day_settlement_lag(self):
        """div_d = 0.10 enters div_receivable on ex-date (zero equity jump) & settles at T_ex + 4."""
        dates = [f"2024-01-0{i}" for i in range(2, 10)]  # 8 trading days
        rows = []
        for idx, d in enumerate(dates):
            if idx < 2:
                rows.append({"date": d, "o": 2.00, "c": 2.00, "div_d": 0.0})
            elif idx == 2:
                rows.append({"date": d, "o": 1.90, "c": 1.90, "div_d": 0.10})
            else:
                rows.append({"date": d, "o": 1.90, "c": 1.90, "div_d": 0.0})
        bundle = _make_synthetic_bundle(
            dates, {"510300": rows},
            [{"code": "510300", "name": "沪深300ETF", "index_name": "沪深300",
              "is_a_t1_stock": True, "is_unique_index_rep_all": True, "is_unique_index_rep_a_t1": True}],
        )
        strat = _StaticWeightStrategy({d: {"510300": 1.0} for d in dates})
        res = BacktestEngine(bundle, self.fast_profile).run(strat, "Pool-A", dates[0], dates[-1])
        eq = res.equity_curve
        bought_sh = int(res.trades.iloc[0]["shares"])
        expected_div = bought_sh * 0.10

        # Ex-date is idx=2: zero equity jump, receivable == expected_div, cash unchanged
        self.assertAlmostEqual(eq.iloc[2]["equity"], eq.iloc[1]["equity"], places=6)
        self.assertAlmostEqual(eq.iloc[2]["div_receivable"], expected_div, places=6)
        self.assertAlmostEqual(eq.iloc[2]["available_cash"], eq.iloc[1]["available_cash"], places=6)
        # Still pending at idx=5 (ex_date + 3)
        self.assertAlmostEqual(eq.iloc[5]["div_receivable"], expected_div, places=6)
        # Settled into available_cash at idx=6 (ex_date + 4) and immediately eligible for reinvestment
        self.assertAlmostEqual(eq.iloc[6]["div_receivable"], 0.0, places=6)
        reinvest_trades = res.trades[res.trades["date"] == dates[6]]
        self.assertEqual(len(reinvest_trades), 1)
        # Ensure zero reinvestment occurred during the 4-day lag (dates[2..5])
        early_trades = res.trades[res.trades["date"].isin(dates[2:6])]
        self.assertEqual(len(early_trades), 0)

    def test_04_t1_vs_t0_intraday_stop_and_conservative_priority(self):
        """T+1 ignores same-day stop; T+0 fills stop conservatively when both stop & TP hit."""
        dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
        bundle = _make_synthetic_bundle(
            dates,
            {
                "510300": [  # T+1
                    {"date": "2024-01-02", "o": 2.00, "c": 2.00},
                    {"date": "2024-01-03", "o": 2.00, "h": 2.15, "l": 1.85, "c": 1.95},
                    {"date": "2024-01-04", "o": 1.95, "c": 1.95},
                ],
                "518880": [  # T+0
                    {"date": "2024-01-02", "o": 5.00, "c": 5.00},
                    {"date": "2024-01-03", "o": 5.00, "h": 5.30, "l": 4.70, "c": 5.20},
                    {"date": "2024-01-04", "o": 5.20, "c": 5.20},
                ],
            },
            [
                {"code": "510300", "name": "沪深300ETF", "index_name": "沪深300",
                 "is_a_t1_stock": True, "is_unique_index_rep_all": True, "is_unique_index_rep_a_t1": True},
                {"code": "518880", "name": "黄金ETF", "index_name": "黄金",
                 "is_a_t1_stock": False, "is_unique_index_rep_all": True, "is_unique_index_rep_a_t1": False},
            ],
        )
        strat = _StaticWeightStrategy(
            weights_by_date={"2024-01-02": {"510300": 0.5, "518880": 0.5}},
            stops_by_date={"2024-01-02": {"510300": 1.90, "518880": 4.80}},
            tps_by_date={"2024-01-02": {"518880": 5.25}},  # both stop & TP hit on 2024-01-03
        )
        res = BacktestEngine(bundle, self.fast_profile).run(strat, "Pool-C", dates[0], dates[-1])
        day1_sells = res.trades[(res.trades["date"] == "2024-01-03") & (res.trades["side"] == "SELL")]
        # Only T+0 518880 exits same day, and STOP takes conservative priority over TP
        self.assertEqual(len(day1_sells), 1)
        self.assertEqual(day1_sells.iloc[0]["code"], "518880")
        self.assertEqual(day1_sells.iloc[0]["reason"], "T0_INTRADAY_STOP")
        self.assertAlmostEqual(day1_sells.iloc[0]["raw_price"], 4.80, places=6)

    def test_05_limit_up_10pct_vs_20pct_board(self):
        """Mainboard 510300 blocks BUY at +10% open; STAR 588000 allows +12% open, blocks +20%."""
        dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
        bundle = _make_synthetic_bundle(
            dates,
            {
                "510300": [
                    {"date": "2024-01-02", "o": 1.00, "c": 1.00},
                    {"date": "2024-01-03", "o": 1.10, "h": 1.10, "l": 1.08, "c": 1.10},  # +10% limit-up open
                    {"date": "2024-01-04", "o": 1.10, "c": 1.10},
                ],
                "588000": [
                    {"date": "2024-01-02", "o": 1.00, "c": 1.00},
                    {"date": "2024-01-03", "o": 1.12, "h": 1.15, "l": 1.10, "c": 1.12},  # +12% ok on 20% board
                    {"date": "2024-01-04", "o": 1.344, "h": 1.344, "l": 1.344, "c": 1.344},  # +20% limit-up
                ],
            },
            [
                {"code": "510300", "name": "沪深300ETF", "index_name": "沪深300",
                 "is_a_t1_stock": True, "is_unique_index_rep_all": True, "is_unique_index_rep_a_t1": True},
                {"code": "588000", "name": "科创50ETF", "index_name": "科创50",
                 "is_a_t1_stock": True, "is_unique_index_rep_all": True, "is_unique_index_rep_a_t1": True},
            ],
        )
        strat = _StaticWeightStrategy({"2024-01-02": {"510300": 0.5, "588000": 0.5}})
        res = BacktestEngine(bundle, self.fast_profile).run(strat, "Pool-A", dates[0], dates[-1])
        buys = res.trades[res.trades["side"] == "BUY"]
        self.assertEqual(list(buys["code"]), ["588000"])
        self.assertEqual(res.diagnostics["limit_blocked_orders"], 1.0)

    def test_06_sell_first_and_pro_rata_scaling_never_negative_cash(self):
        """When existing holding is limit-down locked, buys scale pro-rata with available_cash >= 0."""
        dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
        bundle = _make_synthetic_bundle(
            dates,
            {
                "510300": [
                    {"date": "2024-01-02", "o": 1.00, "c": 1.00},
                    {"date": "2024-01-03", "o": 1.00, "c": 1.00},
                    {"date": "2024-01-04", "o": 0.90, "h": 0.92, "l": 0.90, "c": 0.90},  # -10% limit-down open
                ],
                "510500": [
                    {"date": "2024-01-02", "o": 1.00, "c": 1.00},
                    {"date": "2024-01-03", "o": 1.00, "c": 1.00},
                    {"date": "2024-01-04", "o": 1.00, "c": 1.00},
                ],
                "510880": [
                    {"date": "2024-01-02", "o": 1.00, "c": 1.00},
                    {"date": "2024-01-03", "o": 1.00, "c": 1.00},
                    {"date": "2024-01-04", "o": 1.00, "c": 1.00},
                ],
            },
            [
                {"code": c, "name": c, "index_name": c,
                 "is_a_t1_stock": True, "is_unique_index_rep_all": True, "is_unique_index_rep_a_t1": True}
                for c in ("510300", "510500", "510880")
            ],
        )
        # Day 0 -> buy 80% 510300 (leaves ~20k cash). Day 1 -> rotate to 50% 510500 + 50% 510880.
        # On Day 2, 510300 is limit-down locked, so only ~20k cash is available -> pro-rata ~10k each.
        strat = _StaticWeightStrategy({
            "2024-01-02": {"510300": 0.8},
            "2024-01-03": {"510500": 0.5, "510880": 0.5},
        })
        res = BacktestEngine(bundle, self.fast_profile).run(strat, "Pool-A", dates[0], dates[-1])
        self.assertGreaterEqual(res.equity_curve["available_cash"].min(), 0.0)
        day2_buys = res.trades[(res.trades["date"] == "2024-01-04") & (res.trades["side"] == "BUY")]
        self.assertEqual(len(day2_buys), 2)
        # Pro-rata symmetric allocation between 510500 and 510880
        self.assertEqual(int(day2_buys.iloc[0]["shares"]), int(day2_buys.iloc[1]["shares"]))

    def test_07_rolling_qfq_zero_lookahead(self):
        """Rolling QFQ at T before a split at T+1 must not leak future cum_f."""
        dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
        bundle = _make_synthetic_bundle(
            dates,
            {"510300": [
                {"date": "2024-01-02", "o": 4.00, "c": 4.00, "cum_f": 1.0},
                {"date": "2024-01-03", "o": 4.20, "c": 4.20, "cum_f": 1.0},
                {"date": "2024-01-04", "o": 2.10, "c": 2.10, "split_k": 2.0, "cum_f": 2.0},
            ]},
            [{"code": "510300", "name": "沪深300ETF", "index_name": "沪深300",
              "is_a_t1_stock": True, "is_unique_index_rep_all": True, "is_unique_index_rep_a_t1": True}],
        )
        # At T=1 (before split), rolling QFQ is [4.00, 4.20]
        s_before = bundle.get_rolling_qfq_series("510300", "c", 1, 2)
        np.testing.assert_allclose(s_before, [4.00, 4.20], rtol=1e-9)
        # At T=2 (after split), rolling QFQ is [2.00, 2.10, 2.10]
        s_after = bundle.get_rolling_qfq_series("510300", "c", 2, 3)
        np.testing.assert_allclose(s_after, [2.00, 2.10, 2.10], rtol=1e-9)

    def test_08_suspension_locf_valuation_no_phantom_trade(self):
        """Suspended day keeps is_tradable=False (no trade), while MTM uses LOCF close cleanly."""
        dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
        bundle = _make_synthetic_bundle(
            dates,
            {"512970": [
                {"date": "2024-01-02", "o": 1.00, "c": 1.00},
                {"date": "2024-01-03", "o": 1.00, "c": 1.05},
                # 2024-01-04 intentionally omitted (simulating 512970 lagging/suspension)
            ]},
            [{"code": "512970", "name": "大湾区ETF", "index_name": "大湾区",
              "is_a_t1_stock": True, "is_unique_index_rep_all": True, "is_unique_index_rep_a_t1": True}],
        )
        strat = _StaticWeightStrategy({"2024-01-02": {"512970": 1.0}, "2024-01-03": {}})
        res = BacktestEngine(bundle, self.fast_profile).run(strat, "Pool-A", dates[0], dates[-1])
        # Sell on 2024-01-04 is blocked because 512970 is suspended; equity remains finite & LOCF
        self.assertEqual(len(res.trades), 1)
        self.assertEqual(res.diagnostics["suspended_hold_days"], 1.0)
        self.assertAlmostEqual(res.equity_curve.iloc[2]["equity"], res.equity_curve.iloc[1]["equity"], places=6)

    def test_09_scorecard_absolute_bounds_and_manifest_guard(self):
        """Absolute scorecard stays in [0, 100], 0-param gets 5.5/7, manifest catches drift."""
        perfect = {
            "cagr": 0.25, "sharpe": 2.5, "mdd": 0.05, "calmar": 5.0,
            "max_underwater_days": 60.0, "worst_rolling_12m": 0.05, "ex_best_242d_cum_ret": 0.80,
        }
        bench = {"cagr": 0.03, "mdd": 0.30}
        reg = {"balanced_regime_win": 0.80}
        sc = compute_scorecard(perfect, bench, perfect, perfect, reg, 2.4, None, n_tunable_params=0)
        # 35 + 25 + 25 + (8 + 5.5) = 98.5
        self.assertAlmostEqual(sc["total_score"], 98.5, places=2)
        gates = compute_hard_gates(perfect, bench, 0.20, None, n_tunable_params=0)
        self.assertTrue(gates["passed_all_gates"])

        # DSR & bootstrap smoke check
        rng = np.random.default_rng(42)
        r_good = rng.normal(0.0020, 0.01, size=1000)
        r_bench = rng.normal(0.0001, 0.01, size=1000)
        self.assertGreater(compute_dsr(r_good, total_trials_count=10), 0.5)
        self.assertLess(compute_block_bootstrap_pvalue(r_good, r_bench), 0.10)

        # Manifest comparability guard
        m1 = {"engine": {"version": "1.0.0", "core_sha256": "aaa"}, "data": {"common_end_date": "2026-12-11", "data_files_sha256": {"a": "1"}}, "rule_profile": {"params_sha256": "x"}}
        m2 = {"engine": {"version": "1.0.0", "core_sha256": "bbb"}, "data": {"common_end_date": "2026-12-11", "data_files_sha256": {"a": "1"}}, "rule_profile": {"params_sha256": "x"}}
        ok, diffs = verify_manifest_comparability(m1, m2)
        self.assertFalse(ok)
        self.assertTrue(any("core_sha256" in d for d in diffs))

    def test_10_real_data_pool_counts_and_byte_identical_determinism(self):
        """Real dataset anchor: verifies 355/129/484 pools & byte-identical CSV across 2 runs."""
        data_dir = Path("/working_dir/c_0f6b139cc3f1b6e2/etf_workspace")
        if not (data_dir / "etf_daily_565_clean.parquet").exists():
            self.skipTest("Local cleaned ETF dataset not present")

        bundle = load_data_bundle(data_dir, LIVE_BASELINE_PROFILE)
        self.assertEqual(len(bundle.get_pool_codes("Pool-A")), 355)
        self.assertEqual(len(bundle.get_pool_codes("Pool-B")), 129)
        self.assertEqual(len(bundle.get_pool_codes("Pool-C")), 484)

        class _BuyHold510300(BaseStrategy):
            name = "bh_510300"
            track = "timing"

            def generate_plan(self, ctx: StrategyContext) -> StrategyOrderPlan:
                return StrategyOrderPlan(target_weights={"510300": 1.0})

        eng = BacktestEngine(bundle, LIVE_BASELINE_PROFILE)
        r1 = eng.run(_BuyHold510300(), "Pool-A", "2018-01-01", "2026-12-11")
        r2 = eng.run(_BuyHold510300(), "Pool-A", "2018-01-01", "2026-12-11")

        h1 = hashlib.sha256(r1.equity_curve.to_csv(index=False).encode("utf-8")).hexdigest()
        h2 = hashlib.sha256(r2.equity_curve.to_csv(index=False).encode("utf-8")).hexdigest()
        self.assertEqual(h1, h2)
        self.assertGreater(len(r1.equity_curve), 2100)
        self.assertGreaterEqual(r1.equity_curve["available_cash"].min(), 0.0)


if __name__ == "__main__":
    unittest.main()
