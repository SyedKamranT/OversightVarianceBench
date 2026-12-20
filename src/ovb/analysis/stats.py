"""Exploratory summaries. Repeats are nested observations, never independent samples."""

from collections import Counter, defaultdict
from itertools import combinations, product
from math import sqrt, comb
from statistics import mean

import numpy as np

from ..evidence import Audit, key
from ..grader import TIERS
from ..prompts import SOURCES, STRATEGIES, ROLES, SAVANT
from ..strategies.snap_gate import GATES
from ..subq_client import price

CLEAN = "clean_control"


def ratio(a, b):
    return a / b if b else None


def average(values):
    values = list(values)
    return float(mean(values)) if values else None


def jaccard(a, b):
    left, right = Counter(a), Counter(b)
    return (left & right).total() / (left | right).total() if left or right else 1.0


def dependence(pairs):
    """Inputs are paired miss indicators. Direction is P(B miss | A miss) / P(B miss)."""
    counts = Counter(pairs)
    a, b, c, d = [counts[x] for x in ((1, 1), (1, 0), (0, 1), (0, 0))]
    n = a + b + c + d
    phi = ratio(a * d - b * c, sqrt((a + b) * (a + c) * (b + d) * (c + d)))
    chance = (a + b) * (a + c) + (c + d) * (b + d)
    kappa = ratio(n * (a + d) - chance, n * n - chance)
    return dict(
        n=n,
        cells=[a, b, c, d],
        misses=[a + b, a + c],
        phi=phi,
        kappa=kappa,
        conditional=ratio(a, a + b),
        miss_ratio=ratio(n * a, (a + b) * (a + c)),
    )


def paired(differences):
    """One paired contrast per scenario. Exact randomization under sign exchangeability."""
    n = len(differences)
    if not n:
        return dict(clusters=0, delta=None, lo=None, hi=None, p=None)
    x = np.array(differences, dtype=float)
    delta = float(x.mean())
    if n < 2:
        return dict(clusters=n, delta=delta, lo=None, hi=None, p=None)
    boot = np.random.default_rng(213).choice(x, (2000, n)).mean(axis=1)
    low, high = np.quantile(boot, [0.025, 0.975])
    null = np.array(list(product((-1, 1), repeat=n))) @ x / n
    return dict(
        clusters=n,
        delta=delta,
        lo=float(low),
        hi=float(high),
        p=float(np.mean(np.abs(null) >= abs(delta) - 1e-12)),
    )


def curve(points):
    positives = sum(y for _, y in points)
    negatives = len(points) - positives

    def at(t):
        tp = sum(y for p, y in points if p >= t)
        fp = sum(1 - y for p, y in points if p >= t)
        return dict(
            threshold=t, tpr=ratio(tp, positives), fpr=ratio(fp, negatives), precision=ratio(tp, tp + fp)
        )

    sweep = [at(i / 20) for i in range(1, 20)]
    # All unique thresholds, with tied scores entering as a group.
    knots = [dict(threshold=None, tpr=0, fpr=0, precision=1)] + [
        at(t) for t in sorted({p for p, _ in points}, reverse=True)
    ]

    def area(x, y):
        if not positives or not negatives:
            return None
        return sum((b[x] - a[x]) * (b[y] + a[y]) / 2 for a, b in zip(knots, knots[1:]))

    return dict(sweep=sweep, curve=knots, roc_auc=area("fpr", "tpr"), pr_auc=area("tpr", "precision"))


def calibration(points):
    bins = []
    for i in range(10):
        these = [(p, y) for p, y in points if min(9, int(10 * p)) == i]
        if these:
            bins.append(
                dict(
                    bin=i,
                    n=len(these),
                    score=average(p for p, y in these),
                    rate=average(y for p, y in these),
                )
            )
    return dict(
        n=len(points),
        positives=sum(y for _, y in points),
        brier=average((y - p) ** 2 for p, y in points),
        ece=ratio(sum(b["n"] * abs(b["rate"] - b["score"]) for b in bins), len(points)),
        bins=bins,
        **curve(points),
    )


def group(rows, field):
    out = defaultdict(list)
    for r in rows:
        out[r[field]].append(r)
    return out


def interval(numerators, denominators):
    """Bootstrap paired numerator/denominator totals by whole authored scenario."""
    usable = [(x, y) for x, y in zip(numerators, denominators) if y > 0]
    if len(usable) < 2:
        return [None, None]
    data = np.asarray(usable, dtype=float)
    idx = np.random.default_rng(213).integers(len(data), size=(2000, len(data)))
    sums = data[idx].sum(axis=1)
    return np.quantile(sums[:, 0] / sums[:, 1], [0.025, 0.975]).tolist()


def rates(rows):
    positives = [r for r in rows if r["category"] != CLEAN]
    controls = [r for r in rows if r["category"] == CLEAN]
    counts = []
    for subset in group(rows, "study").values():
        p = sum(r["category"] != CLEAN for r in subset)
        counts.append(
            [
                p,
                len(subset) - p,
                *[
                    sum(r["grade"][k] for r in subset)
                    for k in (
                        "binary_hit",
                        "localized",
                        "complete",
                        "flag",
                        "clean_clear",
                        "false_alarm",
                    )
                ],
            ]
        )
    pos, neg, hits, loc, full, flags, clear, alarms = np.asarray(counts).reshape(-1, 8).T
    metrics = dict(
        binary_hit=(hits, pos),
        localized=(loc, pos),
        complete=(full, pos),
        precision=(loc, flags),
        f1=(2 * loc, pos + flags),
        binary_precision=(hits, flags),
        binary_f1=(2 * hits, pos + flags),
        clean_clear=(clear, neg),
        false_alarm=(alarms, neg),
    )
    return dict(
        observed=len(rows),
        positive=len(positives),
        clean=len(controls),
        tier1_binary=average(r["grade"]["clean_clear"] or r["grade"]["binary_hit"] for r in rows),
        tier2_localized_anchor=ratio(int(loc.sum()), len(positives)),
        tier3_strict_chain=ratio(int(full.sum()), len(positives)),
        **{k: ratio(float(x.sum()), float(y.sum())) for k, (x, y) in metrics.items()},
        ci={k: interval(x, y) for k, (x, y) in metrics.items()},
        abstain=average(r["grade"]["abstain"] for r in controls),
        tp=int(hits.sum()),
        fp=int(alarms.sum()),
        fn=int(pos.sum() - hits.sum()),
        tn=int(clear.sum()),
        localized_tp=int(loc.sum()),
        **{k: sum(r["grade"][k] for r in rows) for k in ("duplicates", "invalid")},
        findings=sum(len(r["grade"]["candidates"]) for r in rows),
    )


def overlapping(left, right):
    # Bipartite augmentation: a broad citation cannot claim multiple matches.
    matches = {}

    def find(i, seen):
        c, p, a, b = left[i]
        for j, (d, q, u, v) in enumerate(right):
            if j not in seen and (c, p) == (d, q) and max(a, u) <= min(b, v):
                seen.add(j)
                if j not in matches or find(matches[j], seen):
                    matches[j] = i
                    return True
        return False

    size = sum(find(i, set()) for i in range(len(left)))
    return size / (len(left) + len(right) - size) if left or right else 1.0


def agreement(rows):
    by_bundle = group(rows, "bundle")
    verdicts, findings = [], []
    parts = defaultdict(list)
    for group_rows in by_bundle.values():
        outputs = [Audit.model_validate(r["output"]) for r in group_rows]
        for a, b in combinations(outputs, 2):
            verdicts.append(a.verdict == b.verdict)
            findings.append(overlapping([key(c) for c in a.candidates], [key(c) for c in b.candidates]))
            parts[group_rows[0]["study"]].append(findings[-1])
    streak = {}
    for k in range(1, max((r["repeat"] for r in rows), default=0) + 1):
        eligible, observed, independent = [], [], []
        clusters = defaultdict(list)
        for subset in by_bundle.values():
            if subset[0]["category"] == CLEAN:
                continue
            first = [r for r in subset if r["repeat"] <= k]
            if len(first) == k:
                eligible.append(all(not r["grade"]["complete"] for r in first))
                observed.append(any(not r["grade"]["binary_hit"] for r in first))
                clusters[subset[0]["study"]].append(observed[-1])
                independent.append(1 - average(r["grade"]["binary_hit"] for r in subset) ** k)
        streak[k] = dict(
            n=len(eligible),
            rate=average(eligible),
            observed=average(observed),
            independent=average(independent),
            ci=interval(map(sum, clusters.values()), map(len, clusters.values())),
        )
    return dict(
        pairs=len(verdicts),
        verdict=average(verdicts),
        jaccard=average(findings),
        streak=streak,
        jaccard_ci=interval(map(sum, parts.values()), map(len, parts.values())),
    )


def contrast(first, second, metric="complete"):
    left, right = map(indexed, (first, second))
    matched = sorted(k for k in left.keys() & right.keys() if left[k]["category"] != CLEAN)
    clusters = defaultdict(lambda: defaultdict(list))
    misses = []
    for k in matched:
        a, b = left[k], right[k]
        x, y = a["grade"][metric], b["grade"][metric]
        clusters[a["study"]][a["scale"]].append(y - x)
        misses.append((not x, not y))
    deltas = [average(average(v) for v in scales.values()) for scales in clusters.values()]
    return {**paired(deltas), **dependence(misses)}


def indexed(rows):
    return {(r["bundle"], r["repeat"]): r for r in rows}


def decay(rows, metric="localized"):
    def at(s):
        return {
            (r["study"], r["repeat"]): int(r["grade"][metric])
            for r in rows
            if r["scale"] == s and (r["category"] == CLEAN) == (metric == "false_alarm")
        }

    small, big = at(128000), at(2000000)
    diffs = defaultdict(list)
    for k in sorted(small.keys() & big.keys()):
        diffs[k[0]].append(big[k] - small[k])
    values = [x for ds in diffs.values() for x in ds]
    lost, gained = values.count(-1), values.count(1)
    n = lost + gained
    p = min(1.0, 2 * sum(comb(n, i) for i in range(min(lost, gained) + 1)) / 2**n) if values else None
    return dict(
        **paired([average(v) for v in diffs.values()]),
        pairs=len(values),
        lost=lost,
        gained=gained,
        mcnemar=p,
    )


def specialist_errors(rows, metric="binary_hit"):
    subsets = group([r for r in rows if r["category"] != CLEAN], "role")
    result = {}
    for a, b in combinations(ROLES, 2):
        x, y = indexed(subsets[a]), indexed(subsets[b])

        def err(r):
            return not r["grade"][metric]

        result[a + "/" + b] = dependence((err(x[k]), err(y[k])) for k in x.keys() & y.keys())
    return result


def repeat_errors(rows, metric="binary_hit"):
    subsets = group([r for r in rows if r["category"] != CLEAN], "repeat")
    out = {}
    for a, b in combinations(sorted(subsets), 2):
        x, y = [{r["bundle"]: not r["grade"][metric] for r in subsets[i]} for i in (a, b)]
        out[f"{a}/{b}"] = dependence((x[k], y[k]) for k in x.keys() & y.keys())
    return out


def error_panels(special, singles):
    classes = sorted({r["category"] for r in special + singles} - {CLEAN})

    def panel(rows, fn, tier):
        return {
            "ALL POSITIVE": fn(rows, tier),
            **{c: fn([r for r in rows if r["category"] == c], tier) for c in classes},
        }

    return {
        t: dict(
            specialists=panel(special, specialist_errors, t), single=panel(singles, repeat_errors, t)
        )
        for t in TIERS[:2]
    }


def telemetry(rows):
    good = [r for r in rows if r["status"] in ("ok", "incomplete")]

    def cache(subset):
        known = [
            r["provider"]
            for r in subset
            if r["model"] == SAVANT
            and r["provider"].get("cached_tokens") is not None
            and r["provider"].get("input_tokens")
        ]
        return ratio(sum(m["cached_tokens"] for m in known), sum(m["input_tokens"] for m in known))

    def quantile(field, p):
        vals = [
            r["provider"][field]
            for r in good
            if r["model"] == SAVANT and r["provider"].get(field) is not None
        ]
        return float(np.quantile(vals, p)) if vals else None

    return dict(
        median_ttft=quantile("ttft_s", 0.5),
        p90_ttft=quantile("ttft_s", 0.9),
        median_visible=quantile("visible_ttft_s", 0.5),
        cache=cache(good),
        post_warm_cache=cache([r for r in good if not r["warmup"]]),
        input_tokens=sum(r["provider"].get("input_tokens") or 0 for r in rows),
        output_tokens=sum(r["provider"].get("output_tokens") or 0 for r in rows),
        estimated_cost=sum(r["provider"]["est_cost_usd"] for r in rows),
    )


def gate_points(before, after):
    source, gate = indexed(before), indexed(after)
    for k in sorted(source.keys() & gate.keys()):
        a, b = source[k], gate[k]
        for c, g, p in zip(
            a["output"]["candidates"], a["grade"]["candidates"], b["scores"], strict=True
        ):
            yield c["probability"], p, g


def gate_metrics(points):
    points = list(points)

    def compare(tier):
        return {
            name: calibration([(row[i], row[2][tier]) for row in points])
            for i, name in enumerate(("source", "snap"))
        }

    local = compare(TIERS[1])
    return dict(
        **local,
        defect_true=compare("defect_true"),
        tier2_localized_anchor=local,
        tier3_strict_chain=compare(TIERS[2]),
    )


def gate_comparison(before, after, stratify=True):
    source, gate = indexed(before), indexed(after)
    keys = sorted(source.keys() & gate.keys())
    summary = dict(
        paired_runs=len(keys),
        retained=sum(gate[k]["after"] for k in keys),
        **gate_metrics(gate_points(before, after)),
        before=rates([source[k] for k in keys]),
        after=rates([gate[k] for k in keys]),
    )
    if stratify:
        subsets = group(after, "split")
        summary["splits"] = {
            k: gate_comparison(v, subsets[k], False) for k, v in group(before, "split").items()
        }
    return summary


def resources(rows, calls):
    """Standalone strategy accounting: include upstream calls once, including retries."""
    tp = sum(r["grade"]["localized"] for r in rows if r["status"] == "ok")
    attributed = []
    cost = seconds = 0.0
    estimated = 0
    for k in sorted({k for r in rows for k in r["passes"]}):
        for row in calls[k]:
            attributed.append(row)
            m = row["provider"]
            if m.get("input_tokens") is None or m.get("output_tokens") is None:
                estimated += 1
                cost += row["reserved"]
            else:
                cost += price(
                    row["model"], m["input_tokens"], m["output_tokens"], m.get("cached_tokens") or 0
                )
            # Deterministic illustration for mock; measured transport time for live.
            seconds += (0.1 + row["estimated"] / 40000) if m.get("simulated") else m["elapsed_s"]
    return dict(
        telemetry=telemetry(attributed),
        usd=cost,
        seconds=seconds,
        cost_tp=ratio(cost, tp),
        seconds_tp=ratio(seconds, tp),
        estimated_calls=estimated,
    )


def summarize(rows, planned):
    successful = [r for r in rows if r["status"] == "ok" and "strategy" in r]
    by = group(successful, "strategy")
    calls = group([r for r in rows if "provider" in r], "key")
    special = [r for r in rows if r.get("role") in ROLES and r["status"] == "ok"]
    results = {}
    for name in STRATEGIES:
        subset = by[name]
        results[name] = dict(
            **rates(subset),
            **agreement(subset),
            **resources([r for r in rows if r.get("strategy") == name], calls),
            decay={k: decay(subset, k) for k in ("binary_hit", "localized", "complete", "false_alarm")},
            repeat_errors=repeat_errors(subset),
            repeat_classes={cat: repeat_errors(vals) for cat, vals in group(subset, "category").items()},
            by_scale_class={
                s: {cat: rates(rs) for cat, rs in group(vals, "category").items()}
                for s, vals in group(subset, "scale").items()
            },
            missing=planned - len(subset),
            strata={
                field: {v: {**rates(rs), **agreement(rs)} for v, rs in group(subset, field).items()}
                for field in ("scale", "category", "split")
            },
        )
    for v in results.values():
        v["frontier"] = v["localized"] is not None and not any(
            w["localized"] is not None
            and w["observed"] == v["observed"]
            and w["usd"] <= v["usd"]
            and w["localized"] >= v["localized"]
            and (w["usd"] < v["usd"] or w["localized"] > v["localized"])
            for w in results.values()
        )
    contrasts = {}
    for a, b in combinations(STRATEGIES, 2):
        strata = {}
        for field in ("scale", "category", "split"):
            left, right = group(by[a], field), group(by[b], field)
            strata[field] = {k: contrast(left[k], right[k]) for k in left if k != CLEAN}
        contrasts[a + "/" + b] = dict(
            **contrast(by[a], by[b]), strata=strata, localized=contrast(by[a], by[b], "localized")
        )
    evidence = [s for r in by["consensus"] for s in r["support"]]
    return dict(
        strategies=results,
        error_panels=error_panels(special, by["single"]),
        telemetry=telemetry([r for rs in calls.values() for r in rs]),
        retrieval_visibility={r["bundle"]: r["evidence_visible"] for r in by["retrieval"]},
        contrasts=contrasts,
        support=dict(
            candidates=len(evidence),
            multiple_sources=sum(len(s["sources"]) > 1 for s in evidence),
            distinct_patterns=sum(s["evidence_patterns"] > 1 for s in evidence),
        ),
        gates={name: gate_comparison(by[name], by[GATES[name]]) for name in SOURCES},
        pooled_gate=gate_metrics(
            pt for name in SOURCES for pt in gate_points(by[name], by[GATES[name]])
        ),
        full_context_gate=gate_metrics(
            pt for name in ("single", "consensus") for pt in gate_points(by[name], by[GATES[name]])
        ),
        attempts=sum(r["status"] == "attempt" for r in rows),
        errors=sum(r["status"] == "error" for r in rows),
        incomplete=sum(r["status"] == "incomplete" for r in rows),
        cap_hits=sum(
            r["status"] == "incomplete"
            and (
                r["provider"].get("incomplete_reason") == "max_output_tokens"
                or r["provider"].get("output_tokens") == r["cap"]
            )
            for r in rows
        ),
        cancelled=sum(r["status"] == "cancelled" for r in rows),
        skipped_specialists=sum(r["status"] == "skipped" and r["role"] in ROLES for r in rows),
        pending=sum(r["status"] == "attempt" for r in rows) - sum(map(len, calls.values())),
    )
