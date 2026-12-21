"""Offline replay, span-level T2 partition, specialist joins and shared-draw ROC/Brier audit."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ovb.analysis.diagnostics import main

if __name__ == "__main__":
    main()
