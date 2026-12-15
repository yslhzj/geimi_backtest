"""Frozen v1.1.0 metrics: Hard Gates 1-5, Absolute 100-pt Scorecard, DSR, Bootstrap & Regimes."""
from typing import Dict, List, Optional, Tuple
import math
import numpy as np
import pandas as pd
from scipy.stats import norm

from .config import RuleProfile, LIVE_BASELINE_PROFILE


def _piecewise_linear(val: float, low: float, high: float, max_pts: float) -> float:
    """Absolute piecewise-linear mapping from [low, high] -> [0, max_pts]. Supports reversed bounds."""
    if not np.isfinite(val):
        return 0.0
    if high > low:
        ratio = (val - low) / (high - low)
    else:
        ratio = (low - val) / (low - high)
    return float(np.clip(ratio, 0.0, 1.0) * max_pts)


def compute_basic_stats(
    equity_curve: pd.DataFrame,
    profile: RuleProfile = LIVE_BASELINE_PROFILE,
) -> Dict[str, float]:
    """Compute core performance & risk metrics from daily equity_curve."""
    eq = equity_curve["equity"].to_numpy(dtype=np.float64)
    rets = equity_curve["daily_ret"].to_numpy(dtype=np.float64)
    n = len(eq)
    if n < 2:
        return {
            "total_return": 0.0, "cagr": 0.0, "sharpe": 0.0, "mdd": 0.0,
            "calmar": 0.0, "max_underwater_days": 0.0, "worst_rolling_12m": 0.0,
            "ex_best_242d_cum_ret": 0.0, "ex_top1pct_days_cagr": 0.0,
            "daily_cvar_95": 0.0, "monthly_cvar_95": 0.0, "max_consec_losing_months": 0.0,
        }

    N = profile.annual_trading_days
    rf_daily = profile.risk_free_rate / N
    total_ret = float(eq[-1] / eq[0] - 1.0)
    cagr = float((eq[-1] / eq[0]) ** (N / max(n - 1, 1)) - 1.0) if eq[-1] > 0 else -1.0

    ex = rets[1:] - rf_daily
    std_ex = float(np.std(ex, ddof=1)) if ex.size > 1 else 0.0
    sharpe = float(np.mean(ex) / std_ex * math.sqrt(N)) if std_ex > 1e-12 else 0.0

    # Max drawdown & max underwater days
    running_max = np.maximum.accumulate(eq)
    dd = 1.0 - eq / running_max
    mdd = float(np.max(dd))
    calmar = float(cagr / mdd) if mdd > 1e-9 else (10.0 if cagr > 0 else 0.0)

    uw = 0
    max_uw = 0
    for i in range(n):
        if eq[i] < running_max[i] - 1e-9:
            uw += 1
            if uw > max_uw:
                max_uw = uw
        else:
            uw = 0

    # Rolling 242-day worst & best window
    win = min(N, n - 1)
    if win >= 1:
        rolling_rets = eq[win:] / eq[:-win] - 1.0
        worst_12m = float(np.min(rolling_rets))
        best_start = int(np.argmax(rolling_rets))
        # Zero out daily returns inside [best_start + 1 .. best_start + win] and compound remaining
        r_copy = rets.copy()
        r_copy[best_start + 1: best_start + win + 1] = 0.0
        ex_best_242d = float(np.prod(1.0 + r_copy[1:]) - 1.0)
    else:
        worst_12m = total_ret
        ex_best_242d = 0.0

    # Ex Top 1% best days CAGR
    k_top = max(1, int(round((n - 1) * 0.01)))
    r_ex_top = rets[1:].copy()
    if r_ex_top.size > k_top:
        top_idx = np.argsort(r_ex_top, kind="mergesort")[-k_top:]
        r_ex_top[top_idx] = 0.0
        eq_ex_top = float(np.prod(1.0 + r_ex_top))
        ex_top1pct_cagr = float(eq_ex_top ** (N / max(n - 1, 1)) - 1.0) if eq_ex_top > 0 else -1.0
    else:
        ex_top1pct_cagr = cagr

    # Daily 95% CVaR
    q05 = np.quantile(rets[1:], 0.05)
    tail_d = rets[1:][rets[1:] <= q05]
    daily_cvar_95 = float(np.mean(tail_d)) if tail_d.size > 0 else float(q05)

    # Monthly stats (max consecutive losing months & monthly 95% CVaR)
    df_m = equity_curve[["date", "equity"]].copy()
    df_m["ym"] = df_m["date"].str[:7]
    m_end = df_m.groupby("ym", sort=True)["equity"].last()
    m_rets = m_end.pct_change().dropna().to_numpy(dtype=np.float64)
    if m_rets.size > 0:
        mq05 = np.quantile(m_rets, 0.05)
        tail_m = m_rets[m_rets <= mq05]
        monthly_cvar_95 = float(np.mean(tail_m)) if tail_m.size > 0 else float(mq05)
        cur_l = 0
        max_l = 0
        for mr in m_rets:
            if mr < 0:
                cur_l += 1
                if cur_l > max_l:
                    max_l = cur_l
            else:
                cur_l = 0
    else:
        monthly_cvar_95 = 0.0
        max_l = 0

    return {
        "total_return": total_ret,
        "cagr": cagr,
        "sharpe": sharpe,
        "mdd": mdd,
        "calmar": calmar,
        "max_underwater_days": float(max_uw),
        "worst_rolling_12m": worst_12m,
        "ex_best_242d_cum_ret": ex_best_242d,
        "ex_top1pct_days_cagr": ex_top1pct_cagr,
        "daily_cvar_95": daily_cvar_95,
        "monthly_cvar_95": monthly_cvar_95,
        "max_consec_losing_months": float(max_l),
    }


def compute_monthly_regime_score(
    strat_eq: pd.DataFrame,
    bench_eq: pd.DataFrame,
) -> Dict[str, float]:
    """Objective 3-regime monthly split anchored on pool baseline (>+2%, [-2%,+2%], <-2%)."""
    s = strat_eq[["date", "equity"]].copy()
    b = bench_eq[["date", "equity"]].copy()
    s["ym"] = s["date"].str[:7]
    b["ym"] = b["date"].str[:7]
    sm = s.groupby("ym", sort=True)["equity"].last().pct_change().dropna()
    bm = b.groupby("ym", sort=True)["equity"].last().pct_change().dropna()
    aligned = pd.DataFrame({"s": sm, "b": bm}).dropna()
    if aligned.empty:
        return {"w_up": 0.0, "w_flat": 0.0, "w_down": 0.0, "balanced_regime_win": 0.0}

    up = aligned[aligned["b"] > 0.02]
    down = aligned[aligned["b"] < -0.02]
    flat = aligned[(aligned["b"] >= -0.02) & (aligned["b"] <= 0.02)]

    w_up = float((up["s"] > up["b"]).mean()) if len(up) > 0 else 0.5
    w_flat = float((flat["s"] > flat["b"]).mean()) if len(flat) > 0 else 0.5
    w_down = float((down["s"] > down["b"]).mean()) if len(down) > 0 else 0.5
    w_bar = (w_up + w_flat + w_down) / 3.0
    balanced = 0.5 * min(w_up, w_flat, w_down) + 0.5 * w_bar
    return {
        "w_up": w_up,
        "w_flat": w_flat,
        "w_down": w_down,
        "balanced_regime_win": float(balanced),
    }


def compute_dsr(
    daily_rets: np.ndarray,
    total_trials_count: int = 10,
    profile: RuleProfile = LIVE_BASELINE_PROFILE,
) -> float:
    """Deflated Sharpe Ratio (Bailey & Lopez de Prado) probability in [0, 1]."""
    r = np.asarray(daily_rets, dtype=np.float64)
    r = r[np.isfinite(r)]
    T = r.size
    if T < 30:
        return 0.0
    rf_d = profile.risk_free_rate / profile.annual_trading_days
    ex = r - rf_d
    sd = float(np.std(ex, ddof=1))
    if sd <= 1e-12:
        return 0.0
    sr_daily = float(np.mean(ex) / sd)
    # Sample skewness & excess kurtosis
    z = (ex - np.mean(ex)) / sd
    skew = float(np.mean(z ** 3))
    kurt = float(np.mean(z ** 4))  # non-excess kurtosis

    # Expected maximum daily SR under null for K trials (Euler-Mascheroni approx)
    K = max(1, int(total_trials_count))
    if K == 1:
        sr_star = 0.0
    else:
        euler_gamma = 0.5772156649
        sr_std_trials = math.sqrt(1.0 / T)
        sr_star = sr_std_trials * (
            (1.0 - euler_gamma) * norm.ppf(1.0 - 1.0 / K)
            + euler_gamma * norm.ppf(1.0 - 1.0 / (K * math.e))
        )
    denom_sq = max(1e-9, 1.0 - skew * sr_daily + ((kurt - 1.0) / 4.0) * (sr_daily ** 2))
    z_stat = (sr_daily - sr_star) * math.sqrt(T - 1) / math.sqrt(denom_sq)
    return float(norm.cdf(z_stat))


def compute_block_bootstrap_pvalue(
    strat_rets: np.ndarray,
    bench_rets: np.ndarray,
    block_size: int = 20,
    n_resamples: int = 1000,
    seed: int = 42,
) -> float:
    """One-sided 20-day moving block bootstrap p-value for H1: mean(strat - bench) > 0."""
    diff = np.asarray(strat_rets, dtype=np.float64) - np.asarray(bench_rets, dtype=np.float64)
    diff = diff[np.isfinite(diff)]
    n = diff.size
    if n < block_size + 5:
        return 1.0
    obs_mean = float(np.mean(diff))
    centered = diff - obs_mean  # enforce H0: mean == 0
    rng = np.random.default_rng(seed)
    n_blocks = int(math.ceil(n / block_size))
    max_start = n - block_size + 1
    starts = rng.integers(0, max_start, size=(n_resamples, n_blocks))
    offsets = np.arange(block_size)
    idx = (starts[:, :, None] + offsets[None, None, :]).reshape(n_resamples, -1)[:, :n]
    boot_means = centered[idx].mean(axis=1)
    return float(np.mean(boot_means >= obs_mean))


def _safe_retention(target: float, base: float, min_base: float = 0.30) -> float:
    if not (np.isfinite(target) and np.isfinite(base)) or base <= min_base:
        return 0.0
    return float(np.clip(target / max(base, min_base), 0.0, 1.2))


def compute_hard_gates(
    main_stats: Dict[str, float],
    bench_stats: Dict[str, float],
    cagr_slip_25bps: float,
    worst_param_stability: Optional[float],
    n_tunable_params: int,
    profile: RuleProfile = LIVE_BASELINE_PROFILE,
) -> Dict[str, object]:
    """Evaluate all 5 hard elimination gates (v1.1.0)."""
    g1 = main_stats["mdd"] <= profile.max_dd_hard_gate
    g2 = (main_stats["cagr"] > profile.risk_free_rate) and (
        (main_stats["cagr"] > bench_stats["cagr"])
        or (main_stats["mdd"] <= 0.75 * bench_stats["mdd"])
    )
    g3 = cagr_slip_25bps > 0.0
    if n_tunable_params == 0:
        g4 = main_stats["sharpe"] > 0.30
    else:
        g4 = (main_stats["sharpe"] > 0.30) and (
            worst_param_stability is not None and worst_param_stability >= 0.50
        )
    g5 = main_stats["ex_best_242d_cum_ret"] > 0.0

    passed = bool(g1 and g2 and g3 and g4 and g5)
    failed_list = [k for k, v in [("Gate-1", g1), ("Gate-2", g2), ("Gate-3", g3), ("Gate-4", g4), ("Gate-5", g5)] if not v]
    return {
        "passed_all_gates": passed,
        "Gate-1_MDD_le_35pct": bool(g1),
        "Gate-2_Effective_Alpha": bool(g2),
        "Gate-3_Slip25bps_Pos": bool(g3),
        "Gate-4_Param_Plateau": bool(g4),
        "Gate-5_ExBest242d_Pos": bool(g5),
        "failed_gates": failed_list,
    }


def compute_scorecard(
    main_stats: Dict[str, float],
    bench_stats: Dict[str, float],
    is_stats: Dict[str, float],
    oos_stats: Dict[str, float],
    regime_stats: Dict[str, float],
    sharpe_slip_25bps: float,
    worst_param_stability: Optional[float],
    n_tunable_params: int,
) -> Dict[str, float]:
    """Absolute piecewise-linear 100-point scorecard (v1.1.0, zero cross-project drift)."""
    alpha = main_stats["cagr"] - bench_stats["cagr"]

    # Dim 1: Risk-Adjusted Return Quality (35 pts)
    s_calmar = _piecewise_linear(main_stats["calmar"], 0.00, 1.50, 15.0)
    s_sharpe = _piecewise_linear(main_stats["sharpe"], 0.00, 2.00, 10.0)
    s_alpha = _piecewise_linear(alpha, -0.02, 0.12, 10.0)
    dim1 = s_calmar + s_sharpe + s_alpha

    # Dim 2: Drawdown & Underwater Recovery (25 pts)
    s_mdd = _piecewise_linear(main_stats["mdd"], 0.35, 0.08, 12.0)
    s_uw = _piecewise_linear(main_stats["max_underwater_days"], 726.0, 121.0, 8.0)
    s_w12m = _piecewise_linear(main_stats["worst_rolling_12m"], -0.25, 0.00, 5.0)
    dim2 = s_mdd + s_uw + s_w12m

    # Dim 3: Cross-Cycle & OOS Robustness (25 pts)
    oos_is_ret = _safe_retention(oos_stats["sharpe"], is_stats["sharpe"])
    s_oos_sr = _piecewise_linear(oos_stats["sharpe"], 0.00, 1.80, 8.0)
    s_oos_ret = _piecewise_linear(oos_is_ret, 0.30, 1.00, 7.0)
    s_regime = _piecewise_linear(regime_stats["balanced_regime_win"], 0.35, 0.70, 10.0)
    dim3 = s_oos_sr + s_oos_ret + s_regime

    # Dim 4: Live Deployability & Friction Resilience (15 pts)
    slip_ret = _safe_retention(sharpe_slip_25bps, main_stats["sharpe"])
    s_slip = _piecewise_linear(slip_ret, 0.20, 0.90, 8.0)
    if n_tunable_params == 0:
        s_param = 5.5
    else:
        s_param = _piecewise_linear(
            worst_param_stability if worst_param_stability is not None else 0.0,
            0.50, 0.95, 7.0
        )
    dim4 = s_slip + s_param

    total = dim1 + dim2 + dim3 + dim4
    return {
        "total_score": round(total, 2),
        "dim1_return_quality_35": round(dim1, 2),
        "dim2_drawdown_recovery_25": round(dim2, 2),
        "dim3_oos_regime_25": round(dim3, 2),
        "dim4_friction_param_15": round(dim4, 2),
        "alpha_cagr": alpha,
        "oos_is_retention": oos_is_ret,
        "slippage_retention": slip_ret,
    }


def evaluate_strategy(
    main_eq: pd.DataFrame,
    bench_eq: pd.DataFrame,
    is_eq: pd.DataFrame,
    oos_eq: pd.DataFrame,
    slip_25bps_eq: pd.DataFrame,
    worst_param_stability: Optional[float] = None,
    n_tunable_params: int = 0,
    total_trials_count: int = 10,
    profile: RuleProfile = LIVE_BASELINE_PROFILE,
) -> Dict[str, object]:
    """Run full v1.1.0 evaluation pipeline for a single strategy."""
    main_s = compute_basic_stats(main_eq, profile)
    bench_s = compute_basic_stats(bench_eq, profile)
    is_s = compute_basic_stats(is_eq, profile)
    oos_s = compute_basic_stats(oos_eq, profile)
    slip25_s = compute_basic_stats(slip_25bps_eq, profile)
    reg_s = compute_monthly_regime_score(main_eq, bench_eq)

    gates = compute_hard_gates(
        main_stats=main_s,
        bench_stats=bench_s,
        cagr_slip_25bps=slip25_s["cagr"],
        worst_param_stability=worst_param_stability,
        n_tunable_params=n_tunable_params,
        profile=profile,
    )
    score = compute_scorecard(
        main_stats=main_s,
        bench_stats=bench_s,
        is_stats=is_s,
        oos_stats=oos_s,
        regime_stats=reg_s,
        sharpe_slip_25bps=slip25_s["sharpe"],
        worst_param_stability=worst_param_stability,
        n_tunable_params=n_tunable_params,
    )

    # Align daily returns for DSR & Bootstrap
    aligned = pd.merge(
        main_eq[["date", "daily_ret"]],
        bench_eq[["date", "daily_ret"]],
        on="date", suffixes=("_s", "_b")
    )
    dsr = compute_dsr(aligned["daily_ret_s"].to_numpy()[1:], total_trials_count, profile)
    boot_p = compute_block_bootstrap_pvalue(
        aligned["daily_ret_s"].to_numpy()[1:],
        aligned["daily_ret_b"].to_numpy()[1:],
    )

    # Monetary-enhanced 1.5% idle-cash comparison
    idle_rate_d = 0.015 / profile.annual_trading_days
    enhanced_rets = main_eq["daily_ret"].to_numpy() + main_eq["idle_cash_ratio"].to_numpy() * idle_rate_d
    enh_eq = float(np.prod(1.0 + enhanced_rets[1:]))
    enh_cagr = float(enh_eq ** (profile.annual_trading_days / max(len(enhanced_rets) - 1, 1)) - 1.0)

    return {
        "main_stats": main_s,
        "bench_stats": bench_s,
        "is_stats": is_s,
        "oos_stats": oos_s,
        "regime_stats": reg_s,
        "gates": gates,
        "scorecard": score,
        "dsr_prob": dsr,
        "bootstrap_p_value": boot_p,
        "monetary_enhanced_cagr": enh_cagr,
    }


def compute_correlation_matrices(
    strategy_curves: Dict[str, pd.DataFrame],
    bench_eq: pd.DataFrame,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Return (full_period_corr, downside_tail_10pct_corr) across strategies."""
    series = {}
    for name in sorted(strategy_curves.keys()):
        df = strategy_curves[name]
        series[name] = df.set_index("date")["daily_ret"]
    ret_df = pd.DataFrame(series).dropna()
    full_corr = ret_df.corr()

    b_ret = bench_eq.set_index("date")["daily_ret"].reindex(ret_df.index)
    cutoff = float(np.nanquantile(b_ret.to_numpy(), 0.10))
    tail_df = ret_df[b_ret <= cutoff]
    tail_corr = tail_df.corr() if len(tail_df) >= 5 else full_corr.copy()
    return full_corr, tail_corr
