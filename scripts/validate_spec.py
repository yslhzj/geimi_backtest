#!/usr/bin/env python3
"""Code-First deterministic validator for TEST_AND_EVALUATION_PLAN (v1.1.0+)."""
import json
import re
import sys
from pathlib import Path

REPO = Path("/working_dir/c_0f6b139cc3f1b6e2/geimi_backtest")
MANIFEST = Path("/working_dir/c_0f6b139cc3f1b6e2/etf_workspace/DATA_MANIFEST.json")

def validate(doc_path: Path) -> int:
    text = doc_path.read_text(encoding="utf-8")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    errors = []

    # 1. Secret check
    for pat in ["github" + "_pat_", "ghp" + "_"]:
        if pat in text:
            errors.append(f"L1_SECRET: found forbidden token prefix {pat}")

    # 2. Ground-truth & P0 invariant checks
    must_contain = [
        ("355", "A-share T+1 unique-index pool count"),
        ("129", "T+0 unique-index pool count"),
        ("484", "All-asset unique-index pool count"),
        (manifest["date_range"]["recommended_common_end_date"], "common end date"),
        ("512970", "lagging ETF 512970 explicit handling"),
        ("100,000", "initial capital 100,000 RMB"),
        ("33,333", "Top-3 split capital 33,333 RMB stress test"),
        ("0.005%", "commission 0.005%"),
        ("0.05%", "primary slippage 0.05%"),
        ("0.15%", "conservative slippage 0.15%"),
        ("0.25%", "stress slippage 0.25%"),
        ("35.0%", "MaxDD hard gate 35.0%"),
        ("Top 3", "Top 3 selection goal"),
        ("cum_f", "rolling QFQ cum_f"),
        ("split_k", "unadjusted split_k"),
        ("div_d", "unadjusted div_d"),
        ("div_pay_lag_days = 4", "dividend settlement lag"),
        ("242", "A-share annual trading days 242"),
        ("2.0%", "risk-free rate 2.0%"),
        ("绝对分段线性映射", "absolute piecewise-linear scorecard anchoring"),
        ("DSR", "Deflated Sharpe Ratio multiple-testing correction"),
        ("mergesort", "deterministic tie-breaking sort"),
        ("data_files_sha256", "underlying data files SHA-256"),
        ("Kill Switch", "live trading kill switch"),
        ("run_manifest.json", "tamper-evident run manifest"),
    ]
    for token, desc in must_contain:
        if token not in text and token.replace("_", "\\_") not in text:
            errors.append(f"L1_FACT_MISSING: missing '{token}' ({desc})")

    # 3. Forbidden look-ahead or deprecated phrasing
    forbidden = [
        ("允许按当日收盘价离场", "L1_LOOKAHEAD: T+0 same-day close look-ahead still present"),
        ("在参评池内做归一化线性映射", "L2_DRIFT: relative in-pool normalization still present"),
    ]
    for bad, msg in forbidden:
        if bad in text:
            errors.append(msg)

    # 4. Verify scorecard weights sum to 100
    weight_matches = re.findall(r"\|\s*\*\*\d+\.\s*[^|]+\*\*\s*\|\s*\*\*(\d+)\s*分\*\*", text)
    if not weight_matches:
        errors.append("L2_SCORECARD: could not parse top-level scorecard dimension weights")
    else:
        total_w = sum(int(x) for x in weight_matches)
        if total_w != 100:
            errors.append(f"L2_SCORECARD_SUM: top-level weights sum to {total_w}, expected 100")

    # 5. Anti-patch check
    for bad_h in ["## 补丁", "## 补充修正", "## 修订补丁", "### 补丁"]:
        if bad_h in text:
            errors.append(f"L3_PATCH_STYLE: found patch-style heading '{bad_h}'")

    # 6. Required 4 major sections
    for sec in ["一、", "二、", "三、", "四、"]:
        if sec not in text:
            errors.append(f"L2_STRUCTURE: missing major section '{sec}'")

    if errors:
        print(f"VALIDATION FAILED ({len(errors)} errors) on {doc_path.name}:")
        for e in errors:
            print("  -", e)
        return 1
    print(f"VALIDATION PASSED (0 errors, P0=0, weights={weight_matches}, sum=100) on {doc_path.name}")
    return 0

if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "docs/TEST_AND_EVALUATION_PLAN_v1.0.0.md"
    sys.exit(validate(target))
