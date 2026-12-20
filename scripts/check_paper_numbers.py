"""Check manuscript sources against the frozen priority reports, without rebuilding them."""

from collections import Counter
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
PAPER = ROOT / "paper"
ART = ROOT / "paper_artifacts"
RUN = ROOT / "results/records-3-priority"
FILES = ("main.tex", "alignment_forum_post.md", "spar_statement.md")
BANNED = re.compile(r"TODO|TBD|MOCK|simulated|(?<!\d)0\.84", re.I)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_links(tex, post):
    # Follow the actual search paths instead of accepting a basename found elsewhere.
    require(r"\def\input@path{{../}}" in tex, "Missing parent directory for paper/ builds")
    paths = re.search(r"\\graphicspath\{((?:\{[^}]*\})+)\}", tex)
    require(paths, "Missing graphicspath")
    graphics = re.findall(r"\{([^}]*)\}", paths[1])
    for command, dirs, expected, count in (
        ("input", ["", "../"], set((ART / "tables").glob("*.tex")), 18),
        ("includegraphics", graphics, set((ART / "figures").glob("*.pdf")), 4),
    ):
        require(len(expected) == count, f"Expected {count} {command} targets")
        pattern = rf"\\{command}\b\*?\s*(?:\[[^]]*\]\s*)?\{{([^{{}}]+)\}}"
        names = re.findall(pattern, tex)
        require(len(names) == len(re.findall(rf"\\{command}\b(?!@)", tex)), f"Unparsed {command}")
        for base in (ROOT, PAPER):
            found = []
            for name in names:
                candidates = [(base / prefix / name).resolve() for prefix in dirs]
                path = next((f for f in candidates if f.is_file()), None)
                require(path, f"{command} target missing from {base.name}: {name}")
                found.append(path)
            require(Counter(found) == Counter(expected), f"Unexpected or missing {command} targets")
    images = re.findall(r"!\[[^]]*\]\(([^)]+)\)", post)
    require(len(images) == post.count("![") == 4, "Expected four inline forum figures")
    for name in images:
        require((PAPER / name).is_file(), f"Missing forum image: {name}")
    require({(PAPER / n).resolve() for n in images} == set((ART / "figures").glob("*.png")), "PNG set")
    bib = (PAPER / "references.bib").read_text(encoding="utf8")
    for key in re.findall(r"\\cite[pt]?\{([^}]+)\}", tex):
        require("{" + key + "," in bib, f"Missing citation: {key}")


def full_context(gates, scorer):
    """Merge tied ROC knots and ECE bins. The historical JSON has no pre-pooled Full row."""
    counts = Counter()
    bins = Counter()
    for name in ("single", "consensus"):
        cell = gates[name]["defect_true"][scorer]
        pos = cell["positives"]
        neg = cell["n"] - pos
        previous = (0, 0)
        for point in cell["curve"][1:]:
            now = (round(point["tpr"] * pos), round(point["fpr"] * neg))
            for i in range(2):
                counts[point["threshold"], i] += now[i] - previous[i]
            previous = now
        require(previous == (pos, neg), "Truncated ROC curve")
        for row in cell["bins"]:
            bins[row["bin"]] += row["n"] * (row["rate"] - row["score"])
    wins = positives = negatives = 0
    for score in sorted({s for s, _ in counts}):
        p, n = counts[score, 0], counts[score, 1]
        wins += p * (negatives + n / 2)
        positives += p
        negatives += n
    total = positives + negatives
    return total, wins / (positives * negatives), sum(map(abs, bins.values())) / total


def locked_values(m, audit):
    strategies, gates = m["strategies"], m["gates"]
    require(audit["mode"] == "live" and audit["passed"] is False, "Strict audit must still fail")
    (violation,) = audit["rolling_minute_violations"]
    require([violation] == m["rolling_minute_violations"] and violation["scale"] == 128000, "Rate audit")
    observed = sum(s["observed"] for s in strategies.values())
    missing = sum(s["missing"] for s in strategies.values())
    require((observed, missing) == (audit["strategy_rows"], audit["missing_results"]), "Coverage")
    retained = sum(g["retained"] for g in gates.values())
    pooled = m["pooled_gate"]["defect_true"]
    require(pooled["source"]["n"] == pooled["snap"]["n"] == audit["decisions"], "Candidate total")
    locks = {
        "558/576": f"{observed}/{observed + missing}",
        "216/218": f"{retained}/{audit['decisions']}",
        "524,288": f"{violation['value']:,}",
        "59.998626": f"{violation['span_s']:.6f}",
        "500,000": f"{violation['limit']:,}",
        "99.27%": f"{m['telemetry']['post_warm_cache']:.2%}",
        "$9.90": f"${m['telemetry']['estimated_cost']:.2f}",
    }
    for scorer, roc, ece, full_roc, full_ece in (
        ("source", "0.9101", "0.0648", "0.9208", "0.0671"),
        ("snap", "0.6108", "0.1174", "0.6962", "0.0809"),
    ):
        total, auc, error = full_context(gates, scorer)
        require(total == 150, "Full-context pool")
        locks[roc] = f"{pooled[scorer]['roc_auc']:.4f}"
        locks[ece] = f"{pooled[scorer]['ece']:.4f}"
        locks[full_roc] = f"{auc:.4f}"
        locks[full_ece] = f"{error:.4f}"
    for name, rate, percent in (
        ("retrieval", "0.4930", "49.3%"),
        ("single", "0.6714", "67.1%"),
        ("consensus", "0.8060", "80.6%"),
    ):
        s = strategies[name]
        require(f"{s['localized']:.4f}" == rate and s["complete"] == 0, f"{name} detection")
        locks[percent] = f"{s['localized_tp'] / s['positive']:.1%}"
    for expected, actual in locks.items():
        require(expected == actual, f"Frozen value mismatch: {expected} vs {actual}")
    return set(locks)


def reported_numbers(m, audit, locks):
    """Allowed decimal, percent and fraction displays beyond the mandatory metrics."""
    s = m["strategies"]
    retrieval, single, consensus = (s[k] for k in ("retrieval", "single", "consensus"))
    numbers = {value.lstrip("$") for value in locks}
    numbers.update(
        {
            "1.3",
            "1.4",
            "0.5",
            "95%",
            "2,000",
            "1,000",
            "65,536",
            "1.0",
            "0.999311",
            "35/73",
            "5/73",
            "0/73",
            "0/339",
            "0/336",
            "1/238",
            f"0/{audit['strategy_rows']}",
            f"{(RUN / 'raw_runs.jsonl').stat().st_size / 1e6:.2f}",
            f"{audit['reservations']['usd']:.2f}",
            f"{single['usd']:.4f}",
            f"{consensus['usd']:.2f}",
            f"{consensus['usd'] / single['usd'] - 1:.0%}",
            f"{1 - consensus['telemetry']['median_visible'] / single['telemetry']['median_visible']:.0%}",
            f"{m['system_by_scale']['2000000']['post_warm_cache']:.2%}",
            f"{m['system_by_scale']['2000000']['input_tokens'] / 1e6:.1f}",
            f"{m['gates']['retrieval']['defect_true']['snap']['roc_auc']:.4f}",
            f"{single['binary_hit']:.1%}",
            f"{consensus['binary_hit']:.0%}",
        }
    )
    for scorer in ("source", "snap"):
        cell = m["pooled_gate"]["tier2_localized_anchor"][scorer]
        numbers.update(f"{cell[k]:.4f}" for k in ("roc_auc", "ece"))
    for strategy in (retrieval, single, consensus):
        numbers.add(f"{strategy['jaccard']:.3f}")
        for scale in ("128000", "2000000"):
            row = strategy["strata"]["scale"][scale]
            numbers.update(
                {
                    f"{row['localized_tp']}/{row['positive']}",
                    f"{row['tp']}/{row['positive']}",
                    f"{row['localized']:.1%}",
                }
            )
    for scale in ("512000", "2000000"):
        row = retrieval["strata"]["scale"][scale]
        numbers.add(f"{row['fp']}/{row['clean']}")
    for strategy in (single, consensus):
        numbers.add(f"{strategy['cost_tp']:.4f}")
        numbers.add(f"{strategy['telemetry']['median_visible']:.1f}")
        numbers.add(f"{abs(strategy['decay']['localized']['delta']) * 100:.1f}")
    decay = single["decay"]["localized"]
    numbers.update(f"{decay[k]:.4f}" for k in ("p", "mcnemar"))
    endpoints = [v["strata"]["scale"]["2000000"]["localized"] for v in (single, consensus)]
    numbers.add(f"{100 * (endpoints[1] - endpoints[0]):.1f}")
    for pair in ("retrieval/single", "retrieval/consensus", "single/consensus"):
        cell = m["contrasts"][pair]["localized"]
        numbers.add(f"{cell['delta'] * 100:.1f}")
        numbers.add(f"{cell['p']:.4f}".rstrip("0"))
    matched = m["contrasts"]["single/consensus"]["localized"]
    numbers.update(f"{abs(matched[k]) * 100:.1f}" for k in ("lo", "hi"))
    groups = m["error_panels"]["tier2_localized_anchor"]["specialists"]
    for pairs in (
        retrieval["repeat_errors"],
        groups["ALL POSITIVE"],
        groups["metric_gaming"],
        groups["multihop_defect"],
    ):
        for cell in pairs.values():
            numbers.update(f"{abs(cell[k]):.2f}" for k in ("phi", "miss_ratio"))
    numbers.add(f"{retrieval['repeat_classes']['metric_gaming']['1/2']['miss_ratio']:.1f}")
    return numbers


def check_examples(tex, post, diagnostics):
    examples = diagnostics.split("## 4. Three matched examples")[1].split("### ")[1:]
    for document, pattern in (
        (tex, r"\\begin{lstlisting}\n(.*?)\n\\end{lstlisting}"),
        (post, r"```text\n(.*?)\n```"),
    ):
        blocks = [b for b in re.findall(pattern, document, re.S) if not b.startswith("python ")]
        require(len(blocks) == len(examples) == 3, "Expected three verbatim cases")
        for case in examples:
            bid = re.search(r"`([0-9a-f]{20})`", case)[1]
            require(document.count(bid) == 1, f"Missing case: {bid}")
            block = next((b for b in blocks if b in document.split(bid, 1)[1]), None)
            lines = [
                line
                for text in re.findall(r"```text\n(.*?)\n```", case, re.S)
                for line in text.splitlines()
            ]
            require(block and len(block.splitlines()) >= 2, f"Missing excerpt: {bid}")
            require(not (Counter(block.splitlines()) - Counter(lines)), f"Altered quote: {bid}")


def main():
    m = json.loads((RUN / "metrics.json").read_bytes())
    audit = json.loads((RUN / "verification.json").read_bytes())
    locks = locked_values(m, audit)
    allowed = reported_numbers(m, audit, locks)
    diagnostics = (ART / "DIAGNOSTICS.md").read_text(encoding="utf8")
    docs = [(PAPER / name).read_text(encoding="utf8") for name in FILES]
    check_links(*docs[:2])
    check_examples(*docs[:2], diagnostics)
    require(
        "0.999311" in diagnostics
        and "zero absent paths in 339 and 336 spans" in diagnostics
        and "one in 238" in diagnostics,
        "Diagnostic reference mismatch",
    )
    for name, text in zip(FILES, docs, strict=True):
        require(not BANNED.search(text), f"{name}: placeholder or example score")
        text = text.replace(r"\%", "%").replace(r"\$", "$")
        displays = re.findall(r"(?<![\w.])(?:\d+\.\d+%?|\d+/\d+|\d+,\d+|\d+%)(?![\d/])", text)
        require(
            set(displays) <= allowed, f"{name}: unrecognized numerical claim: {set(displays) - allowed}"
        )
        required = (
            locks
            if name != FILES[2]
            else {"558/576", "216/218", "524,288", "59.998626", "500,000", "0.9101", "0.6108", "99.27%"}
        )
        for value in required | {"0/339", "0/336", "1/238", "0.999311"}:
            require(
                re.search(r"(?<![\d.])" + re.escape(value) + r"(?!\d)", text), f"{name}: missing {value}"
            )
        require("Syed Kamran Tadgar" in text, f"{name}: author")
    print("Checked 3 manuscripts, 18 tables, 4 PDF/PNG pairs, 3 cases and frozen metric locks.")


if __name__ == "__main__":
    main()
