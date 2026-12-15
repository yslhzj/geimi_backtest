"""Six-dimensional tamper-evident run_manifest.json generator & comparability guard."""
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import hashlib
import json
import subprocess
import sys

import numpy as np
import pandas as pd
import pyarrow as pa
import scipy

from . import __version__
from .config import RuleProfile
from .data_loader import DataBundle


CORE_ENGINE_FILES = (
    "VERSION",
    "config.py",
    "data_loader.py",
    "strategy_api.py",
    "engine.py",
    "metrics.py",
    "manifest.py",
)


def compute_engine_core_sha256() -> str:
    """Deterministic SHA-256 across all frozen core engine source files."""
    pkg_dir = Path(__file__).parent
    h = hashlib.sha256()
    for fn in CORE_ENGINE_FILES:
        p = pkg_dir / fn
        h.update(fn.encode("utf-8"))
        h.update(b"\0")
        h.update(p.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def hash_dict(obj: Dict) -> str:
    payload = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def get_git_state(repo_dir: Path) -> Tuple[str, bool]:
    try:
        sha = subprocess.check_output(
            ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
            text=True, stderr=subprocess.DEVNULL
        ).strip()
        status = subprocess.check_output(
            ["git", "-C", str(repo_dir), "status", "--porcelain"],
            text=True, stderr=subprocess.DEVNULL
        ).strip()
        return sha, bool(status)
    except Exception:
        return "unknown", True


def build_run_manifest(
    project_id: str,
    bundle: DataBundle,
    profile: RuleProfile,
    strategies_meta: List[Dict],
    repo_dir: Optional[Path] = None,
    enforce_clean_git: bool = False,
) -> Dict:
    """Build 6-dimensional tamper-evident run_manifest.json dict."""
    git_sha, git_dirty = get_git_state(repo_dir) if repo_dir else ("unknown", True)
    if enforce_clean_git and git_dirty:
        raise RuntimeError(
            "Formal archive blocked: git working tree is dirty. Commit changes before formal benchmark run."
        )

    return {
        "schema_version": "1.0.0",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "project_id": project_id,
        "engine": {
            "version": __version__,
            "core_sha256": compute_engine_core_sha256(),
        },
        "data": {
            "common_end_date": bundle.common_end_date,
            "data_manifest_sha256": bundle.data_manifest_sha256,
            "data_files_sha256": dict(sorted(bundle.data_files_sha256.items())),
        },
        "rule_profile": {
            "profile_id": profile.profile_id,
            "params_sha256": hash_dict(profile.to_dict()),
            "details": profile.to_dict(),
        },
        "strategies": strategies_meta,
        "git": {
            "commit_sha": git_sha,
            "is_dirty": git_dirty,
        },
        "runtime_env": {
            "python": sys.version.split()[0],
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "pyarrow": pa.__version__,
            "scipy": scipy.__version__,
        },
    }


def verify_manifest_comparability(manifest_a: Dict, manifest_b: Dict) -> Tuple[bool, List[str]]:
    """Verify two projects are strictly comparable for cross-project leaderboard ranking."""
    diffs = []
    if manifest_a["engine"]["version"] != manifest_b["engine"]["version"]:
        diffs.append(f"engine.version mismatch: {manifest_a['engine']['version']} vs {manifest_b['engine']['version']}")
    if manifest_a["engine"]["core_sha256"] != manifest_b["engine"]["core_sha256"]:
        diffs.append("engine.core_sha256 mismatch (engine code changed)")
    if manifest_a["data"]["common_end_date"] != manifest_b["data"]["common_end_date"]:
        diffs.append(f"data.common_end_date mismatch: {manifest_a['data']['common_end_date']} vs {manifest_b['data']['common_end_date']}")
    if manifest_a["data"]["data_files_sha256"] != manifest_b["data"]["data_files_sha256"]:
        diffs.append("data.data_files_sha256 mismatch (underlying data files differ)")
    if manifest_a["rule_profile"]["params_sha256"] != manifest_b["rule_profile"]["params_sha256"]:
        diffs.append("rule_profile.params_sha256 mismatch")
    return (len(diffs) == 0), diffs
