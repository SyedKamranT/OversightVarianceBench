"""Offline verification against saved synthetic records; never sends requests."""

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from filelock import FileLock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ovb.corpus import VERSION
from ovb.analysis.records import load_bundle, publication_bundle
from ovb.evidence import Audit, grade
from ovb.analysis.rate_audit import rate_violations
from ovb.prompts import ROLES, SAVANT, SNAP, retrieve, REVIEW_CAP, JUDGE_CAP
from ovb.subq_client import price
from ovb.strategies.snap_gate import parse_answers, REAL


def require(condition, message):
    if not condition:
        raise ValueError(message)


def audit(path, root):
    if not path.is_file():
        raise ValueError("Ledger missing")
    # Verification must never repair or truncate the ledger under examination.
    with FileLock(str(path) + ".lock", timeout=0):
        raw = path.read_bytes()
    require(raw.endswith(b"\n"), "Unflushed ledger tail")
    rows = [json.loads(line) for line in raw.splitlines()]
    head = rows[0]
    if (root / head["version"]).is_dir():
        root = root / head["version"]
    require(head["status"] == "plan", "Missing design header")
    pending = {}
    busy = Counter()
    peak = Counter()
    done = {}
    results = defaultdict(list)
    calls = Counter()
    failed = {}
    missing = set()
    skipped = set()
    totals = Counter()
    for row in rows[1:]:
        key = row["key"]
        model = row.get("model")
        require(row["mode"] == head["mode"] and row["prompt"] == head["prompt"], "Mixed runs")
        require(key not in done, "Duplicate successful completion")
        bid = row["bundle"]
        if row["status"] == "attempt":
            require(key not in pending, "Concurrent duplicate attempt")
            require(
                row["reserved"] == price(model, row["estimated"], row["cap"]), "Reservation mismatch"
            )
            totals.update(requests=1, inputs=row["estimated"], outputs=row["cap"], usd=row["reserved"])
            for name, limit in head.get("limits", {}).items():
                require(totals[name] <= limit, f"Run exceeds reserved {name} budget")
            pending[key] = row
            busy[model] += 1
            busy[model + "_input"] += row["estimated"]
            peak |= busy
            require(
                busy[model] <= (min(8, head.get("concurrency", 8)) if model == SAVANT else 16),
                "Concurrency ceiling exceeded",
            )
            if model == SAVANT:
                require(row["estimated"] + row["cap"] <= 3950000, "Context limit exceeded")
                if head["version"] == VERSION:
                    expected = JUDGE_CAP if row["role"] == "consensus" else REVIEW_CAP
                    require(row["cap"] == expected, "Incorrect role output cap")
            require(busy[model + "_input"] <= 4500000, "In-flight ceiling exceeded")
            require(model != SNAP or row["estimated"] < 100000, "Snap ceiling exceeded")
            if not row["warmup"]:
                require((bid, "single", 1) in calls, "Dependent request before successful warmup")
            if row["role"] == "consensus":
                require(
                    all((bid, role, row["repeat"]) in calls for role in ROLES), "Judge ran too early"
                )
            continue
        if model:
            reservation = pending.pop(key)
            require(row["attempt"] == reservation["attempt"], "Mismatched attempt")
            busy[model] -= 1
            busy[model + "_input"] -= row["estimated"]
            if row["status"] != "ok":
                require(row["status"] in ("error", "incomplete", "cancelled"), "Unknown status")
                failed[key] = row
                continue
            failed.pop(key, None)
            calls[bid, row["role"], row["repeat"]] += 1
            meta = row["provider"]
            require(
                set(
                    (
                        "input_tokens",
                        "cached_tokens",
                        "output_tokens",
                        "reasoning_tokens",
                        "elapsed_s",
                        "ttft_s",
                        "est_cost_usd",
                    )
                )
                <= meta.keys(),
                "Telemetry incomplete",
            )
            if model == SNAP:
                require(parse_answers(row["output"]) == row["output"], "Unexpected Snap fields")
            else:
                Audit.model_validate(row["output"])
        if row["status"] == "ok":
            done[key] = row
            missing.discard(key)
            if "grade" in row:
                results[bid].append(row)
        elif row["status"] == "missing":
            require(
                any(k in failed for k in row["passes"])
                or row.get("reason") in ("deadline", "warmup_failed"),
                "Missing result with no failed input",
            )
            missing.add(key)
        elif row["status"] == "skipped":
            require(
                row["role"] in ROLES and row["reason"] in ("deadline", "warmup_failed"), "Unknown skip"
            )
            skipped.add(key)
    require(not pending, "Pending reservations")
    checks = Counter()
    for bid, subset in results.items():
        if head["version"] == VERSION and not (root / "records").exists():
            b = publication_bundle(subset[0]["study"], subset[0]["scale"], root)
            require(b.manifest["id"] == bid, "Incorrect regenerated bundle")
        else:
            b = load_bundle(root, bid)
        _, visible = retrieve(b)
        for row in subset:
            require(row["digest"] == b.manifest["digest"], "Study digest mismatch")
            a = Audit.model_validate(row["output"])
            retrieval = row.get("strategy") in ("retrieval", "rag_snap")
            require(
                grade(a, b, visible if retrieval else None, rules=head["rules"]) == row["grade"],
                "Grade mismatch",
            )
            if "strategy" in row:
                passes = [done[k] for k in row["passes"]]
                require(
                    all(r["bundle"] == bid and row["repeat"] == r["repeat"] for r in passes),
                    "Mismatched upstream record",
                )
                source = Audit.model_validate([r for r in passes if r["model"] == SAVANT][-1]["output"])
                if "source" in row:
                    scores = [r["output"][REAL]["noul"] for r in passes if r["model"] == SNAP]
                    require(
                        scores == row["scores"] and len(scores) == len(source.candidates),
                        "Gate coverage mismatch",
                    )
                    kept = [c for c, p in zip(source.candidates, scores) if p >= 0.5]
                    require(kept == a.candidates, "Threshold mismatch")
                else:
                    require(a == source, "Source reply mismatch")
                checks["strategy_rows"] += 1
            else:
                checks["specialist_rows"] += 1
    checks["missing_results"] = len(missing)
    checks["failed_specialists"] = sum(r["role"] in ROLES for r in failed.values())
    checks["skipped_specialists"] = len(skipped)
    strategies = 6 if head["engine"] == "runner-4" else 5
    require(
        checks["strategy_rows"] + len(missing) == strategies * head["planned"],
        "Unaccounted strategy rows",
    )
    require(
        checks["specialist_rows"] + checks["failed_specialists"] + len(skipped) == 3 * head["planned"],
        "Unaccounted specialist rows",
    )
    violations = rate_violations(rows)
    return dict(
        sha256=hashlib.sha256(raw).hexdigest(),
        passed=not violations,
        rolling_minute_violations=violations,
        mode=head["mode"],
        bundles=len({r["bundle"] for r in rows[1:]}),
        **checks,
        peak=dict(peak),
        reservations=dict(totals),
        decisions=sum(r.get("model") == SNAP for r in done.values()),
    )


def verify(path, root):
    report = audit(path, root)
    require(report["passed"], "Rolling minute limit exceeded")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ledger", required=True, type=Path)
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    report = audit(args.ledger, args.data)
    print(json.dumps(report, indent=2))
    if not report["passed"]:
        raise SystemExit("Rolling minute limit exceeded")
