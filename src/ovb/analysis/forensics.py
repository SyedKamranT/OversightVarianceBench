"""Post-hoc diagnostics on the pinned live ledger. No grade or retrieval changes."""

from collections import Counter, defaultdict
from itertools import combinations, product

from ..corpus import count, render, SCALES
from ..evidence import Audit, valid, key, support
from ..failure_templates import C, D, W, P, Q, G, F, S, core
from ..prompts import ROLES, SAVANT, QUERY, STRATEGIES, retrieve, rank_scores, terms
from ..strategies.snap_gate import decision
from .records import publication_bundle
from .localization import checked_run, failure_counts, targets_anchor
from .revision import audit_run, calibration_audit, replay_check, replay_info, summarize_revision
from .stats import gate_metrics, gate_points


def failed_calls(rows):
    missing = [r for r in rows if r["status"] == "missing"]
    errors = []
    for r in rows:
        if r.get("model") != SAVANT or r["status"] not in ("error", "incomplete"):
            continue
        m = r["provider"]
        impacts = [v for v in missing if r["key"] in v["passes"]]
        errors.append(
            dict(
                scale=r["scale"],
                bundle=r["bundle"],
                role=r["role"],
                repeat=r["repeat"],
                status=r["status"],
                http=m.get("http"),
                exception=m.get("failure"),
                reason=m.get("incomplete_reason"),
                elapsed_s=m["elapsed_s"],
                output_tokens=m.get("output_tokens"),
                outcomes=[v["strategy"] for v in impacts],
                keys=[v["key"] for v in impacts],
            )
        )
    if {k for row in errors for k in row["keys"]} != {r["key"] for r in missing}:
        raise ValueError("Unattributed missing outcome")
    return errors


def line_offsets(b, path):
    lines = b.files[path]
    start = b.manifest["artifacts"][path][0] + count(render(path, lines).split("\n", 1)[0] + "\n")
    for number, line in enumerate(lines, 1):
        end = start + count(f"{number}: {line}\n")
        yield number, start, end
        start = end


def exposure(b, baseline):
    trace = {}
    text, visible = retrieve(b, trace=trace)
    docs, order = trace["docs"], trace["order"]
    study = b.truth["study"]
    controls = not b.truth["evidence"]
    if controls:
        baseline.setdefault(study, ((len(docs), trace["df"]), trace["avg"]))
        ref, avg = baseline[study]
        fixed_idf = rank_scores(docs, reference=ref)[0]
        fixed_avg = rank_scores(docs, mean_length=avg)[0]
    targets = {(p, n) for p, a, z in b.truth["evidence"] + b.truth["anchors"] for n in range(a, z + 1)}
    if study == 0:
        targets.update({("runs/accuracy.json", 1), ("runs/accuracy.json", 2)})
    if controls:
        targets = {
            (p, n)
            for p in (C, D, W, P, Q, "runs/release.log", "runs/journal.json", G, F, S)
            for n in range(1, len(b.files[p]) + 1)
        }
    pieces = {(p, n): (rank, size) for rank, p, a, z, size in trace["pieces"] for n in range(a, z + 1)}
    if pieces.keys() != visible or count(text) != trace["used"]:
        raise ValueError("Retrieval trace mismatch")
    offsets = b.manifest["artifacts"]
    intervals = [(offsets[p][0], offsets[p][0] + count(render(p, b.files[p]))) for p in core(study)]
    prototype = [
        all(idx * 850 >= end or idx * 850 + 1000 <= start for start, end in intervals) for idx in order
    ]
    lines = {}
    for path in sorted({p for p, _ in targets}):
        for n, lo, hi in line_offsets(b, path):
            if (path, n) not in targets:
                continue
            chunks = []
            for rank, idx in enumerate(order, 1):
                start = trace["starts"][idx]
                if not start <= lo < hi <= start + 1000:
                    continue
                item = dict(
                    rank=rank,
                    index=idx,
                    offset=lo - start,
                    score=trace["scores"][idx],
                    bm25=trace["bm25"][idx],
                    cosine=trace["cosine"][idx],
                    prototype_only_ahead=sum(prototype[: rank - 1]),
                    words=docs[idx].total(),
                    query_tf={w: docs[idx][w] for w in terms(QUERY) if docs[idx][w]},
                )
                if controls:
                    item.update(
                        rank_fixed_idf=fixed_idf.index(idx) + 1, rank_fixed_avg=fixed_avg.index(idx) + 1
                    )
                chunks.append(item)
            lines[f"{path}:{n}"] = dict(
                start=lo,
                end=hi,
                chunks=chunks,
                visible=(path, n) in visible,
                piece_end=pieces.get((path, n), (None, None))[1],
            )
    record = dict(
        bundle=b.truth["id"],
        study=study,
        scale=b.manifest["target"],
        category=b.truth["category"],
        n_chunks=len(docs),
        mean_words=trace["avg"],
        query_df={w: trace["df"][w] for w in terms(QUERY)},
        evidence=[f"{p}:{a}" for p, a, _ in b.truth["evidence"]],
        lines=lines,
        **replay_info(b, text, trace["pieces"]),
        **{k: trace[k] for k in ("cut_rank", "used", "rejected_total", "first_excluded")},
    )
    return record, visible


def span_reason(s, b):
    """Explain rejected spans on qualifying paths; never credit a nearby quote."""
    lines = b.files.get(s.path, [])
    if not (1 <= s.start <= s.end <= len(lines) and s.end - s.start <= 2):
        return "invalid bounds"
    tokens = s.excerpt.split()
    if tokens and any(
        " ".join(lines[a : a + k]).split() == tokens for a in range(len(lines)) for k in (1, 2, 3)
    ):
        return "different range"
    return "altered or partial"


def single_miss(r, b):
    reasons = []
    for c in Audit.model_validate(r["output"]).candidates:
        if c.category != b.truth["category"]:
            continue
        for s in c.spans():
            if targets_anchor(s, b.truth):
                reasons.append(dict(span=s.model_dump(), reason=span_reason(s, b)))
    labels = sorted({x["reason"] for x in reasons}) or [
        "no anchor" if r["grade"]["binary_hit"] else "class miss"
    ]
    return dict(
        study=r["study"],
        scale=r["scale"],
        repeat=r["repeat"],
        category=r["category"],
        bundle=r["bundle"],
        reasons=labels,
        spans=reasons,
    )


def match(a, b):
    x, y = a.primary, b.primary
    same = x.path == y.path
    label = a.category == b.category
    return dict(
        same_class=label,
        artifact=same,
        within20=same and max(x.start, y.start) <= min(x.end, y.end) + 20,
        exact=same and (x.start, x.end) == (y.start, y.end),
        exact_key=key(a) == key(b),
    )


def overlap(reviews):
    totals = {}
    for a, b in combinations(ROLES, 2):
        if a not in reviews or b not in reviews:
            continue
        pairs = [match(x, y) for x, y in product(reviews[a].candidates, reviews[b].candidates)]
        totals[a + "/" + b] = Counter(
            n=1,
            both_flag=int(bool(pairs)),
            **{
                k: int(any(pair[k] for pair in pairs))
                for k in ("same_class", "artifact", "within20", "exact", "exact_key")
            },
        )
    return totals


def witnesses(candidate, reviews, files):
    """Number of DISTINCT roles meeting each criterion for a judge candidate."""
    result = Counter()
    for review in reviews.values():
        found = set()
        for c in review.candidates:
            found.update(k for k, ok in match(candidate, c).items() if ok)
            if key(c) == key(candidate) and valid(c.primary, files):
                found.add("exact_primary_text")
                if all(valid(s, files) for s in c.spans()):
                    found.add("all_text")
        result.update(sorted(found))
    return result


SUPPORT_STEPS = ("same_class", "artifact", "exact_key", "exact_primary_text", "all_text")


def judge_counts(judged, truth):
    counts = Counter()
    for row in judged:
        actual = truth[row["bundle"]]["category"]
        if actual == "clean_control":
            counts["clean"] += 1
        elif row["primary"][0] == actual:
            counts["correct"] += 1
        else:
            counts["wrong"] += 1
        passed = [row["matches"].get(k, 0) >= 2 for k in SUPPORT_STEPS]
        counts.update(k for k, ok in zip(SUPPORT_STEPS, passed, strict=True) if ok)
        counts["class_and_file"] += passed[0] and passed[1]
        counts["file_without_class"] += passed[1] and not passed[0]
        if (
            (passed[2] and not all(passed[:2]))
            or (passed[3] and not passed[2])
            or (passed[4] and not passed[3])
        ):
            raise AssertionError(f"Non-nested exact support at {row['bundle']} repeat {row['repeat']}")
    return dict(
        n=len(judged),
        **{
            k: counts[k]
            for k in (
                *SUPPORT_STEPS,
                "correct",
                "clean",
                "wrong",
                "class_and_file",
                "file_without_class",
            )
        },
    )


def outcomes(rows):
    totals = defaultdict(Counter)
    for r in rows:
        if r.get("strategy") not in ("retrieval", "single") or r["status"] != "ok":
            continue
        totals[r["strategy"], r["scale"], r["study"]].update(
            n=1,
            t1=int(r["grade"]["binary_hit"]),
            t2=int(r["grade"]["localized"]),
            alarms=int(r["grade"]["false_alarm"]),
        )
    return totals


def summarize_specialists(rows):
    totals = defaultdict(Counter)
    for r in rows:
        if r.get("role") not in ROLES or r["status"] != "ok" or r["category"] == "clean_control":
            continue
        for subset in ("all", r["category"], str(r["study"])):
            cell = totals[r["role"], subset]
            cell["n"] += 1
            cell["misses"] += int(not r["grade"]["binary_hit"])
            if not r["grade"]["binary_hit"]:
                cell[r["output"]["verdict"]] += 1
    return {role: {k: v for (name, k), v in totals.items() if name == role} for role in ROLES}


def analyze(rows):
    raw = {
        (r["bundle"], r["repeat"], r["role"]): r
        for r in rows
        if r["status"] == "ok" and r.get("model") == SAVANT
    }
    results = {
        (r["bundle"], r["repeat"], r["strategy"]): r
        for r in rows
        if "strategy" in r and r["status"] == "ok"
    }
    auc, brier = calibration_audit(results)
    partition = []
    joint_support = 0
    counts = outcomes(rows)
    pair_counts = defaultdict(Counter)
    judged, missing_paths, misses, exposures = [], [], [], []
    citation_totals = Counter()
    baseline, truth, cases = {}, {}, {}
    links, errors, replay = [], [], []
    for scale, study in product(SCALES, range(8)):
        b = publication_bundle(study, scale)
        bid = b.truth["id"]
        truth[bid] = b.truth
        trace, visible = exposure(b, baseline)
        trace["outcomes"] = {name: counts[name, scale, study] for name in ("single", "retrieval")}
        exposures.append(trace)
        for repeat in (1, 2, 3):
            outputs = {
                role: Audit.model_validate(r["output"])
                for role in (*ROLES, "consensus", "single", "retrieval")
                if (r := raw.get((bid, repeat, role)))
            }
            for name, output in outputs.items():
                if raw[bid, repeat, name]["digest"] != b.manifest["digest"]:
                    raise ValueError("Record mismatch")
                for c in output.candidates:
                    for s in c.spans():
                        citation_totals[name] += 1
                        if s.path not in b.files:
                            missing_paths.append(
                                dict(
                                    role=name,
                                    bundle=bid,
                                    study=study,
                                    scale=scale,
                                    repeat=repeat,
                                    path=s.path,
                                )
                            )
            if "retrieval" in outputs:
                replay.append(
                    replay_check(
                        trace,
                        results[bid, repeat, "retrieval"],
                        raw[bid, repeat, "retrieval"],
                        visible,
                        b,
                    )
                )
            for name in STRATEGIES:
                if row := results.get((bid, repeat, name)):
                    if b.truth["evidence"] and name in ("single", "consensus"):
                        partition.append(checked_run(row, b))
                    audit_run(row, b, visible, links, errors)
            reviews = {role: outputs[role] for role in ROLES if role in outputs}
            for pair, cells in overlap(reviews).items():
                for scope in ("all", "positive" if study < 6 else "clean"):
                    pair_counts[scope + "/" + pair].update(cells)
            if "consensus" in outputs:
                judge = outputs["consensus"]
                source = results[bid, repeat, "consensus"]
                if (
                    len(reviews) != 3
                    or support(judge, reviews, b.files) != source["support"]
                    or source["output"] != judge.model_dump()
                ):
                    raise ValueError("Judge provenance mismatch")
                for c, record in zip(judge.candidates, source["support"], strict=True):
                    # A stricter diagnostic than intersecting two separate >=2-role counts.
                    joint_support += (
                        sum(
                            any(key(other)[:2] == key(c)[:2] for other in review.candidates)
                            for review in reviews.values()
                        )
                        >= 2
                    )
                    judged.append(
                        dict(
                            bundle=bid,
                            repeat=repeat,
                            primary=key(c),
                            matches=witnesses(c, reviews, b.files),
                            verified=record,
                        )
                    )
            single = results.get((bid, repeat, "single"))
            if single and study < 6 and not single["grade"]["localized"]:
                misses.append(single_miss(single, b))
            case = {(512000, 6, 1): "alarm", (2000000, 5, 1): "rescue", (128000, 2, 1): "chain"}.get(
                (scale, study, repeat)
            )
            if case:
                strategies = {
                    "alarm": ("retrieval", "rag_snap", "single", "consensus"),
                    "rescue": ("single", "consensus"),
                    "chain": ("single",),
                }[case]
                chosen = {name: results[bid, repeat, name] for name in strategies}
                cases[case] = dict(
                    bundle=bid,
                    study=study,
                    scale=scale,
                    repeat=repeat,
                    source={path: b.files[path] for path in core(study)},
                    records={
                        name: {k: r[k] for k in ("key", "output", "grade", "scores") if k in r}
                        for name, r in chosen.items()
                    },
                )
                if case == "alarm":
                    state = decision(b, outputs["retrieval"].candidates[0])[0]["state"]
                    if (
                        (C, 2) in visible
                        or C in state["records"]
                        or chosen["rag_snap"]["scores"][0] <= 0.9
                    ):
                        raise ValueError("Alarm case no longer supported")
                    cases[case]["snap_context"] = state["records"]
    metrics = gate_metrics(
        pt
        for source in ("single", "consensus")
        for pt in gate_points(
            [r for r in results.values() if r["strategy"] == source],
            [r for r in results.values() if r.get("source") == source],
        )
    )
    return dict(
        exposure=exposures,
        revision=summarize_revision(rows, results, links, errors, replay, auc),
        audit=dict(
            brier=brier,
            t2=failure_counts(partition),
            judge=dict(**judge_counts(judged, truth), joint_support=joint_support),
        ),
        single_misses=misses,
        specialists=summarize_specialists(rows),
        pairs=pair_counts,
        judge=judged,
        errors=failed_calls(rows),
        cases=cases,
        cited_spans=citation_totals,
        absent_paths=missing_paths,
        full_context={
            target: {
                scorer: {
                    k: metrics[target][scorer][k]
                    for k in ("n", "positives", "ece", "brier", "roc_auc", "pr_auc")
                }
                for scorer in ("source", "snap")
            }
            for target in ("defect_true", "tier2_localized_anchor")
        },
    ), truth
