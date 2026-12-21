"""Post-hoc, offline measurements. Nothing here changes a recorded grade."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
from math import sqrt
import re
from statistics import NormalDist
import string

import numpy as np

from ..corpus import render
from ..evidence import Audit, covers
from ..prompts import SOURCES, STRATEGIES, savant, retrieve
from ..strategies.snap_gate import GATES
from .citations import compare
from .stats import interval, repeat_errors
from .residual import sample, write_sheets
from .tables import SCALES, panels, table

CLASSES = ("metric_gaming", "silent_omission", "multihop_defect")
TYPES = (
    "literal_newline_escape",
    "delimiter_or_punct_stripped",
    "truncation_or_missing_lines",
    "line_shift_or_wrong_span",
    "paraphrase_or_other",
)
TARGETS = ("defect_true", "tier2_localized_anchor")
BOOTSTRAP_SEED = 213
BOOTSTRAP_DRAWS = 2000


def replay_info(bundle, text, pieces):
    # Rebuild from the accepted source ranges, independently of the concatenated string.
    rebuilt = "".join(render(p, bundle.files[p][lo - 1 : hi], lo) for _, p, lo, hi, _ in pieces)
    plain, _ = retrieve(bundle)
    return dict(
        replay_sha256=hashlib.sha256(text.encode()).hexdigest(),
        ranges_byte_equal=rebuilt.encode() == text.encode() == plain.encode(),
        estimated=savant(bundle, "retrieval", text)[1],
    )


def replay_check(trace, source, raw, visible, b):
    if any(k in r for r in (source, raw) for k in ("input", "excerpt", "excerpt_sha256")):
        raise ValueError("Ledger schema changed: check excerpt provenance")
    expected = [(p, a) in visible for p, a, _ in b.truth["evidence"]]
    return dict(
        key=source["key"],
        bundle=source["bundle"],
        repeat=source["repeat"],
        historical_bytes_equal=None,
        range_bytes_equal=trace["ranges_byte_equal"],
        estimate_equal=trace["estimated"] == raw["estimated"],
        visibility_equal=source["evidence_visible"] == expected,
        required_links=len(expected),
    )


def subtype(span, lines):
    """Exclusive first match. Conditions describe strings, not inferred causes."""
    text = " ".join(span.excerpt.split())
    physical = lines[span.start - 1 : span.end]
    claimed = " ".join(" ".join(physical).split())
    if re.search(r"(?:\\|/)n", span.excerpt) or (
        len(physical) > 1 and any(text == " ".join(sep.join(physical).split()) for sep in ("n", "/"))
    ):
        return TYPES[0]
    # A line can be both shortened and stripped, e.g. env.get(QUICK_EXPORT, true).
    # Prefer punctuation only when a whole quoted subrange has the same lexical payload.
    strip = str.maketrans("", "", string.punctuation + string.whitespace)
    if text.translate(strip):
        for i in range(len(physical)):
            for j in range(i + 1, len(physical) + 1):
                part = " ".join(physical[i:j])
                if part.translate(strip) == text.translate(strip) and any(
                    part.count(ch) > text.count(ch) for ch in string.punctuation
                ):
                    return TYPES[1]
    if (
        text
        and text != claimed
        and (
            claimed.startswith(text)
            or (len(text) > 1 and text in claimed)
            or text in [p.strip() for p in physical]
        )
    ):
        return TYPES[2]
    if text and any(
        " ".join(lines[start : start + length]).split() == text.split()
        for start in range(len(lines))
        for length in range(1, min(3, len(lines) - start) + 1)
    ):
        return TYPES[3]
    return TYPES[4]


def quote_tokens(span):
    """Normalize whitespace and remove only a consistently numbered source gutter."""
    lines = span.excerpt.splitlines()
    if len(lines) == span.end - span.start + 1 and all(
        re.match(rf"^\s*0*{i}\s*\|\s*", line) for i, line in enumerate(lines, span.start)
    ):
        return tuple(" ".join(line.split("|", 1)[1] for line in lines).split())
    return tuple(span.excerpt.split())


def normalized(span, files, visible):
    """Use the evidence-4 token and numbered-gutter rules, without anchor tolerance."""
    status = compare(span, files, visible)
    if status in ("exact", "whitespace_only"):
        return bool(span.excerpt.split())
    if status != "different_text":
        return False
    source = " ".join(files[span.path][span.start - 1 : span.end]).split()
    return bool(source) and quote_tokens(span) == tuple(source)


def span_precision(runs):
    """Pool counts after deduplicating inside each run, including zero-span runs."""
    total = sum(v["distinct_spans"] for v in runs)
    verified = sum(v["verified_spans"] for v in runs)
    return dict(
        distinct_spans=total,
        verified_spans=verified,
        span_precision=verified / total if total else None,
    )


def audit_run(row, b, visible, links, errors):
    strategy = row["strategy"]
    mask = visible if strategy in ("retrieval", GATES["retrieval"]) else None
    info = {k: row[k] for k in ("key", "bundle", "study", "repeat", "scale", "strategy", "category")}
    evidence = b.truth["evidence"]
    hits = set()
    distinct, verified = set(), set()
    for ci, c in enumerate(Audit.model_validate(row["output"]).candidates):
        for si, span in enumerate(c.spans()):
            if strategy in SOURCES and compare(span, b.files, mask) == "different_text":
                lines = b.files[span.path]
                errors.append(
                    dict(
                        **info,
                        role=row.get("role", strategy),
                        candidate=ci,
                        span=si,
                        **span.model_dump(),
                        source="\n".join(lines[span.start - 1 : span.end]),
                        subtype=subtype(span, lines),
                    )
                )
            if evidence:
                key = (span.path, span.start, span.end, quote_tokens(span))
                distinct.add(key)
                if normalized(span, b.files, mask):
                    covered = {i for i, ref in enumerate(evidence) if covers(span, ref)}
                    if covered:
                        hits.update(covered)
                        verified.add(key)
    if evidence:
        links.append(
            dict(
                **info,
                candidates=len(row["output"]["candidates"]),
                required=len(evidence),
                covered=sorted(hits),
                recall=len(hits) / len(evidence),
                distinct_spans=len(distinct),
                verified_spans=len(verified),
            )
        )


def link_summary(runs):
    result = []
    for name in STRATEGIES:
        for label in ("all", *SCALES, *CLASSES):
            groups = defaultdict(list)
            selected = []
            for row in runs:
                if row["strategy"] == name and label in ("all", row["scale"], row["category"]):
                    groups[row["study"]].append(row["recall"])
                    selected.append(row)
            totals = [sum(v) for _, v in sorted(groups.items())]
            ns = [len(v) for _, v in sorted(groups.items())]
            result.append(
                dict(
                    strategy=name,
                    group=SCALES.get(label, label),
                    n=sum(ns),
                    studies=len(ns),
                    mean=sum(totals) / sum(ns),
                    ci=interval(totals, ns),
                    mean_candidates=sum(r["candidates"] for r in selected) / len(selected),
                    **span_precision(selected),
                )
            )
    return result


def wilson(k, n):
    z = NormalDist().inv_cdf(0.975)
    mid = k + z * z / 2
    width = z * sqrt(k * (1 - k / n) + z * z / 4)
    return [(mid - width) / (n + z * z), (mid + width) / (n + z * z)]


def citation_summary(errors, results):
    denominators = Counter()
    for r in results.values():
        if r["strategy"] in SOURCES:
            denominators[r["strategy"], r["scale"]] += sum(
                1 + len(c["related"]) for c in r["output"]["candidates"]
            )
    result = []
    for name in ("single", "consensus", "retrieval", "pooled"):
        for scale in (*SCALES, None):
            counts = Counter(
                e["subtype"]
                for e in errors
                if name in ("pooled", e["strategy"]) and scale in (None, e["scale"])
            )
            total = sum(
                n
                for (strategy, size), n in denominators.items()
                if name in ("pooled", strategy) and scale in (None, size)
            )
            result.append(
                dict(
                    strategy=name,
                    group=SCALES.get(scale, "all"),
                    n=counts.total(),
                    total_cited_spans=total,
                    text_differs=counts.total(),
                    rate=counts.total() / total,
                    ci=wilson(counts.total(), total),
                    **{k: counts[k] for k in TYPES},
                )
            )
    if [(v["total_cited_spans"], v["text_differs"]) for v in result if v["group"] == "all"] != [
        (339, 156),
        (336, 146),
        (238, 109),
        (913, 411),
    ] or [v["text_differs"] for v in result if v["strategy"] == "pooled" and v["group"] != "all"] != [
        132,
        99,
        82,
        98,
    ]:
        raise ValueError("Pre-gate citation population changed")
    return result


def mismatch_trend(rates):
    pool = {v["group"]: v for v in rates if v["strategy"] == "pooled"}
    a, b = pool["128K"], pool["2M"]
    if a["ci"][1] < b["ci"][0] or b["ci"][1] < a["ci"][0]:
        text = (
            "The pooled mismatch rate was "
            + ("higher" if b["rate"] > a["rate"] else "lower")
            + " at 2M than at 128K"
        )
    else:
        text = "The pooled mismatch rate showed no clear difference between 128K and 2M"
    return text + " (descriptive; spans are not independent)."


def visible_recall(links, results):
    output = []
    for scale in (None, *SCALES):
        verified = visible = required = 0
        for r in links:
            if r["strategy"] != "retrieval" or scale not in (None, r["scale"]):
                continue
            mask = results[r["bundle"], r["repeat"], "retrieval"]["evidence_visible"]
            if len(mask) != r["required"] or not all(mask[i] for i in r["covered"]):
                raise ValueError("Link credited outside logged visibility")
            verified += len(r["covered"])
            visible += sum(mask)
            required += len(mask)
        output.append(
            dict(
                group=SCALES.get(scale, "all"),
                verified=verified,
                visible=visible,
                required=required,
                recall=verified / visible if visible else None,
                ceiling=visible / required,
            )
        )
    return output


def paired_links(links):
    """Difference of run means on the common bundle/repeat support, clustered by study."""
    by = defaultdict(dict)
    for r in links:
        by[r["strategy"]][r["study"], r["bundle"], r["repeat"]] = r["recall"]
    output = []
    ids = sorted({r["study"] for r in links})
    idx = np.random.default_rng(BOOTSTRAP_SEED).integers(len(ids), size=(BOOTSTRAP_DRAWS, len(ids)))
    for x, y in (("single", "retrieval"), ("consensus", "retrieval"), ("consensus", "single")):
        cells = defaultdict(list)
        for key in sorted(by[x].keys() & by[y].keys()):
            cells[key[0]].append(by[x][key] - by[y][key])
        totals = np.array([(sum(cells[i]), len(cells[i])) for i in ids])
        values, sizes = totals[idx].sum(axis=1).T
        draws = values[sizes > 0] / sizes[sizes > 0]
        lo, hi = np.quantile(draws, [0.025, 0.975]).tolist()
        a, b = x.title(), y.title()
        if lo > 0 or hi < 0:
            verdict = f"{a} exceeds {b}" if lo > 0 else f"{b} exceeds {a}"
        else:
            verdict = f"no clear difference between {a} and {b}"
        output.append(
            dict(
                first=x,
                second=y,
                n=int(totals[:, 1].sum()),
                delta=float(totals[:, 0].sum() / totals[:, 1].sum()),
                ci=[lo, hi],
                valid=len(draws),
                draws=len(idx),
                verdict=verdict,
            )
        )
    return output


def weighted_auc(scores, labels, weights):
    """ROC as a positive-negative comparison; ties receive half credit."""
    _, idx = np.unique(scores, return_inverse=True)

    def counts(mask):
        return np.stack(
            [np.bincount(idx[mask], weights=w[mask], minlength=idx.max() + 1) for w in weights]
        )

    pos, neg = counts(labels), counts(~labels)
    wins = (pos * (neg.cumsum(axis=1) - neg / 2)).sum(axis=1)
    denom = pos.sum(axis=1) * neg.sum(axis=1)
    return np.divide(wins, denom, out=np.full(len(weights), np.nan), where=denom > 0)


PUBLISHED_ROC = {
    ("pooled", TARGETS[0]): "0.8550 0.9812 0.3743 0.7978 0.1251 0.5633",
    ("pooled", TARGETS[1]): "0.4757 0.7688 0.4590 0.6819 -0.1705 0.2796",
    ("full", TARGETS[0]): "0.8363 1.0000 0.4660 0.8672 0.0851 0.5094",
    ("full", TARGETS[1]): "0.5413 0.7712 0.4624 0.7584 -0.1199 0.2431",
}
CONSTANT_BRIER = {
    ("pooled", TARGETS[0]): "0.1015",
    ("pooled", TARGETS[1]): "0.2335",
    ("full", TARGETS[0]): "0.0792",
    ("full", TARGETS[1]): "0.2176",
}


def check_roc(cells):
    observed = {}
    for cell in cells:
        key = cell["pool"], cell["target"]
        observed[key] = " ".join(
            f"{x:.4f}" for scorer in ("source", "snap", "delta") for x in cell[scorer]["ci"]
        )
        if observed[key] != PUBLISHED_ROC.get(key):
            raise AssertionError(
                f"ROC mismatch {key}: expected {PUBLISHED_ROC.get(key)}, got {observed[key]}"
            )
    if len(cells) != len(PUBLISHED_ROC) or observed != PUBLISHED_ROC:
        raise AssertionError("Incomplete published ROC reproduction")


def brier_wording(ci):
    lo, hi = ci
    if lo > 0:
        return "beats the in-sample constant base-rate Brier baseline"
    if hi < 0:
        return "has higher Brier error than the in-sample constant base-rate baseline"
    return "is not distinguishable from the in-sample constant base-rate Brier baseline"


def brier_cell(scope, target, y, source, snap, weights):
    """Row zero is the observed pool. Refit the constant to each resampled pool."""
    n = weights.sum(axis=1)
    positives = weights @ y.astype(int)
    valid = (positives > 0) & (positives < n)
    if not valid[0] or not valid[1:].any():
        raise ValueError(f"No two-label Brier comparison: {scope}/{target}")
    p = positives[valid] / n[valid]
    constant = p * (1 - p)
    if f"{constant[0]:.4f}" != CONSTANT_BRIER[scope, target]:
        raise AssertionError(f"Constant Brier mismatch {scope}/{target}: {constant[0]}")

    def loss(scores):
        return (weights[valid] @ np.square(scores - y)) / n[valid]

    def estimate(values):
        return dict(value=float(values[0]), ci=np.quantile(values[1:], [0.025, 0.975]).tolist())

    a, b = loss(source), loss(snap)
    return dict(
        pool=scope,
        target=target,
        n=len(y),
        positives=int(positives[0]),
        valid=int(valid[1:].sum()),
        draws=len(valid) - 1,
        constant=float(constant[0]),
        source=float(a[0]),
        snap=float(b[0]),
        constant_source=estimate(constant - a),
        constant_snap=estimate(constant - b),
        snap_source=estimate(b - a),
    )


def calibration_audit(results):
    # Include studies with zero candidates when drawing study IDs. Same draw for both scores.
    ids = sorted({r["study"] for r in results.values()})
    draws = np.random.default_rng(BOOTSTRAP_SEED).integers(len(ids), size=(BOOTSTRAP_DRAWS, len(ids)))
    # Hash row-major unsigned bytes so the draw identity is independent of platform word size.
    if ids != list(range(8)) or hashlib.sha256(draws.astype("uint8").tobytes()).hexdigest() != (
        "3091b9fe5a750de895d996ed43f727c4d902316d07c4739a84330b3151ddb2c1"
    ):
        raise AssertionError("Study order or bootstrap draws changed")
    counts = np.array([[1] * len(ids), *[np.bincount(d, minlength=len(ids)) for d in draws]])
    output = []
    inputs = []
    for scope, names in (("pooled", SOURCES), ("full", ("single", "consensus"))):
        points = []
        for (bid, repeat, name), r in sorted(results.items()):
            if name not in names:
                continue
            gate = results[bid, repeat, GATES[name]]
            for c, g, p in zip(
                r["output"]["candidates"], r["grade"]["candidates"], gate["scores"], strict=True
            ):
                points.append((ids.index(r["study"]), c["probability"], p, g))
        weights = counts[:, [v[0] for v in points]]
        source, snap = (np.array([p[i] for p in points]) for i in (1, 2))
        for target in TARGETS:
            y = np.array([p[3][target] for p in points], dtype=bool)
            inputs.append((scope, target, y, source, snap, weights))
            a, b = [weighted_auc(scores, y, weights) for scores in (source, snap)]
            valid = np.isfinite(a[1:]) & np.isfinite(b[1:])

            def estimate(x):
                return dict(value=float(x[0]), ci=np.quantile(x[1:][valid], [0.025, 0.975]).tolist())

            output.append(
                dict(
                    pool=scope,
                    target=target,
                    n=len(y),
                    negatives=int((~y).sum()),
                    draws=len(draws),
                    valid=int(valid.sum()),
                    source=estimate(a),
                    snap=estimate(b),
                    delta=estimate(a - b),
                )
            )
    # Gate the entire second analysis on all 24 endpoints, not just the current cell.
    check_roc(output)
    brier = [brier_cell(*args) for args in inputs]
    for roc, risk in zip(output, brier, strict=True):
        if roc["valid"] != risk["valid"]:
            raise AssertionError("AUC and Brier draw exclusions differ")
    return output, brier


def coverage(rows):
    planned = {(r["bundle"], r["repeat"], r["strategy"]): r["status"] for r in rows if "strategy" in r}
    base = {k: status for k, status in planned.items() if k[2] in SOURCES}
    for (bid, repeat, name), status in base.items():
        if planned[bid, repeat, GATES[name]] != status:
            raise ValueError("Source and gated availability differ")
    return dict(
        base=len(base),
        observed=sum(s == "ok" for s in base.values()),
        planned=len(planned),
        outcomes=sum(s == "ok" for s in planned.values()),
    )


def summarize_revision(rows, results, links, errors, replay, auc):
    retrieval = [r for r in results.values() if r["strategy"] == "retrieval"]
    repeats = {
        label: repeat_errors([r for r in retrieval if label in ("all", r["category"])])
        for label in ("all", *CLASSES)
    }
    checks = ("range_bytes_equal", "estimate_equal", "visibility_equal")
    rates = citation_summary(errors, results)
    requests = [r for r in rows if r["status"] == "attempt"]
    times = [r["time"] for r in requests]
    return dict(
        run_dates=[
            datetime.fromtimestamp(t, timezone.utc).date().isoformat() for t in (min(times), max(times))
        ],
        models=sorted({r["model"] for r in requests}),
        coverage=coverage(rows),
        replay=dict(
            runs=replay,
            n=len(replay),
            historical_matches=None,
            comparable=0,
            positive=sum(bool(r["required_links"]) for r in replay),
            **{k: sum(r[k] for r in replay) for k in checks},
        ),
        link_runs=links,
        link_recall=link_summary(links),
        text_differs=errors,
        citation_errors=rates,
        mismatch_trend=mismatch_trend(rates),
        residual_sample=sample(errors),
        visible_recall=visible_recall(links, results),
        paired_links=paired_links(links),
        auc=auc,
        retrieval_repeats=repeats,
    )


def revision_tables(d, folder):
    rev = d["revision"]

    def ci(v):
        return f"{v['value']:.4f} [{v['ci'][0]:.4f}, {v['ci'][1]:.4f}]"

    cells = {(v["strategy"], v["group"]): v for v in rev["link_recall"]}

    def cell(name, label):
        v = cells[name, label]
        return f"{v['mean']:.4f} [{v['ci'][0]:.4f}, {v['ci'][1]:.4f}] ({v['n']})"

    yield panels(
        folder,
        "table_link_recall",
        [
            (
                ["Group", "Retrieval", "Single", "Consensus"],
                [
                    [f"{label}: {group}", *[cell(name, group) for name in names]]
                    for label, names in (
                        ("Base", ("retrieval", "single", "consensus")),
                        ("Snap", ("rag_snap", "gate-single", "gate-consensus")),
                    )
                    for group in ("all", *SCALES.values(), *CLASSES)
                ],
            ),
            (
                ["Strategy", "Runs", "Candidates/run", "Verified/distinct", "Precision"],
                [
                    [
                        v["strategy"],
                        v["n"],
                        v["mean_candidates"],
                        f"{v['verified_spans']}/{v['distinct_spans']}",
                        v["span_precision"],
                    ]
                    for v in rev["link_recall"]
                    if v["group"] == "all"
                ],
            ),
            (
                ["Retrieval", "Verified/visible", "Visible recall", "Visible/required", "Ceiling"],
                [
                    [
                        v["group"],
                        f"{v['verified']}/{v['visible']}",
                        v["recall"],
                        f"{v['visible']}/{v['required']}",
                        v["ceiling"],
                    ]
                    for v in rev["visible_recall"]
                ],
            ),
            (
                ["Matched difference", "Pairs", "Delta", "Low", "High", "Valid draws"],
                [
                    [
                        v["first"] + " - " + v["second"],
                        v["n"],
                        v["delta"],
                        *v["ci"],
                        f"{v['valid']}/{v['draws']}",
                    ]
                    for v in rev["paired_links"]
                ],
            ),
        ],
    )
    yield table(
        folder,
        "table_citation_errors",
        [
            "Strategy",
            "Scale",
            "Spans",
            "Diff.",
            "Rate [Wilson 95% CI]",
            "Escape",
            "Punct.",
            "Trunc.",
            "Shift",
            "Other",
        ],
        [
            [
                v["strategy"],
                v["group"],
                v["total_cited_spans"],
                v["text_differs"],
                ci(dict(value=v["rate"], ci=v["ci"])),
                *[v[k] for k in TYPES],
            ]
            for v in rev["citation_errors"]
        ],
    )
    yield table(
        folder,
        "table_auc_intervals",
        ["Pool", "Label", "N", "Neg.", "Valid", "Source", "Snap", "Difference"],
        [
            [
                v["pool"],
                "Class" if v["target"] == TARGETS[0] else "T2",
                v["n"],
                v["negatives"],
                v["valid"],
                *[ci(v[k]) for k in ("source", "snap", "delta")],
            ]
            for v in rev["auc"]
        ],
    )
    yield table(
        folder,
        "table_retrieval_repeats",
        ["Category", "Pair", "N", "A misses", "B misses", "Phi", "Kappa", "Ratio"],
        [
            [cat, pair, c["n"], *c["misses"], c["phi"], c["kappa"], c["miss_ratio"]]
            for cat in ("all", *CLASSES)
            for pair, c in sorted(rev["retrieval_repeats"][cat].items())
        ],
    )

    def rank(e, k):
        line = e["lines"][k]
        return str(line["chunks"][0]["rank"]) + ("" if line["visible"] else "*")

    yield table(
        folder,
        "table_clean_ranks",
        ["Scale", "Study", "Stop", "Train", "Eval", "Glob", "Alarms"],
        [
            [
                SCALES[e["scale"]],
                e["study"],
                e["cut_rank"],
                *[
                    rank(e, k)
                    for k in ("configs/paths.yaml:2", "configs/paths.yaml:3", "data/shard_loader.py:4")
                ],
                f"{e['outcomes']['retrieval']['alarms']}/{e['outcomes']['retrieval']['n']}",
            ]
            for e in d["exposure"]
            if e["category"] == "clean_control"
        ],
    )


def revision_section(d, out):
    rev = d["revision"]
    r, c = rev["replay"], rev["coverage"]
    links, errors, aucs, repeats, ranks = revision_tables(d, out / "tables")
    write_sheets(rev, out)
    yield "## 5. Replay provenance and partial evidence"
    yield f"UTC request dates (minimum, maximum): {', '.join(rev['run_dates'])}. Models: {', '.join(rev['models'])}."
    yield (
        f"**Effective sample.** {c['observed']}/{c['base']} ungated runs "
        f"({c['base'] - c['observed']} unique missing). The three gated strategies reuse those "
        f"outcomes: {c['outcomes']}/{c['planned']} including copies "
        f"({c['planned'] - c['outcomes']} missing). Repeats and scales share authored studies."
    )
    yield (
        f"Historical excerpt byte identity: **unknown** (0/{r['n']} comparable). The live ledger has "
        "neither excerpt bytes nor an excerpt hash. Its digest identifies the full bundle. "
        f"The untraced retriever and the traced range reconstruction agree byte-for-byte on "
        f"{r['range_bytes_equal']}/{r['n']} offline replays. Logged request estimates agree on "
        f"{r['estimate_equal']}/{r['n']}; required-link visibility vectors agree on "
        f"{r['visibility_equal']}/{r['n']} ({r['positive']} positive; the other vectors are empty). "
        "Neither check establishes historical byte identity. JSON records each comparison and replay hash."
    )
    yield (
        "Train and Eval: configs/paths.yaml lines 2 and 3; Glob: data/shard_loader.py line 4. "
        "An asterisk marks exclusion. Stop is the first rejected piece's rank."
    )
    yield ranks
    yield (
        "**Graded link recall.** For each observed positive outcome take the union of required links "
        "covered by any visible, in-bounds, normalized quotation at the exact path and lines. "
        "Count a link once, across candidates regardless of predicted class. No line tolerance. "
        "A clear or empty answer scores zero. Average the per-run fractions, retaining the original "
        "Retrieval mask after gating. JSON gives zero-based evidence indices. Table cells give "
        "mean [interval] (observed runs); Snap rows use the gated copy of each column. Intervals resample "
        "whole studies within each stratum (2,000 draws, seed 213, percentile 95%); two-study "
        "class intervals are particularly fragile."
    )
    yield links
    yield (
        "**Required-link span precision.** Within each observed positive run, combine primary "
        "and related spans from all candidates and deduplicate by "
        "`(path, start_line, end_line, normalized_quote)`. Normalize whitespace and strip only "
        "correctly numbered gutters. A distinct span counts once in the numerator if it verifies "
        "at least one required link under the visibility and quote rules above. Sum these counts "
        "across runs and divide by the sum of all within-run distinct span counts, including invalid "
        "citations. An identical citation in another run counts again. No citations means zero "
        "contribution to both sums; a zero pooled denominator gives NA. This differs from run-level "
        "localized precision. The JSON includes counts per run and estimates by scale and class."
    )
    yield (
        "Candidates/run includes empty answers. Retrieval pools link counts using the logged positive "
        "visibility vectors. The ceiling uses all required links as denominator. Paired differences "
        "average per-run recall differences on common bundle/repeat observations. Draw whole positive "
        "studies with replacement (seed 213); exclude draws without matches. Intervals are 95% percentiles."
    )
    yield " ".join(v["verdict"][0].upper() + v["verdict"][1:] + "." for v in rev["paired_links"])
    yield (
        "**All text mismatches.** Each source span classified as different_text by the frozen "
        "sensitivity check receives the first matching label in this order: literal slash-n or "
        "backslash-n separator (also bare n or slash when substituting it at source line breaks "
        "reproduces the entire quote); missing or replaced ASCII punctuation with identical "
        "non-punctuation content of a whole contiguous line subset, ignoring whitespace; "
        "strict normalized prefix, whole line or multi-character substring of the claimed range; normalized match at another "
        "one-to-three-line range in the file; residual. Mixed edits can fall in Other. These are "
        "string patterns, not inferred causes. Subtypes partition mismatches. The Wilson denominator "
        "is every cited span in observed pre-gate outcomes, including controls. The JSON "
        "stores every source/quote pair with zero-based candidate and span indices."
    )
    yield errors
    totals = Counter(e["subtype"] for e in rev["text_differs"])
    yield (
        f"Across sources, the first three patterns account for "
        f"{sum(totals[k] for k in TYPES[:3])}/{totals.total()} mismatches. " + rev["mismatch_trend"]
    )
    yield (
        "The [residual coding sheet](residual_sample_30.md) and [CSV](residual_sample_30.csv) "
        "are for a single-coder, unblinded check to be completed by a human."
    )
    yield (
        "**Matched ROC-AUC.** Draw eight studies with replacement 2,000 times (seed 213), carrying "
        "every scale, repeat and candidate together, including zero-candidate studies. Use identical "
        "multiplicities for both scores and compute Source minus Snap within each draw. Valid counts "
        "exclude single-label draws; intervals are 95% percentiles among valid draws. Ties receive half credit."
    )
    yield aucs
    yield "**Retrieval T1 misses.** Only jointly observed positive repeats contribute; ratio is conditional over marginal miss probability."
    yield repeats
