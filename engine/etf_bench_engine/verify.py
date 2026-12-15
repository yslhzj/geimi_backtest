"""3-second self-verification entrypoint: `python -m etf_bench_engine.verify`."""
from pathlib import Path
import sys
import unittest

from . import __version__
from .manifest import compute_engine_core_sha256


def main() -> int:
    core_sha = compute_engine_core_sha256()
    print(f"[etf_bench_engine v{__version__}] core_sha256 = {core_sha}")
    tests_dir = Path(__file__).resolve().parent.parent / "tests"
    loader = unittest.TestLoader()
    suite = loader.discover(start_dir=str(tests_dir), pattern="test_*.py")
    runner = unittest.TextTestRunner(verbosity=2)
    res = runner.run(suite)
    if res.wasSuccessful():
        print(f"[VERIFY PASSED] etf_bench_engine v{__version__} ({res.testsRun} golden tests green)")
        return 0
    print("[VERIFY FAILED] Golden regression suite failed.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
