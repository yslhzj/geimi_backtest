"""Deterministic data loader: separates trading vs valuation panels & computes rolling QFQ."""
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
import hashlib
import numpy as np
import pandas as pd

from .config import CHINEXT_20PCT_EFFECTIVE_DATE, RuleProfile, LIVE_BASELINE_PROFILE


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_20pct_board_etf(code: str, name: str, index_name: str) -> bool:
    """Identify STAR Market (科创板 588*) and ChiNext (创业板) ETFs subject to 20% limit."""
    if code.startswith("588"):
        return True
    combined = f"{name or ''} {index_name or ''}"
    return ("科创" in combined) or ("创业板" in combined)


@dataclass
class DataBundle:
    """Pre-aligned NumPy panel store with strict trading vs valuation separation."""
    dates: np.ndarray                     # shape (T,), str YYYY-MM-DD
    date_to_idx: Dict[str, int]
    codes: Tuple[str, ...]                # sorted canonical codes, shape (N,)
    code_to_idx: Dict[str, int]
    is_a_t1: np.ndarray                   # shape (N,), bool
    is_unique_all: np.ndarray             # shape (N,), bool
    is_unique_a_t1: np.ndarray            # shape (N,), bool
    is_20pct_board: np.ndarray            # shape (N,), bool
    asset_types: Dict[str, str]
    names: Dict[str, str]

    # Trading panels (T, N): NaN on non-trading / suspended days (NEVER ffilled)
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    v: np.ndarray
    amt_est: np.ndarray
    is_tradable: np.ndarray               # bool (T, N): has valid bar & v > 0

    # Valuation & corporate-action panels (T, N)
    val_close: np.ndarray                 # LOCF close for MTM valuation & ref_pre_close
    val_cum_f: np.ndarray                 # LOCF cum_f for rolling QFQ denominator
    split_k: np.ndarray                   # default 1.0
    div_d: np.ndarray                     # default 0.0
    adv5: np.ndarray                      # trailing 5-valid-bar mean of amt_est up to T
    adv20: np.ndarray                     # trailing 20-valid-bar mean of amt_est up to T
    listed_days: np.ndarray               # cumulative valid trading bars up to T

    # Benchmark CSI 300 aligned to dates (T,)
    csi300_c: np.ndarray

    # Provenance hashes
    data_files_sha256: Dict[str, str]
    data_manifest_sha256: str
    common_end_date: str

    def get_pool_codes(self, pool_id: str) -> Tuple[str, ...]:
        if pool_id == "Pool-A":
            return tuple(c for i, c in enumerate(self.codes) if self.is_unique_a_t1[i])
        if pool_id == "Pool-B":
            return tuple(
                c for i, c in enumerate(self.codes)
                if self.is_unique_all[i] and (not self.is_a_t1[i])
            )
        if pool_id == "Pool-C":
            return tuple(c for i, c in enumerate(self.codes) if self.is_unique_all[i])
        raise ValueError(f"Unknown pool_id: {pool_id}. Expected Pool-A, Pool-B, or Pool-C.")

    def get_limit_pct(self, code_idx: int, date_str: str) -> float:
        if not self.is_20pct_board[code_idx]:
            return 0.10
        code = self.codes[code_idx]
        if code.startswith("588"):
            return 0.20
        return 0.20 if date_str >= CHINEXT_20PCT_EFFECTIVE_DATE else 0.10

    def get_rolling_qfq_series(self, code: str, field: str, date_idx: int, lookback: int) -> np.ndarray:
        """Strictly zero-lookahead rolling QFQ prices on [date_idx - lookback + 1 .. date_idx]."""
        ci = self.code_to_idx[code]
        start = max(0, date_idx - lookback + 1)
        end = date_idx + 1
        raw_panel = {"o": self.o, "h": self.h, "l": self.l, "c": self.c}[field]
        raw = raw_panel[start:end, ci]
        cf_slice = self.val_cum_f[start:end, ci]
        cf_T = self.val_cum_f[date_idx, ci]
        if not np.isfinite(cf_T) or cf_T <= 0:
            return np.full_like(raw, np.nan, dtype=np.float64)
        return raw * (cf_slice / cf_T)

    def get_csi300_series(self, field: str, date_idx: int, lookback: int) -> np.ndarray:
        start = max(0, date_idx - lookback + 1)
        return self.csi300_c[start:date_idx + 1].copy()

    def get_eligible_new_codes(
        self, date_idx: int, pool_indices: np.ndarray, profile: RuleProfile
    ) -> frozenset:
        """Codes passing ADV5 >= min_adv5_amt & listed_days >= min_listed_days at date T."""
        adv_ok = self.adv5[date_idx, pool_indices] >= profile.min_adv5_amt
        list_ok = self.listed_days[date_idx, pool_indices] >= profile.min_listed_days
        trad_ok = self.is_tradable[date_idx, pool_indices]
        mask = adv_ok & list_ok & trad_ok
        return frozenset(self.codes[int(idx)] for idx in pool_indices[mask])


def build_data_bundle_from_frames(
    daily: pd.DataFrame,
    meta: pd.DataFrame,
    csi300: pd.DataFrame,
    common_end_date: str = "2026-12-11",
    data_files_sha256: Optional[Dict[str, str]] = None,
    data_manifest_sha256: str = "synthetic",
) -> DataBundle:
    """Build deterministic DataBundle from DataFrames (shared by real & synthetic tests)."""
    daily = daily[daily["date"] <= common_end_date].copy()
    csi300 = csi300[csi300["date"] <= common_end_date].copy()

    # Global unconditional OHLC rounding fix (ISS-009 / AM-05)
    if "is_ohlc_rounding_glitch" in daily.columns:
        gmask = daily["is_ohlc_rounding_glitch"].astype(bool)
        if gmask.any():
            daily.loc[gmask, "h"] = np.maximum.reduce([
                daily.loc[gmask, "h"].to_numpy(),
                daily.loc[gmask, "o"].to_numpy(),
                daily.loc[gmask, "c"].to_numpy(),
            ])
            daily.loc[gmask, "l"] = np.minimum.reduce([
                daily.loc[gmask, "l"].to_numpy(),
                daily.loc[gmask, "o"].to_numpy(),
                daily.loc[gmask, "c"].to_numpy(),
            ])

    # Master trading calendar from union of CSI 300 and daily dates
    all_dates = sorted(set(daily["date"].unique()).union(set(csi300["date"].unique())))
    dates = np.array(all_dates, dtype=object)
    date_to_idx = {d: i for i, d in enumerate(all_dates)}
    T = len(all_dates)

    meta = meta.copy()
    meta["code"] = meta["code"].astype(str)
    meta = meta.sort_values("code", kind="mergesort").reset_index(drop=True)
    codes = tuple(meta["code"].tolist())
    code_to_idx = {c: i for i, c in enumerate(codes)}
    N = len(codes)

    is_a_t1 = meta["is_a_t1_stock"].astype(bool).to_numpy()
    is_unique_all = meta["is_unique_index_rep_all"].astype(bool).to_numpy()
    is_unique_a_t1 = meta["is_unique_index_rep_a_t1"].astype(bool).to_numpy()
    is_20pct_board = np.array([
        _is_20pct_board_etf(
            row["code"],
            row.get("name", ""),
            row.get("index_name", ""),
        )
        for _, row in meta.iterrows()
    ], dtype=bool)
    asset_types = dict(zip(meta["code"], meta.get("asset_type", pd.Series([""] * N))))
    names = dict(zip(meta["code"], meta.get("name", pd.Series([""] * N))))

    # Initialize separated panels
    o = np.full((T, N), np.nan, dtype=np.float64)
    h = np.full((T, N), np.nan, dtype=np.float64)
    l = np.full((T, N), np.nan, dtype=np.float64)
    c = np.full((T, N), np.nan, dtype=np.float64)
    v = np.zeros((T, N), dtype=np.float64)
    amt_est = np.zeros((T, N), dtype=np.float64)
    split_k = np.ones((T, N), dtype=np.float64)
    div_d = np.zeros((T, N), dtype=np.float64)
    cum_f_raw = np.full((T, N), np.nan, dtype=np.float64)

    # Filter daily to codes in meta
    daily = daily[daily["code"].isin(code_to_idx)].copy()
    d_idx = daily["date"].map(date_to_idx).to_numpy()
    c_idx = daily["code"].map(code_to_idx).to_numpy()

    o[d_idx, c_idx] = daily["o"].to_numpy(dtype=np.float64)
    h[d_idx, c_idx] = daily["h"].to_numpy(dtype=np.float64)
    l[d_idx, c_idx] = daily["l"].to_numpy(dtype=np.float64)
    c[d_idx, c_idx] = daily["c"].to_numpy(dtype=np.float64)
    v[d_idx, c_idx] = daily["v"].to_numpy(dtype=np.float64)
    amt_est[d_idx, c_idx] = daily["amt_est"].to_numpy(dtype=np.float64)
    split_k[d_idx, c_idx] = daily["split_k"].to_numpy(dtype=np.float64)
    div_d[d_idx, c_idx] = daily["div_d"].to_numpy(dtype=np.float64)
    cum_f_raw[d_idx, c_idx] = daily["cum_f"].to_numpy(dtype=np.float64)

    is_tradable = np.isfinite(o) & np.isfinite(c) & (v > 0)

    # Valuation panels (LOCF strictly forward in time, zero look-ahead)
    val_close = pd.DataFrame(c).ffill().to_numpy(dtype=np.float64)
    val_cum_f = pd.DataFrame(cum_f_raw).ffill().to_numpy(dtype=np.float64)

    # Listed valid bars count & trailing valid-bar ADV5 / ADV20 strictly up to T
    listed_days = np.cumsum(is_tradable.astype(np.int32), axis=0)
    adv5 = np.zeros((T, N), dtype=np.float64)
    adv20 = np.zeros((T, N), dtype=np.float64)
    for j in range(N):
        valid_pos = np.flatnonzero(is_tradable[:, j])
        if valid_pos.size == 0:
            continue
        vals = amt_est[valid_pos, j]
        cs = np.concatenate(([0.0], np.cumsum(vals)))
        # Trailing 5 valid bars
        idx5 = np.arange(vals.size)
        lo5 = np.maximum(0, idx5 - 4)
        m5 = (cs[idx5 + 1] - cs[lo5]) / (idx5 - lo5 + 1)
        # Trailing 20 valid bars
        lo20 = np.maximum(0, idx5 - 19)
        m20 = (cs[idx5 + 1] - cs[lo20]) / (idx5 - lo20 + 1)
        # Place on valid days then forward-fill for suspended days (strictly <= T)
        col5 = np.full(T, np.nan, dtype=np.float64)
        col20 = np.full(T, np.nan, dtype=np.float64)
        col5[valid_pos] = m5
        col20[valid_pos] = m20
        adv5[:, j] = pd.Series(col5).ffill().fillna(0.0).to_numpy()
        adv20[:, j] = pd.Series(col20).ffill().fillna(0.0).to_numpy()

    # Align CSI 300 close
    csi_s = pd.Series(csi300["c"].to_numpy(dtype=np.float64), index=csi300["date"].to_numpy())
    csi300_c = csi_s.reindex(all_dates).ffill().to_numpy(dtype=np.float64)

    return DataBundle(
        dates=dates,
        date_to_idx=date_to_idx,
        codes=codes,
        code_to_idx=code_to_idx,
        is_a_t1=is_a_t1,
        is_unique_all=is_unique_all,
        is_unique_a_t1=is_unique_a_t1,
        is_20pct_board=is_20pct_board,
        asset_types=asset_types,
        names=names,
        o=o, h=h, l=l, c=c, v=v, amt_est=amt_est,
        is_tradable=is_tradable,
        val_close=val_close,
        val_cum_f=val_cum_f,
        split_k=split_k,
        div_d=div_d,
        adv5=adv5,
        adv20=adv20,
        listed_days=listed_days,
        csi300_c=csi300_c,
        data_files_sha256=dict(data_files_sha256 or {}),
        data_manifest_sha256=data_manifest_sha256,
        common_end_date=common_end_date,
    )


def load_data_bundle(
    data_dir: Path,
    profile: RuleProfile = LIVE_BASELINE_PROFILE,
) -> DataBundle:
    """Load real cleaned ETF dataset and compute SHA-256 of underlying files."""
    data_dir = Path(data_dir)
    p_daily = data_dir / "etf_daily_565_clean.parquet"
    p_meta = data_dir / "etf_meta_565.csv"
    p_csi = data_dir / "csi300_daily.parquet"
    p_manifest = data_dir / "DATA_MANIFEST.json"

    files_sha = {
        p_daily.name: sha256_file(p_daily),
        p_meta.name: sha256_file(p_meta),
        p_csi.name: sha256_file(p_csi),
    }
    manifest_sha = sha256_file(p_manifest) if p_manifest.exists() else "missing"

    daily = pd.read_parquet(p_daily)
    meta = pd.read_csv(p_meta, dtype={"code": str})
    csi300 = pd.read_parquet(p_csi)

    return build_data_bundle_from_frames(
        daily=daily,
        meta=meta,
        csi300=csi300,
        common_end_date=profile.common_end_date,
        data_files_sha256=files_sha,
        data_manifest_sha256=manifest_sha,
    )
