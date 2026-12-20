"""Replay retrieval, audit every span and estimate link recall and paired ROC intervals offline."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ovb.analysis.diagnostics import main

if __name__ == "__main__":
    main()
