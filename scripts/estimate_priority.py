"""Planning sensitivity only. No requests, model outputs or text exports."""

import argparse
import heapq
import json
import random
from collections import defaultdict
from pathlib import Path
from statistics import mean


def micro_projection(rows, concurrency, pilot):
    """Simulate the priority queue, including warm reads, specialist dependencies and rate limits."""
    roles = ("metrics", "protocol", "consistency")
    samples = defaultdict(list)
    fallback = defaultdict(list)
    for data, dest in ((rows, samples), (pilot, fallback)):
        for r in data:
            if r.get("model") == "subq-savant-1.4" and r["status"] in ("ok", "incomplete", "cancelled"):
                dest[r["scale"], r["role"]].append(
                    (r["provider"]["elapsed_s"], r["status"] == "cancelled")
                )
    if not samples:
        raise ValueError("No live micro review timing available")
    durations = {}
    measured = {}
    for scale in (128000, 512000):
        measured[scale] = {}
        for role in ("single", "retrieval", *roles, "consensus"):
            key = scale, role
            observed = samples[key]
            durations[key] = observed or fallback[key]
            measured[scale][role] = dict(
                n=len(observed),
                cancelled=sum(c for _, c in observed),
                fallback=not observed,
                mean_elapsed_s=mean(x for x, _ in durations[key]),
            )

    def simulate(s, high, rng):
        t = 0
        running = []
        window = []
        pending = []
        left = defaultdict(lambda: 18)
        reviewers = defaultdict(int)
        next_id = 0

        def warm():
            nonlocal next_id
            if next_id < 8:
                pending.append((next_id, 1, "single"))
                next_id += 1

        warm()
        warm()
        while running or pending:
            while running and running[0][0] <= t:
                _, bid, k, role, _ = heapq.heappop(running)
                left[bid] -= 1
                if role == "single" and k == 1:
                    for rep in (1, 2, 3):
                        if rep > 1:
                            pending.append((bid, rep, "single"))
                        pending.append((bid, rep, "retrieval"))
                    pending.extend((bid, rep, r) for rep in (1, 2, 3) for r in roles)
                elif role in roles:
                    reviewers[bid, k] += 1
                    if reviewers[bid, k] == 3:
                        pending.append((bid, k, "consensus"))
                if not left[bid]:
                    warm()
            window = [e for e in window if e[0] > t]
            while pending and len(running) < concurrency:
                bid, k, role = pending[0]
                n = (24000 if role == "retrieval" else s) + 4096 + (6000 if role == "consensus" else 0)
                cap = 81920 if role == "consensus" else 65536
                if (
                    sum(e[-1] for e in running) + n > 4500000
                    or sum(e[1] for e in window) + n > 5000000
                    or sum(e[2] for e in window) + cap > 500000
                ):
                    break
                pending.pop(0)
                seconds, censored = rng.choice(durations[min(s, 512000), role])
                if high and censored:
                    seconds = max(2 * seconds, mean(v for v, _ in fallback[min(s, 512000), role]))
                if high and s > 512000 and role != "retrieval":
                    seconds *= 2
                window.append((t + 60, n, cap))
                heapq.heappush(running, (t + seconds, bid, k, role, n))
            if running or pending:
                t = min([e[0] for e in running + window])
        return t / 3600

    scenarios = {}
    for name, high in (("flat", False), ("long_reads_2x", True)):
        rng = random.Random(213)
        hours = {
            s: mean(simulate(s, high, rng) for _ in range(200))
            for s in (128000, 2000000, 512000, 1000000)
        }
        scenarios[name] = dict(
            hours_by_scale=hours,
            headline_hours=hours[128000] + hours[2000000],
            total_hours=sum(hours.values()),
        )
    return dict(
        concurrency=concurrency,
        measured_seconds=measured,
        scenarios=scenarios,
        assumptions="200 queue simulations per scale; use historical pilot times only for absent roles or as a floor for doubled censored calls in the slow scenario. Flat uses time to cancellation. Slow also doubles full reads above 512K. Excludes retries, Snap, corpus preparation and outages.",
    )


def estimate(path, concurrency):
    with path.open(encoding="utf8") as f:
        head = json.loads(next(f))
        if head.get("mode") == "live" and head.get("design") == "micro_validate":
            with Path("results/raw_runs.jsonl").open(encoding="utf8") as p:
                return micro_projection(list(map(json.loads, f)), concurrency, map(json.loads, p))
        if head.get("mode") != "live" or head.get("design") != "pilot":
            raise ValueError("Expected the live pilot ledger")
        calls = [
            r for r in map(json.loads, f) if "provider" in r and r["status"] in ("ok", "incomplete")
        ]
    measured = {}
    for s in (128000, 512000):
        group = [r for r in calls if r["scale"] == s]
        reviews = [r for r in group if r["model"] == "subq-savant-1.4"]
        required = {(r["bundle"], r["repeat"]) for r in reviews if r["role"] == "single"}
        if len(required) != 8 or any(
            sum(r["role"] == role for r in reviews) != 8
            for role in ("retrieval", "single", "metrics", "protocol", "consistency")
        ):
            raise ValueError("Requires all non-judge pilot attempts, including cap hits")
        full = [r for r in reviews if r["role"] != "retrieval"]
        retrieval = [r for r in reviews if r["role"] == "retrieval"]
        wall = max(r["time"] + r["provider"]["elapsed_s"] for r in group) - min(r["time"] for r in group)
        measured[s] = dict(
            full=mean(r["provider"]["elapsed_s"] for r in full),
            retrieval=mean(r["provider"]["elapsed_s"] for r in retrieval),
            wall=wall,
            attempted_reviews=len(reviews),
            capped=sum(r["status"] == "incomplete" for r in reviews),
            efficiency=sum(r["provider"]["elapsed_s"] for r in reviews) / (wall * concurrency),
        )

    # Apply the measured utilization (including dependencies and queueing) to
    # the new token-limited slot count. No assumptions about higher cache rates.
    def stage(s, multiplier):
        anchor = measured[min(s, 512000)]
        slots = min(concurrency, 4500000 // (s + 4096))
        full = 120 * anchor["full"] * multiplier
        rag = 24 * anchor["retrieval"]
        service = max(full / slots, (full + rag) / concurrency) / anchor["efficiency"]
        minute_capacity = max(1, 5000000 // (s + 4096))
        return max(service, 60 * (120 / minute_capacity - 1)) / 3600

    projections = {}
    for name, factor in (("flat", 1), ("long_reads_2x", 2)):
        hours = {s: stage(s, 1 if s <= 512000 else factor) for s in (128000, 2000000, 512000, 1000000)}
        projections[name] = dict(
            hours_by_scale=hours,
            headline_hours=hours[128000] + hours[2000000],
            total_hours=sum(hours.values()),
        )
    return dict(measured_seconds=measured, scenarios=projections)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ledger", type=Path, default=Path("results/raw_runs.jsonl"))
    parser.add_argument("--concurrency", choices=range(1, 9), type=int, default=5)
    args = parser.parse_args()
    print(json.dumps(estimate(args.ledger, args.concurrency), indent=2))
