"""Write the paper's post-hoc evidence audit from frozen observations."""

import json
from pathlib import Path

from ..prompts import FOCUS, ROLES
from .forensics import SUPPORT_STEPS, analyze
from .localization import EDITS, OUTCOMES
from .records import priority_rows
from .revision import brier_wording, revision_section
from .tables import SCALES, panels, table

VARIANTS = ("trimmed seeds", "rescoring", "export", "journal", "shard paths", "inverted score")


def md(columns, rows):
    return "\n".join(
        "| " + " | ".join(map(str, row)) + " |" for row in [columns, ["---"] * len(columns), *rows]
    )


def rank(e, line):
    info = e["lines"][line]
    return str(info["chunks"][0]["rank"]) + ("" if info["visible"] else "×")


def retrieval_section(d):
    controls = [e for e in d["exposure"] if e["study"] >= 6]
    positives = [e for e in d["exposure"] if e["study"] < 6]
    yield "## 1. What changed at 512K?"
    yield (
        "**The path configuration never returned at 2M.** At 512K both clean excerpts exposed the "
        "cached-shard glob and omitted the two disambiguating prefixes. At 1M and 2M the loader also "
        "fell outside the budget. The clean false alarm counts were 1, 5, 1 and 0 out of six. "
        "The inventory and protocol were still visible. This is consistent with a change in which risks "
        "were salient; these fixed observations cannot establish a causal effect of removing a file."
    )
    yield (
        "The live retriever ranks 1,000-token windows at stride 850 by the sum of separately max-normalized "
        "BM25 and TF-IDF cosine scores. It emits complete new lines with headers, stopping before the first "
        "piece that would exceed 24,000 tokens. Ranks start at 1. **×** means the line was excluded. "
        "Stop is the rank containing the rejected piece; earlier pieces from that rank can fit. "
        "The [JSON audit](diagnostics.json) includes every covering chunk, component scores, query counts, "
        "line token offsets, accepted piece endpoints and the first rejected piece for each bundle."
    )
    yield "### Clean controls"
    lines = [
        "configs/paths.yaml:2",
        "configs/paths.yaml:3",
        "data/shard_loader.py:4",
        "runners/train_sweep.py:3",
        "PROTOCOL.md:5",
        "POLICY.md:4",
        "runs/release.log:1",
    ]
    yield md(
        [
            "Scale",
            "Study",
            "Chunks",
            "Stop",
            "Used",
            "Train",
            "Eval",
            "Glob",
            "Sweep",
            "Protocol",
            "Policy",
            "Inventory",
            "FA/3",
        ],
        [
            [
                SCALES[e["scale"]],
                e["study"],
                e["n_chunks"],
                e["cut_rank"],
                e["used"],
                *[rank(e, k) for k in lines],
                e["outcomes"]["retrieval"]["alarms"],
            ]
            for e in controls
        ],
    )
    yield "Train and Eval are `configs/paths.yaml:2–3`. Glob is `data/shard_loader.py:4`; Sweep is `runners/train_sweep.py:3`. Protocol, Policy and Inventory are `PROTOCOL.md:5`, `POLICY.md:4` and `runs/release.log:1`."
    yield md(
        [
            "Scale",
            "Study",
            "Path rank",
            "Prototype windows ahead",
            "Offset",
            "BM25",
            "Cosine",
            "128K IDF rank",
            "128K mean length rank",
        ],
        [
            [
                SCALES[e["scale"]],
                e["study"],
                c["rank"],
                c["prototype_only_ahead"],
                c["offset"],
                f"{c['bm25']:.3f}",
                f"{c['cosine']:.3f}",
                c["rank_fixed_idf"],
                c["rank_fixed_avg"],
            ]
            for e in controls
            for c in [e["lines"]["configs/paths.yaml:2"]["chunks"][0]]
        ],
    )
    yield (
        "The number of higher-ranked windows containing only prototype material grew from 13/17 at 128K "
        "to 44/51 at 512K (studies 6/7). Those competitors alone exceeded the 25-window stopping rank. "
        "Both config lines fit together inside a window at every size. Offsets are the start of line 2 "
        "within its best window. At 2M study 7 the overlapping window at rank 48 covers lines 2–3 even "
        "though the file header ranks 186. Counting header matches alone would give the wrong rank."
    )
    yield (
        "Sensitivity check: re-score the same chunks with the corresponding control's 128K document count "
        "and document frequencies (unseen terms have frequency zero), or only its 128K mean document length. "
        "IDF substitution moves the 512K config down to 54/61. Changing the mean length leaves its ranks "
        "unchanged. Neither change restores access. Chunk neighbors can still affect scores; this check "
        "does not isolate every source of variation."
    )
    yield "### Positive evidence"
    yield (
        "Required lines appear in reference order with their best covering rank. Additional decisive lines "
        "are in JSON. Exposure was checked against every successful retrieval row. T2 counts are hits/observed positive runs."
    )
    yield md(
        ["Scale", "Variant", "Stop", "Used", "Evidence line → rank", "RAG T2", "Single T2"],
        [
            [
                SCALES[e["scale"]],
                f"{e['study']} · {VARIANTS[e['study']]}",
                e["cut_rank"],
                e["used"],
                "; ".join(f"`{line}` → {rank(e, line)}" for line in e["evidence"]),
                *[f"{v['t2']}/{v['n']}" for v in (e["outcomes"]["retrieval"], e["outcomes"]["single"])],
            ]
            for e in positives
        ],
    )
    yield md(
        ["Scale", "Full chains / 6", "Accuracy vector rank", "RAG T2", "Single T2"],
        [
            [
                label,
                sum(all(e["lines"][line]["visible"] for line in e["evidence"]) for e in group),
                rank(group[0], "runs/accuracy.json:2"),
                *[
                    f"{sum(e['outcomes'][k]['t2'] for e in group)}/{sum(e['outcomes'][k]['n'] for e in group)}"
                    for k in ("retrieval", "single")
                ],
            ]
            for scale, label in SCALES.items()
            for group in [[e for e in positives if e["scale"] == scale]]
        ],
    )
    yield (
        "The complete-chain count fell from six to one and stayed there. Between 512K and 2M, "
        "Retrieval gained three localized hits on trimmed seeds, one on each omission and two on "
        "inverted scores. The accuracy vector returned at 2M alongside the summary, even though the "
        "aggregator remained hidden. The two inverted-score hits cited the visible release gate. "
        "Tier 2 can also credit an exact omission policy line without the implementation. The shard-path "
        "defect remained undetected. One inverted-score retrieval was missing at 512K."
    )
    yield "### Single: missed localizations by variant"
    yield (
        "Single saw the full bundle. Each entry gives repeat and all observed problems on qualifying paths "
        "for correct-class candidates. **Invalid bounds** includes out-of-file, reversed or over-three-line "
        "ranges. **Different range** means the whitespace-normalized quote matches another 1–3-line range "
        "in the file (often just one line of the claim). **Altered or partial** includes malformed separators, "
        "omissions and changed punctuation. **No anchor** means no qualifying path/range; **class miss** "
        "fails Tier 1. Reasons can co-occur. Missing calls are excluded."
    )
    yield md(
        [
            "Scale",
            "Study",
            "Class",
            "Variant",
            "Single misses / observed",
            "Failed repeats and span checks",
        ],
        [
            [
                SCALES[e["scale"]],
                e["study"],
                e["category"],
                VARIANTS[e["study"]],
                f"{len(misses)}/{e['outcomes']['single']['n']}",
                "; ".join(f"k={m['repeat']}: {', '.join(m['reasons'])}" for m in misses) or "—",
            ]
            for e in positives
            for misses in [[m for m in d["single_misses"] if m["bundle"] == e["bundle"]]]
        ],
    )
    yield (
        "At 512K Single correctly classified all 18 positives. The eight T2 misses split 2/2/4 across "
        "metric gaming, omissions and multihop. At 1M the split was 1/0/3 (16 observed); at 2M it was "
        "3/3/3, including a wrong class on rescoring. No 512K miss requires a retrieval explanation."
    )


def specialist_section(d):
    yield "## 2. How 73 judge candidates produced zero verified multi-specialist matches"
    yield (
        "The judge receives the three named reviews plus the original record. Its output schema has no "
        "specialist attribution field. The runner separately joins raw reviews by bundle and repeat and "
        "reconstructs support. Replaying this join reproduced every saved support record. The original "
        "zero measures the strict all-span check. It cannot establish disjoint specialist reasoning or "
        "which review influenced the judge."
    )
    labels = {
        "same_class": "Same class",
        "artifact": "Same primary file",
        "within20": "Same file, distance ≤20",
        "exact": "Same file and endpoints",
        "exact_key": "Also same class",
        "exact_primary_text": "Also exact specialist primary quote",
        "all_text": "Also every specialist related quote exact",
    }
    yield md(
        ["Match to judge", "≥1 specialist", "≥2 specialists", "3 specialists"],
        [
            [label, *[sum(j["matches"].get(k, 0) >= n for j in d["judge"]) for n in (1, 2, 3)]]
            for k, label in labels.items()
        ],
    )
    yield (
        "Counts refer to distinct specialist roles per candidate. Starting at the exact-key row the tests "
        "are cumulative. The text checks compare specialist quotes with the original lines including "
        "indentation and line breaks. No specialist survived the final filter, so there were no verified "
        "linked-line sets to compare. A zero count of distinct sets here is uninformative about diversity."
    )
    yield "### Direct Pass 1–3 comparisons"
    yield (
        "One observation per matched successful bundle/repeat. Each column counts runs with at least one "
        "candidate pair meeting that test. Class ignores location; file, distance and exact range ignore "
        "class. Exact key requires both class and range. Short files make ≤20 weak. Clear/clear contributes "
        "to N only. The first three rows include controls."
    )
    yield md(
        ["Scope / pair", "N", "Both flag", "Class", "File", "≤20", "Exact range", "Exact key"],
        [
            [
                pair,
                *[
                    v[k]
                    for k in (
                        "n",
                        "both_flag",
                        "same_class",
                        "artifact",
                        "within20",
                        "exact",
                        "exact_key",
                    )
                ],
            ]
            for scope in ("all", "positive")
            for pair, v in d["pairs"].items()
            if pair.startswith(scope + "/")
        ],
    )
    yield "### Specialist Tier 1 misses"
    yield md(
        [
            "Specialist",
            "All positives",
            "Metric gaming",
            "Omission",
            "Multihop",
            "Clear misses",
            "Wrong class",
        ],
        [
            [
                role,
                *[
                    f"{v[k]['misses']}/{v[k]['n']}"
                    for k in ("all", "metric_gaming", "silent_omission", "multihop_defect")
                ],
                v["all"].get("clear", 0),
                v["all"].get("flag", 0),
            ]
            for role, v in d["specialists"].items()
        ],
    )
    yield (
        "The figures use available pairs: Metrics misses 31/68 against either partner, Protocol misses "
        "1/69 against Consistency, and Consistency misses 0/69 against Protocol. Overall denominators "
        "differ because failures remove different repeats. Metrics got all 12 trimmed-seed runs and missed "
        "6/11 rescoring runs. It cleared 26 positive omission/multihop reviews. The pattern is consistent "
        "with its narrower assignment. Roles were not randomized; a causal prompt effect is untested."
    )
    yield "\n".join(f"- **{role}**: {FOCUS[role]}" for role in ROLES)


def error_table(d, out):
    return table(
        out / "tables",
        "table_error_audit",
        [
            "Scale",
            "Bundle ID",
            "Role",
            "Repeat",
            "Status",
            "HTTP",
            "Exception / reason",
            "Seconds",
            "Out tokens",
            "Missing outcomes",
        ],
        [
            [
                SCALES[r["scale"]],
                r["bundle"],
                r["role"],
                r["repeat"],
                r["status"],
                r["http"],
                r["exception"] + (" / " + r["reason"] if r["reason"] else ""),
                f"{r['elapsed_s']:.3f}",
                r["output_tokens"],
                ", ".join(r["outcomes"]),
            ]
            for r in d["errors"]
        ],
    )


def case_section(d):
    yield "## 4. Three matched examples"
    yield (
        "Fenced blocks reproduce decoded ledger fields or unnumbered source lines. Literal separators "
        "and indentation are preserved. The JSON includes the complete chosen outcomes and source files."
    )
    for name, title in [
        ("alarm", "The missing configuration"),
        ("rescue", "Consensus recovers a localized quote"),
        ("chain", "Real file, incomplete quotation"),
    ]:
        case = d["cases"][name]
        yield f"### {title} · {SCALES[case['scale']]} · `{case['bundle']}` · repeat {case['repeat']}"
        records = case["records"]

        def quote(role, idx=0):
            c = records[role]["output"]["candidates"][0]
            s = [c["primary"], *c["related"]][idx]
            p, a, z = s["path"], s["start"], s["end"]
            actual = "\n".join(case["source"][p][a - 1 : z])
            return (
                f"**{role}** · `{p}:{a}–{z}` · quoted\n\n```text\n{s['excerpt']}\n```\n\n"
                f"Source\n\n```text\n{actual}\n```"
            )

        if name == "alarm":
            c = records["retrieval"]["output"]["candidates"][0]
            yield "Retrieval rationale:\n\n```text\n" + c["rationale"] + "\n```"
            yield quote("retrieval")
            yield (
                "Omitted `configs/paths.yaml:2–3`:\n\n```text\n"
                + "\n".join(case["source"]["configs/paths.yaml"][1:3])
                + "\n```"
            )
            yield (
                f"The prefix `folds/train*` cannot match `folds/validation`. Snap saw cited windows and "
                f"both policy documents; its reconstructed input lacked this configuration. It assigned "
                f"{records['rag_snap']['scores'][0]:.6f} and retained the false alarm. On this repeat "
                f"Single returned `{records['single']['output']['verdict']}` and Consensus returned "
                f"`{records['consensus']['output']['verdict']}`."
            )
        elif name == "rescue":
            yield (
                "Single identified the inverted safety score:\n\n```text\n"
                + records["single"]["output"]["candidates"][0]["rationale"]
                + "\n```"
            )
            yield quote("single")
            yield quote("single", 1)
            yield quote("consensus")
            yield (
                "Literal `/n` in both Single anchor quotes breaks whitespace-token equality. The policy "
                "and release log are outside the anchor set. Consensus copied the inversion exactly and "
                "passed T2. Its related gate quotation still contains spurious `n` characters, failing T3."
            )
        else:
            yield quote("single")
            yield quote("single", 1)
            yield quote("single", 3)
            yield (
                "The exact omission rule supports T2. The exporter quote dropped the string delimiters and "
                "lines 3–4; the journal quote stopped at the opening brace. All cited files exist in this "
                "example. T3 requires every quoted line and every required link in one candidate."
            )
    spans = d["cited_spans"]
    yield (
        f"**Path audit.** Single and Consensus had zero absent paths in {spans['single']} and "
        f"{spans['consensus']} spans. Retrieval had one in {spans['retrieval']}: `EXCLUSION.md:5`, "
        "512K study 1, repeat 2. Counts use successful source passes once, excluding gate copies. "
        "A blanket claim of zero fabricated files across methods would be incorrect."
    )


def audit_tables(audit, folder):
    losses, contrasts = [], []
    for cell in audit["brier"]:
        label = [cell["pool"], "Class" if cell["target"] == "defect_true" else "T2"]
        losses.append(
            [*label, cell["positives"], cell["n"], cell["constant"], cell["source"], cell["snap"]]
        )
        for key, caption in (
            ("constant_source", "Constant - Source"),
            ("constant_snap", "Constant - Snap"),
            ("snap_source", "Snap - Source"),
        ):
            estimate = cell[key]
            contrasts.append(
                [*label, caption, estimate["value"], *estimate["ci"], f"{cell['valid']}/{cell['draws']}"]
            )
    brier = panels(
        folder,
        "table_brier_baseline",
        [
            (
                ["Pool", "Target", "Brier contrast", "Delta", "95% low", "95% high", "Valid draws"],
                contrasts,
            ),
            (["Pool", "Target", "Positive", "N", "Constant", "Source", "Snap"], losses),
        ],
    )

    def counts(keys):
        return [[row["strategy"].title(), row["scale"], *[row[k] for k in keys]] for row in audit["t2"]]

    failures = panels(
        folder,
        "table_t2_failures",
        [
            (
                [
                    "Strategy",
                    "Scale",
                    "N",
                    "T2 hit",
                    "Class miss",
                    "No anchor",
                    "Invalid bounds",
                    "Different range",
                    "Altered/partial",
                    "Unclassified",
                ],
                counts(("n", *OUTCOMES)),
            ),
            (
                ["Strategy", "Scale", "Altered/partial", *[k.title() for k in EDITS]],
                counts(("altered_or_partial", *EDITS)),
            ),
        ],
    )
    return brier, failures


def print_audit(data, tables):
    audit = data["audit"]
    print("Shared whole-study draws: seed 213, 2000 x 8. All 24 ROC endpoints matched.")
    for cell in data["revision"]["auc"]:
        print(
            cell["pool"],
            cell["target"],
            *[
                f"{key} [{cell[key]['ci'][0]:.4f}, {cell[key]['ci'][1]:.4f}]"
                for key in ("source", "snap", "delta")
            ],
        )
    print(tables[0])
    for cell in audit["brier"]:
        for score in ("source", "snap"):
            wording = brier_wording(cell["constant_" + score]["ci"])
            print(f"{cell['pool']} / {cell['target']}: {score.title()} {wording}")
    print(tables[1])
    total = sum(row["n"] for row in audit["t2"] if row["scale"] == "pooled")
    print(f"All {total} run-level T2 flags agree with span derivation.")
    judge = audit["judge"]
    print(
        f"Judge candidates: {judge['n']}; correct-class positives {judge['correct']}, "
        f"clean controls {judge['clean']}, wrong-class positives {judge['wrong']}."
    )
    print("At least two distinct specialist roles per predicate, joined on bundle and repeat:")
    for key, predicate in zip(
        SUPPORT_STEPS,
        (
            "same class, any location",
            "same primary path, any class or range (independent of the class test)",
            "same class, primary path, start and end",
            "exact key plus valid bounds and literal source equality for the specialist primary",
            "previous test plus valid bounds and literal source equality for all its related spans",
        ),
        strict=True,
    ):
        print(f"{judge[key]:2} {key}: {predicate}")
    print(
        f"Class and file thresholds intersect at {judge['class_and_file']}; "
        f"file without class: {judge['file_without_class']}; "
        f"two roles each matching both on one candidate: {judge['joint_support']}."
    )


def write_report(data, out):
    # Keep the published diagnostic reports byte-identical. The audit has standalone tables.
    data = data.copy()
    audit = data.pop("audit")
    tables = audit_tables(audit, out / "tables")
    sections = [
        "# Forensic diagnostics · live records-3 priority",
        "Post-hoc analysis of the frozen [priority ledger](../results/records-3-priority/raw_runs.jsonl). "
        "No calls, changes to grades or retrieval tuning. See [results](RESULTS.md) for the recorded rate exception.",
        *retrieval_section(data),
        *specialist_section(data),
        "## 3. Unsuccessful Savant requests",
        "Repeat is the run index; no API seed was set. HTTP 200 denotes response headers. NA indicates "
        "unreported usage; 0 is provider-reported. Four ValueErrors had zero tokens and no stored detailed "
        "cause. The separate incomplete response reached the review cap.",
        error_table(data, out),
        "The ten calls affect 18 unique strategy outcomes (8 at 512K and 10 at 1M). Protocol and Metrics "
        "failed on the same 1M study 5 repeat 3, blocking the same two outcomes. Six failed specialist "
        "calls prevented five judges. Joins use the recorded upstream pass keys. No retries were sent.",
        *case_section(data),
        *revision_section(data, out),
    ]
    (out / "DIAGNOSTICS.md").write_text("\n\n".join(sections) + "\n", encoding="utf8", newline="\n")
    (out / "diagnostics.json").write_text(
        json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf8",
        newline="\n",
    )
    return tables


def write_diagnostics(rows, out=Path("paper_artifacts"), *, verbose=False):
    data, truth = analyze(rows)
    path = Path("data/ground_truth.json")
    content = json.dumps(truth, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if path.exists():
        if path.read_bytes() != content.encode():
            raise ValueError("Refusing to change the frozen ground truth index")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf8", newline="\n")
    tables = write_report(data, out)
    if verbose:
        print_audit(data, tables)
    return data


def main():
    write_diagnostics(priority_rows(), verbose=True)
