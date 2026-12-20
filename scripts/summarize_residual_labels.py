"""Count only human-entered labels; never infer a missing code."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ovb.analysis.residual import read_labels, SIZE

if __name__ == "__main__":
    counts = read_labels(Path(__file__).resolve().parents[1] / "paper_artifacts")
    if not counts:
        print("no labels yet")
    else:
        print(f"Coded: {counts.total()}/{SIZE}")
        for label, n in sorted(counts.items()):
            print(f"{label}: {n}")
