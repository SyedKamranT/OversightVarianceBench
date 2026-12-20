"""Replay rolling limits from recorded live reservations, independent of admission."""

from collections import defaultdict

from ..prompts import SAVANT, SNAP


def rate_violations(rows):
    limits = {SAVANT: (250, 5000000, 500000), SNAP: (1200, 6000000, 6000000)}
    windows = defaultdict(list)
    violations = []
    for row in rows:
        if row["status"] != "attempt" or row["mode"] != "live":
            continue
        model = row["model"]
        window = [r for r in windows[model] if row["time"] - r["time"] < 60]
        window.append(row)
        windows[model] = window
        values = len(window), sum(r["estimated"] for r in window), sum(r["cap"] for r in window)
        for metric, value, limit in zip(("requests", "inputs", "outputs"), values, limits[model]):
            if value > limit:
                violations.append(
                    dict(
                        model=model,
                        scale=row["scale"],
                        metric=metric,
                        value=value,
                        limit=limit,
                        attempts=len(window),
                        span_s=row["time"] - window[0]["time"],
                        last_key=row["key"],
                    )
                )
    return violations
