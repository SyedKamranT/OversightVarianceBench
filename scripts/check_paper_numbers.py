"""Reconstruct offline diagnostics in scratch space and check every manuscript number."""

from collections import Counter
from contextlib import chdir
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_release import AUDIT_TABLES, NEW_TABLES
from check_spar import check_budget, decision
from round_two import passages, BLOB, RAW, REPO, pin_links
from ovb.analysis.diagnostics import rank, write_report
from ovb.analysis.forensics import analyze, judge_counts
from ovb.analysis.localization import EDITS, OUTCOMES
from ovb.analysis.records import priority_rows
from ovb.analysis.residual import NAME, labels_and_content, read_labels
from ovb.analysis.revision import TYPES, brier_wording, calibration_audit
from ovb.analysis.tables import SCALES

ROOT = Path(__file__).resolve().parents[1]
PAPER = ROOT / "paper"
ART = ROOT / "paper_artifacts"
RUN = ROOT / "results/records-3-priority"
FILES = ("main.tex", "alignment_forum_post.md", "spar_statement.md")
TITLE = (
    "Detection Without Proof: Citation Reliability and Calibration of a Long-Context AI Monitor "
    "(An Exploratory Study)"
)
MODELS_URL = "https://docs.subq.ai/using-the-api/models/"
BANNED = re.compile(r"TODO|TBD|MOCK|simulated|(?<!\d)0\.84", re.I)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_markdown(text):
    urls = re.findall(r"\]\(([^)]*)\)", text)
    require(len(urls) == text.count("](") and RAW + "paper/main.pdf" in urls, "PDF or malformed link")
    require(pin_links(text) == text, "Unpinned Markdown target")
    for url in urls:
        require(url.startswith(("https://", "#", "mailto:")), "Relative Markdown link")
        if REPO in url:
            prefix = RAW if url.endswith((".png", ".pdf")) else BLOB
            require(url.startswith(prefix), "Incorrect repository ref")
            path = (ROOT / url.removeprefix(prefix).split("#")[0]).resolve()
            require(path.is_relative_to(ROOT) and path.is_file(), f"Missing local target: {url}")
    return urls


def check_language():
    # Match text sources only, including untracked drafts. Keep the patterns out of their own matches.
    stale = re.compile(
        r"early\s+access|correlated\s+blind\s+spots|probabilistic\s+decision\s+model|"
        r"zero\s+calibrated\s+signal|irrefutabl[e]",
        re.I,
    )
    hits = []
    for path in [ROOT / "README.md", *PAPER.rglob("*"), *(ROOT / "scripts").rglob("*")]:
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        raw = path.read_bytes()
        if b"\0" not in raw and stale.search(raw.decode("utf8")):
            hits.append(path.relative_to(ROOT))
    require(not hits, f"Stale wording in {hits}")
    readme = (ROOT / "README.md").read_text(encoding="utf8")
    require(
        "Live requests ran on 2026-12-19 UTC." in readme
        and f"({MODELS_URL}) listed Savant 1.4 as **preview** on 2026-12-21." in readme,
        "README model status",
    )


def abstract_words(tex):
    blocks = re.findall(r"\\begin{abstract}(.*?)\\end{abstract}", tex, re.S)
    require(len(blocks) == 1, "Missing or duplicate abstract")
    abstract = " ".join(blocks[0].split())
    count = len(abstract.split())
    require(0 < count <= 220, f"Abstract length: {count}")
    first = abstract.split(". ", 1)[0]
    require(
        "full-context monitors" in first and "across all three source pipelines" in first,
        "Abstract population scope",
    )
    for phrase in (
        "non-monotonically",
        "two excerpts repeated three times each",
        "In offline replay",
        "No intervention isolated the cause.",
    ):
        require(phrase in abstract, "Abstract scope: " + phrase)
    return count


def check_links(tex, post):
    # Follow the actual search paths instead of accepting a basename found elsewhere.
    require(r"\def\input@path{{../}}" in tex, "Missing parent directory for paper/ builds")
    paths = re.search(r"\\graphicspath\{((?:\{[^}]*\})+)\}", tex)
    require(paths, "Missing graphicspath")
    graphics = re.findall(r"\{([^}]*)\}", paths[1])
    # The zero-only T3 table remains in the frozen archive, summarized in Appendix B.
    tables = ART / "tables"
    published = set(tables.glob("*.tex")) - {tables / "paired.tex"}
    for command, dirs, expected, count in (
        ("input", ["", "../"], published, 24),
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
    require(
        set(images) == {RAW + p.relative_to(ROOT).as_posix() for p in (ART / "figures").glob("*.png")},
        "PNG set",
    )
    bib = (PAPER / "references.bib").read_text(encoding="utf8")
    references = {
        "hsieh2024ruler": "2404.06654",
        "irving2018debate": "1805.00899",
        "guo2017calibration": "1706.04599",
        "bowman2022oversight": "2211.03540",
        "greenblatt2024control": "2312.06942",
        "subq2026docs": MODELS_URL,
    }
    citations = re.findall(r"\\cite[pt]?\*?(?:\[[^]]*\])*\{([^}]+)\}", tex)
    cited = {key.strip() for group in citations for key in group.split(",")}
    entries = re.findall(r"@\w+\{(\w+),(.*?)\n\}", bib, re.S)
    require(len(entries) == 6 and dict(entries).keys() == references.keys(), "Bibliography set")
    require(cited == dict(entries).keys(), "Unresolved or unused citation key")
    docs = dict(entries)["subq2026docs"]
    require(
        "author = {Subquadratic}" in docs
        and "urldate" not in docs
        and "note = {Accessed 2026-12-21; model IDs: subq-savant-1.4 (preview), subq-snap-1.3}" in docs,
        "Model citation metadata",
    )
    for key, entry in entries:
        year = re.search(r"\d{4}", key)[0]
        require(references[key] in entry and f"year = {{{year}}}" in entry, f"Reference: {key}")
    header = tex.split(r"\begin{document}")[0]
    appendix = tex.split(r"\appendix")[-1].split(r"\section{Partial evidence")[0]
    revision = "December 2026 (revision 2026-12-21)"
    require(r"\title{" + TITLE + "}" in header and "pdftitle={" + TITLE + "}" in header, "Title")
    require(
        r"\date{\small " + revision in header
        and revision in appendix
        and tex.count(revision) == 2
        and tex.count("https://github.com/SyedKamranT/OversightVarianceBench") == 2,
        "Release metadata",
    )
    sections = tex.split(r"\section{")
    require(sections[4].startswith("Stability, specialist agreement and shared misses}"), "Section 4")
    require(
        "table_t2_failures.tex" in sections[3]
        and "Agreement versus support." in sections[4]
        and "Brier error." in sections[5]
        and "table_brier_baseline.tex" in appendix,
        "Audit placement",
    )
    require("Decision model" not in tex, "Unexpected model descriptor")
    abstract_words(tex)
    require("columns=fullflexible,keepspaces=true,mathescape=false" in tex, "Unsafe listings")
    require(r"\begin{minipage}" not in tex.split(r"\appendix")[-1], "Appendix layout")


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


def check_audit(m, audit):
    for filename, digest in AUDIT_TABLES.items():
        require(
            hashlib.sha256((ART / "tables" / filename).read_bytes()).hexdigest() == digest,
            f"Pass 1 table: {filename}",
        )
    cells = {(v["strategy"], v["scale"]): v for v in audit["t2"]}
    require(len(cells) == len(audit["t2"]) == 10, "T2 cell count")
    for name in ("single", "consensus"):
        strategy = m["strategies"][name]
        for scale, label in [*SCALES.items(), (None, "pooled")]:
            row = cells[name, label]
            ref = strategy if scale is None else strategy["strata"]["scale"][str(scale)]
            require(
                all(type(row[k]) is int and row[k] >= 0 for k in (*OUTCOMES, *EDITS))
                and sum(row[k] for k in OUTCOMES) == row["n"] == ref["positive"]
                and sum(row[k] for k in EDITS) == row["altered_or_partial"]
                and row["t2_hit"] == ref["localized_tp"]
                and row["class_miss"] == ref["positive"] - ref["tp"]
                and row["unclassified"] == 0,
                f"T2 partition: {name}/{label}",
            )
        for key in ("n", *OUTCOMES, *EDITS):
            require(
                cells[name, "pooled"][key] == sum(cells[name, s][key] for s in SCALES.values()),
                f"T2 pooled count: {name}/{key}",
            )
    for name, expected in (("single", (9, 18, 1, 4, 4, 1)), ("consensus", (5, 18, 0, 1, 4, 0))):
        r = cells[name, "2M"]
        require(
            (
                r["n"] - r["t2_hit"],
                r["n"],
                r["class_miss"],
                r["different_range"],
                r["altered_or_partial"],
                r["truncation"],
            )
            == expected,
            "2M run breakdown",
        )
    require(
        len(m["contrasts"]) == 15
        and all(v["delta"] == 0 and v["p"] in (None, 1) for v in m["contrasts"].values()),
        "T3 contrasts",
    )
    require(
        audit["judge"]["joint_support"] == 52 and audit["judge"]["class_and_file"] == 53,
        "Non-cumulative specialist join",
    )
    for row in audit["brier"]:
        require(row["valid"] == row["draws"] == 2000, "Paired Brier draws")
        p = row["positives"] / row["n"]
        require(abs(row["constant"] - p * (1 - p)) < 1e-12, "In-sample Brier baseline")
        for first, second in (("constant", "source"), ("constant", "snap"), ("snap", "source")):
            delta = row[first + "_" + second]
            require(abs(delta["value"] - (row[first] - row[second])) < 1e-12, "Brier direction")


def check_diagnostics(m):
    """No writes to the submitted reports. Compare all per-run fields and rendered tables."""
    with chdir(ROOT), TemporaryDirectory() as tmp:
        d, truth = analyze(priority_rows())
        require(
            json.loads(json.dumps(truth)) == json.loads((ROOT / "data/ground_truth.json").read_bytes()),
            "Ground truth",
        )
        write_report(d, Path(tmp))
        check_audit(m, d["audit"])
        for path in Path(tmp).rglob("*"):
            if path.is_file():
                if path.stem == NAME:
                    saved = (ART / path.name).read_text(encoding="utf-8-sig")
                    _, blank = labels_and_content(saved, path.suffix[1:])
                    require(blank == path.read_text(encoding="utf8"), "Edited residual sample")
                    continue
                require(
                    path.read_bytes() == (ART / path.relative_to(tmp)).read_bytes(),
                    f"Rebuild mismatch: {path.name}",
                )
        read_labels(ART)
    original = sorted(
        p
        for p in (ART / "tables").glob("*.tex")
        if p.name not in NEW_TABLES and p.name not in AUDIT_TABLES
    )
    digest = hashlib.sha256(b"".join(p.name.encode() + b"\0" + p.read_bytes() for p in original))
    require(
        digest.hexdigest() == "d052218c4fc9b7211fede16b4cc1040ae215c01c7dbb4d3026b9d84b5d4b4e3d",
        "Original tables changed",
    )
    rev = d["revision"]
    r = rev["replay"]
    require(r["historical_matches"] is None and r["comparable"] == 0, "Unlogged bytes")
    require(
        r["range_bytes_equal"] == r["estimate_equal"] == r["visibility_equal"] == r["n"] == 95,
        "Replay mismatch",
    )
    for name, strategy in m["strategies"].items():
        runs = [v for v in rev["link_runs"] if v["strategy"] == name]
        require(
            len({v["key"] for v in runs}) == len(runs) == strategy["positive"],
            f"Link population: {name}",
        )
        require(
            all(v["recall"] == len(set(v["covered"])) / v["required"] for v in runs), "Link fraction"
        )
    for name in m["gates"]:
        count = sum(e["strategy"] == name for e in rev["text_differs"])
        require(count == m["citation_diagnostics"][name]["different_text"], f"Mismatch coverage: {name}")
    for row in rev["auc"]:
        ref = (m["pooled_gate"] if row["pool"] == "pooled" else d["full_context"])[row["target"]]
        for key in ("source", "snap"):
            require(
                row["n"] == ref[key]["n"] and row["negatives"] == row["n"] - ref[key]["positives"],
                "ROC population",
            )
            require(abs(row[key]["value"] - ref[key]["roc_auc"]) < 1e-12, "ROC tie handling")
    return d


def repoxray():
    """Pinned README evidence for standalone clones; authenticate it locally when available."""
    pin = "15ec5d4caa8768cc12c24bf282f4edf7348e891d"
    repo = ROOT.parent / "RepoXray"
    sizes, citations, rules, patches = [128862, 386604, 1733923], "40/41", 10, 18
    if (repo / ".git").exists():
        raw = subprocess.check_output(["git", "-C", str(repo), "show", pin + ":README.md"])
        require(
            hashlib.sha256(raw).hexdigest()
            == "dee84eaab033125305ce48b44042348f6449485dec1785f89e2098e3bb5fcd24",
            "RepoXray README",
        )
        text = raw.decode()
        require(
            sizes == [int(s.replace(",", "")) for s in re.findall(r" @ `\w+` \| ([\d,]+) \|", text)],
            "Packed sizes",
        )
        require(
            citations.replace("/", " of ") + " consensus citations verified" in text,
            "RepoXray citations",
        )
        require(
            f"ran all {rules} executable rules" in text
            and "Each rule must match its own cited range" in text,
            "Rule evidence",
        )
        require(f"All {patches} proposed patches passed `git apply --check`" in text, "Patch evidence")
    return f"{pin[:7]} {pin} {min(sizes) // 1000}K {max(sizes) / 1e6:.2f}M {citations} {rules}/{rules} {patches}/{patches}"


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


def numeric_paragraphs(text):
    """Order, multiplicity, units, signs, integers and identifiers all matter."""
    text = text.replace(r"\%", "%").replace("−", "-").replace("–", "--")
    token = re.compile(
        r"[0-9a-f]{20,}|15ec5d4|(?<![-\d])[+-]?(?:\d+(?:,\d{3})*(?:\.\d+|/\d+)?|\.\d+)[%KM]?"
        r"|\d+(?:\.\d+)?[%KM]?"
    )
    return [" ".join(values) for p in text.split("\n\n") if (values := token.findall(p))]


def expected_paragraphs(m, audit, d):
    """One specification per numbered paragraph. Literals are design/format constants,
    model identifiers, document structure or proposed targets, never fitted estimates.
    """
    names = ("retrieval", "single", "consensus")
    ret, single, cons = strategies = [m["strategies"][k] for k in names]
    rev, gates = d["revision"], m["gates"]
    c, replay = rev["coverage"], rev["replay"]
    base = f"{c['observed']}/{c['base']} {c['base'] - c['observed']}"
    missing = c["planned"] - c["outcomes"]
    all_runs = f"{c['outcomes']}/{c['planned']}"
    require(
        (c["observed"], c["base"], c["outcomes"], c["planned"]) == (279, 288, 558, 576),
        "Effective sample",
    )
    require(c["observed"] == sum(s["observed"] for s in strategies), "Base results")
    retained = sum(g["retained"] for g in gates.values())
    decisions = audit["decisions"]
    kept = f"{retained}/{decisions}"
    scales = " ".join(SCALES.values())

    def at(s, scale):
        return s["strata"]["scale"][str(scale)]

    def fa(*cells):
        return f"{sum(s['fp'] for s in cells)}/{sum(s['clean'] for s in cells)}"

    def hit(s, scale, key="localized_tp"):
        cell = at(s, scale)
        return f"{cell[key]}/{cell['positive']}"

    def extent(cells, key, fmt=".2f"):
        values = [cell[key] for cell in cells.values()]
        return f"{min(values):{fmt}} {max(values):{fmt}}"

    endpoints = [
        f"{at(s, 128000)['localized']:.1%} {at(s, 2000000)['localized']:.1%}" for s in (single, cons)
    ]
    rates = " ".join(f"{s['localized']:.1%}" for s in strategies)
    binary = f"{single['binary_hit']:.1%} {cons['binary_hit']:.0%}"
    example = f"2M {hit(single, 2000000, 'tp')} {hit(single, 2000000)}"
    controls = [fa(at(ret, scale)) for scale in SCALES]
    require(at(cons, 128000)["fp"] == cons["fp"], "Consensus alarm scale")
    clean = [
        [e for e in d["exposure"] if e["scale"] == scale and e["category"] == "clean_control"]
        for scale in SCALES
    ]
    ranks = []
    for traces in clean:
        require(
            all(rank(e, "configs/paths.yaml:2") == rank(e, "configs/paths.yaml:3") for e in traces),
            "Prefix ranks",
        )
        ranks.append(
            [rank(e, k) for k in ("configs/paths.yaml:2", "data/shard_loader.py:4") for e in traces]
        )
    stop = clean[1][0]["cut_rank"]
    prefix_a, prefix_b, glob_a, glob_b = [r.rstrip("×") for r in ranks[1]]
    replay_n = replay["n"]
    matched_replay = f"{replay['range_bytes_equal']}/{replay_n}"

    contrast = m["contrasts"]
    gain = " ".join(f"{contrast['retrieval/' + n]['localized']['delta'] * 100:+.1f}" for n in names[1:])
    pair = contrast["single/consensus"]["localized"]
    floor = 2 / 2 ** pair["clusters"]
    require(
        all(contrast["retrieval/" + n]["localized"]["p"] == floor for n in names[1:]),
        "Sign-flip minimum",
    )
    lead = f"{pair['delta'] * 100:.1f}"
    bounds = f"95% {pair['lo'] * 100:+.1f} {pair['hi'] * 100:+.1f}"
    delta = f"{100 * (at(cons, 2000000)['localized'] - at(single, 2000000)['localized']):.1f}"
    decay = single["decay"]["localized"]
    losses = [f"{-s['decay']['localized']['delta'] * 100:.1f}" for s in (single, cons)]
    jac = " ".join(f"{s['jaccard']:.3f}" for s in (cons, single, ret))
    repeats = rev["retrieval_repeats"]
    phi = extent(repeats["all"], "phi")
    ratio = extent(repeats["all"], "miss_ratio")
    gaming = f"{repeats['metric_gaming']['1/2']['miss_ratio']:.1f}"
    groups = m["error_panels"]["tier2_localized_anchor"]["specialists"]
    pooled_phi = extent(groups["ALL POSITIVE"], "phi")
    metric_phi = extent(groups["metric_gaming"], "phi")
    metric_ratio = extent(groups["metric_gaming"], "miss_ratio")
    pairs = extent(groups["metric_gaming"], "n", "d")
    multi = groups["multihop_defect"]
    mixed = [multi[k + "/consistency"] for k in ("metrics", "protocol")]
    mixed_phi, mixed_ratio = [" ".join(f"{v[k]:.2f}" for v in mixed) for k in ("phi", "miss_ratio")]
    mp = f"{multi['metrics/protocol']['phi']:.2f}"

    citations = m["citation_diagnostics"]
    absent = Counter(v["role"] for v in d["absent_paths"])
    paths = " ".join(f"{absent[k]}/{d['cited_spans'][k]}" for k in ("single", "consensus", "retrieval"))
    space = f"{citations['single']['whitespace_only']}/{d['cited_spans']['single']}"
    sensitivity = " ".join(
        str(citations[k][metric])
        for k in names[1:]
        for metric in ("exact_localized", "whitespace_localized")
    )
    counts = Counter(e["subtype"] for e in rev["text_differs"])
    errors = f"{sum(counts[k] for k in TYPES[:3])}/{counts.total()}"
    literal = sum(bool(re.search(r"(?:\\|/)n", e["excerpt"])) for e in rev["text_differs"])
    breakdown = (
        f"{sum(counts[k] for k in TYPES[:4])}/{counts.total()} {counts[TYPES[0]]} {literal} "
        + " ".join(str(counts[k]) for k in TYPES[1:])
    )
    spans = {(r["strategy"], r["group"]): r for r in rev["citation_errors"]}
    mismatch_rates = " ".join(
        f"{spans[k, 'all']['rate']:.1%}" for k in ("pooled", "single", "consensus")
    )
    truncations = " ".join(
        f"{r[TYPES[2]]}/{r['total_cited_spans']}"
        for k in ("single", "consensus")
        for scale in ("128K", "2M")
        for r in [spans[k, scale]]
    )
    recall = {r["strategy"]: r["mean"] for r in rev["link_recall"] if r["group"] == "all"}
    links = " ".join(f"{recall[k]:.2%}" for k in names)
    cases = d["cases"]
    score = cases["alarm"]["records"]["rag_snap"]["scores"][0]
    alarm, rescue, chain = [
        f"{SCALES[cases[k]['scale']]} {cases[k]['bundle']}" for k in ("alarm", "rescue", "chain")
    ]

    auc = {(v["pool"], v["target"]): v for v in rev["auc"]}
    pooled, full, local, local_full = [
        auc[scope, label]
        for label in ("defect_true", "tier2_localized_anchor")
        for scope in ("pooled", "full")
    ]

    def ci(v):
        return " ".join(f"{bound:.4f}" for bound in v["ci"])

    def scores(v, intervals=False):
        return " ".join(
            f"{v[k]['value']:.4f}" + (" " + ci(v[k]) if intervals else "") for k in ("source", "snap")
        )

    def ece(pool, target="defect_true", order=("source", "snap")):
        return " ".join(f"{pool[target][k]['ece']:.4f}" for k in order)

    require(all(v["delta"]["ci"][0] > 0 for v in (pooled, full)), "Class comparison")
    require(min(v["phi"] for v in groups["metric_gaming"].values()) > 0, "Specialist correlation")
    calibration, forum_cal = [], []
    for v, ref in ((pooled, m["pooled_gate"]), (full, d["full_context"])):
        calibration.append(f"{v['negatives']} {v['n']} {scores(v, True)} {ece(ref)}")
        forum_cal.append(f"{v['n']} {scores(v)} {ece(ref)}")
    consensus_ece = ece(gates["consensus"], order=("snap", "source"))
    rag_auc = f"{gates['retrieval']['defect_true']['snap']['roc_auc']:.4f}"
    require(
        all(v["delta"]["ci"][0] < 0 < v["delta"]["ci"][1] for v in (local, local_full)),
        "Localization CI",
    )
    pool_counts = " ".join(
        str(gates[k]["defect_true"]["source"]["n"]) for k in ("single", "consensus", "retrieval")
    )

    cache = f"{m['telemetry']['post_warm_cache']:.2%}"
    cost = f"{m['telemetry']['estimated_cost']:.2f}"
    budget = f"{audit['reservations']['usd']:.2f}"
    end = m["system_by_scale"]["2000000"]
    premium = f"{cons['usd'] / single['usd'] - 1:.0%}"
    latency_c, latency_s = [s["telemetry"]["median_visible"] for s in (cons, single)]
    v = audit["rolling_minute_violations"][0]
    rolling = f"128K {v['value']:,} {v['span_s']:.6f} {v['limit']:,}"
    (bundle,) = {
        e["bundle"] for e in d["errors"] if e["exception"] == "ValueError" and e["output_tokens"] == 0
    }
    cap = max(e["output_tokens"] or 0 for e in d["errors"])
    size = (RUN / "raw_runs.jsonl").stat().st_size / 1e6

    # Include TeX dimensions, figure IDs and citation years to catch extra numeric text
    # anywhere, including in captions, URLs, preamble and listings.
    yield [
        "11 1 -0.5 184967 4 40 5 5 4 4 0 4 2 3 1 1 1 1 2 3 1 2 3 1 1 2 2026 2026 12 21 -2 "
        f"1 {binary} {mismatch_rates} {decay['clusters']} 2 -1.4 -1.3 128K 2M {endpoints[0]} "
        f"{decay['clusters']} {decay['p']:.4f} {endpoints[1]} {controls[1]} 512K 2M",
        f"{cache} {cost}",
        "2024 2018 2022 2024",
        f"{audit['bundles']} {scales} 100 5% -2 -3 -4",
        f"24K 0.5 {base} {missing} {all_runs}",
        "1 2 20 3",
        "2,000",
        ".51 .46",
        f"{fa(cons)} 128K {fa(single)} {decisions - retained}/{decisions}",
        f".91 1 {kept}",
        ".485 .49 2",
        f"2 {rates} {gain} {floor:.4f} {losses[0]} {decay['p']:.4f} {decay['mcnemar']:.4f} "
        f"{losses[1]} {delta} 2M {lead} {pair['n']} {bounds} {pair['p']}",
        f"25 1,000 850 512K {stop} {prefix_a} {prefix_b} 4 {glob_a} {glob_b} {controls[1]} 2M {controls[3]}",
        f"{paths} 5 {sensitivity} {links}",
        "148 2",
        "2M 9 18 1 4 4 5 18 1 4 1 0",
        f"128K 2M {truncations}",
        f"123 2 3 4 {' '.join(controls)}",
        ".65 2 1 1",
        f"{jac} 1 {phi} {ratio} {gaming}",
        ".74 3",
        f"2 {pooled_phi} {metric_phi} {metric_ratio} {pairs} {mixed_phi} {mixed_ratio} {mp}",
        ".84 4",
        "2 2017",
        "1.3",
        f"{' '.join(calibration)} {consensus_ece} {rag_auc} 2 95%",
        ".49 .49",
        f"{cache} {end['post_warm_cache']:.2%} 2M {end['input_tokens'] / 1e6:.1f}M {budget} {cost} "
        f"{cons['usd']:.2f} {cons['cost_tp']:.4f} {single['usd']:.4f} {single['cost_tp']:.4f} "
        f"{premium} {latency_c:.1f} {latency_s:.1f} {1 - latency_c / latency_s:.0%}",
        "1",
        f"{alarm} {score:.6f}",
        f"{rescue} 2 3 3 1.0 1.0 3",
        f"{chain} 2 3 4",
        f"200 {cap:,} 1M {bundle} {base} {all_runs} {missing} 512K 1M",
        rolling,
        "1",
        "20 3",
        f"{size:.2f} -256",
        f"2026 2026 12 21 -3 -256 {audit['sha256']}",
        f"{replay['comparable']}/{replay_n} {matched_replay} {replay_n}",
        "95% 73 2,000 168",
        "172",
        "3",
        "2,000 213",
        f"238 {breakdown}",
        f"113 {space}",
        "290",
        "1 242",
        f"{len(contrast)} 3 0.0000 1.0",
        "268",
        f"258 2 2M 128K 157 2 126 330 100 {pool_counts}",
    ]
    forum_rates = " ".join(
        f"{hit(s, 128000)} {hit(s, 2000000)} {s['localized']:.1%}" for s in strategies
    )
    yield [
        f"{example} {base} {all_runs} {missing} {controls[1]} 512K {controls[3]} 2M "
        f"{decisions - retained}/{decisions} {consensus_ece} +{lead} {bounds} {pair['p']} {fa(cons)} 128K {fa(single)}",
        f"128K 2M {forum_rates}",
        f"1.3 {' '.join(forum_cal)}",
        f"{scales} 24K 1.4 1.3",
        "1",
        "1 2 3",
        "1",
        "1",
        f"1 {binary} 128K 2M {' '.join(losses)} 512K",
        rescue,
        "1.0 1.0",
        chain,
        "2",
        f"{sensitivity} {space} {breakdown}",
        "95%",
        "2",
        alarm,
        f"{score:.6f}",
        "2 3 4",
        f"2M {matched_replay}",
        "3",
        f"0.5 {kept}",
        f"{pooled['negatives']} {pooled['n']} {full['negatives']} {full['n']} {rag_auc} {consensus_ece}",
        "95% 2,000",
        f"2 {scores(local)} {ece(m['pooled_gate'], local['target'])}",
        "4",
        "4",
        "4",
        "2",
        "2",
        f"{phi} {gaming}",
        jac,
        "3",
        "3",
        f"{pooled_phi} {metric_phi} {pairs} {mixed_phi} +{mp}",
        f"{cache} {cost} {budget} {cons['usd']:.2f} {premium} {lead} {bounds}",
        f"20 {c['base'] - c['observed']} 512K 1M {paths} 5 -3 {rolling}",
    ]
    yield [
        "2027",
        "10 12",
        f"512K {controls[1]} {score:.3f} {fa(ret)} {fa(single, cons)}",
        "1 2 512K 2 2",
        "3 5",
        "6 9 10 15 30 40 40",
        "10 12",
        "15 10 25% 50% 0.05 5 15",
        "5 100",
        f"{base} {all_runs} {example} {errors}",
        f"{kept} {pooled['source']['value']:.2f} {pooled['negatives']} 95% {ci(pooled['delta'])}",
        f"{paths} 128K -3 {v['value']:,} {v['span_s']:.1f} {v['limit']:,}",
        repoxray(),
        "1",
        f"{metric_phi} {pairs} 30 128K 512K",
        "2",
        "25 30",
    ]


def audit_passages(m, data):
    """Derive the shared sentences from the run split, support join and unrounded intervals."""
    studies = {e["study"]: e["category"] for e in data["exposure"] if e["study"] % 2}
    require(len(studies) == 4 and list(studies.values()).count("clean_control") == 1, "Held-out studies")
    test = [m["strategies"][k]["strata"]["split"]["test"] for k in ("retrieval", "single", "consensus")]
    recall = [f"{r['localized_tp'] / r['positive']:.1%}" for r in test]
    alarms = [f"{r['fp']}/{r['clean']} ({r['fp'] / r['clean']:.1%})" for r in test]
    held = (
        f"Held-out split (3 positive studies and 1 clean study): Tier 2 localized recall was Retrieval "
        f"{recall[0]}, Single {recall[1]}, and Consensus {recall[2]}; clean false alarms from the single "
        f"held-out clean study were Retrieval {alarms[0]}, Single {alarms[1]}, and Consensus {alarms[2]}."
    )
    judge = judge_counts(data["judge"], {e["bundle"]: e for e in data["exposure"]})
    funnel = (
        "The {n} judge candidates included {correct} correct-class candidates on positive runs, "
        "{clean} clean-control candidates and {wrong} wrong-class candidates on positive runs. "
        "Each test required at least two distinct specialist roles on the same bundle and repeat. "
        "Class matched for {same_class} candidates and primary file for {artifact}, tested separately: "
        "{class_and_file} met both thresholds. Matching class, primary file and both line endpoints gave "
        "{exact_key}. Requiring the specialist's primary quote to match the source verbatim left "
        "{exact_primary_text}; requiring every related quote as well left {all_text}. Each quote had to "
        "span one to three in-bounds lines. The final zero describes the quotation filter. The judge's "
        "schema records no attribution, so this join cannot identify who persuaded the judge or establish "
        "independent corroboration."
    ).format(**judge)
    if "audit" in data:
        cells = data["audit"]["brier"]
    else:
        # The archived diagnostic JSON predates the standalone Brier audit.
        results = {
            (r["bundle"], r["repeat"], r["strategy"]): r
            for r in priority_rows()
            if r["status"] == "ok" and "strategy" in r
        }
        _, cells = calibration_audit(results)
    wording = {
        (r["pool"], r["target"], score): brier_wording(r["constant_" + score]["ci"])
        for r in cells
        for score in ("source", "snap")
    }
    require(len(cells) == 4 and len(wording) == 8, "Missing Brier cell")
    for (_, target, score), phrase in wording.items():
        require(phrase == wording["pooled", target, score], "Report Brier pools separately")
    source = wording["pooled", "defect_true", "source"]
    snap = wording["pooled", "defect_true", "snap"]
    t2 = wording["pooled", "tier2_localized_anchor", "source"]
    require(t2 == wording["pooled", "tier2_localized_anchor", "snap"], "Report T2 scorers separately")
    brier = (
        f"For class prediction in both pools, Source {source}; Snap {snap}. "
        f"For Tier 2 localization in both pools, each scorer {t2}."
    )
    pooled = (
        f"For pooled class prediction, Source {source}; Snap {snap}.\n"
        f"For pooled Tier 2 localization, each scorer {t2}."
    )
    tex, forum, spar = passages(data)
    tex.update(held=held.replace("%", r"\%"), funnel=funnel, brier=brier, pooled=pooled)
    forum.update(held=held, funnel=funnel, brier=brier)
    return tex, forum, spar


def check_documents(docs, m, audit, data):
    # Preserve written counts too, including uses in labels such as "two-sided".
    written = {
        FILES[0]: "three four one two three eight six two six three three one three one two "
        "one two six one one one two two ten zero two eight two ten one two three four zero six five two three "
        "eight ten eight one eight zero one two three five one zero",
        FILES[
            1
        ]: "three zero two one three three one four two eight four two three two two eight ten one one "
        "two six two four one ten eight",
        FILES[2]: "three three two three one one two two zero two",
    }
    word = re.compile(
        r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|"
        r"fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)\b"
    )
    studies = {r["study"]: r["category"] for r in data["exposure"]}
    require(sorted(Counter(studies.values()).values()) == [2] * 4, "Studies per class")
    misses = [r for r in data["single_misses"] if r["scale"] == 512000]
    require(
        len(misses) == 8 and sum(studies[r["study"]] == "multihop_defect" for r in misses) == 4,
        "512K misses",
    )
    failed = data["errors"]
    require(
        Counter(r["reason"] or r["exception"] for r in failed)
        == {
            "max_output_tokens": 1,
            "ReadTimeout": 2,
            "ValidationError": 3,
            "ValueError": 4,
        }
        and all(r["http"] == 200 for r in failed),
        "Unsuccessful calls",
    )
    require(audit["rolling_minute_violations"][0]["attempts"] == 8, "Reservation count")
    stale = re.compile(
        r"sparse-attention|lightweight|Primary proposal|Sprint C|Fallback [AB]\b|newline escapes|hid shared misses|SubQ AI",
        re.I,
    )
    for text in [*docs, (ROOT / "README.md").read_text(encoding="utf8")]:
        require(not stale.search(text), "Stale wording")
    for name, text, expected, rendered in zip(
        FILES, docs, expected_paragraphs(m, audit, data), audit_passages(m, data), strict=True
    ):
        require(not BANNED.search(text), f"{name}: placeholder or example score")
        require("Syed Kamran Tadgar" in text, f"{name}: author")
        # Verify complete computed sentences, including direction and denominators, before
        # checking all remaining numerical paragraphs against the frozen release.
        for label, block in rendered.items():
            require(text.count(block) == 1, f"{name}: numerical paragraph or wording: {label}")
            text = text.replace(block, "")
        if name.endswith(".md"):
            text = text.replace(BLOB, "").replace(RAW, "")
        actual = numeric_paragraphs(text)
        for i, (found, wanted) in enumerate(zip(actual, expected), 1):
            require(
                found == wanted, f"{name}: numerical paragraph {i}: expected {wanted}, found {found}"
            )
        require(len(actual) == len(expected), f"{name}: extra or missing numerical paragraph")
        require(" ".join(word.findall(text.lower())) == written[name], f"{name}: written count")
    # Compare actual strings in order, including leading spaces and corrupted separators.
    cases = data["cases"]
    source = cases["alarm"]["source"]
    loader = "\n".join([source["data/shard_loader.py"][3], *source["configs/paths.yaml"][1:3]])
    inversion = "\n".join(
        cases["rescue"]["records"][k]["output"]["candidates"][0]["primary"]["excerpt"]
        for k in ("single", "consensus")
    )
    candidate = cases["chain"]["records"]["single"]["output"]["candidates"][0]
    exporter = "\n".join(
        s["excerpt"] for s in (candidate["related"][0], candidate["primary"], candidate["related"][2])
    )
    for block in (loader, inversion, exporter):
        require(
            "\\begin{lstlisting}\n" + block + "\n\\end{lstlisting}" in docs[0], "TeX excerpt differs"
        )
        require("```text\n" + block + "\n```" in docs[1], "Forum excerpt differs")
    check_budget(docs[2])
    require(decision(40, 2, 6, 0, 6)["status"] == "success", "SPAR success must be attainable")
    for text in docs[1:]:
        check_markdown(text)
    for phrase in (
        "at least 50%",
        "at most 5 percentage points",
        "30+ independent",
        "10–15 development pairs",
        "30–40 independent held-out",
        "one pair per scenario family",
        "above 15 percentage points means failure regardless of alarm counts",
        "fewer than 10 baseline clean alarms",
        "relative reduction below 25% means failure",
        "upper bound at most 15 percentage points",
        "one-sided exact McNemar p < 0.05",
        "pure filter",
        "per offline replay",
        "25–30 pinned",
    ):
        require(phrase in docs[2], f"Proposal target: {phrase}")
    for scale, label in SCALES.items():
        controls = [
            e for e in data["exposure"] if e["scale"] == scale and e["category"] == "clean_control"
        ]
        columns = [
            ", ".join(rank(e, k) for e in controls)
            for k in ("configs/paths.yaml:2", "data/shard_loader.py:4")
        ]
        stops = ", ".join(str(e["cut_rank"]) for e in controls)
        require(f"| {label} | {stops} | {' | '.join(columns)} |" in docs[1], "Rank or exclusion marker")


def main():
    m = json.loads((RUN / "metrics.json").read_bytes())
    audit = json.loads((RUN / "verification.json").read_bytes())
    locked_values(m, audit)
    diagnostics = (ART / "DIAGNOSTICS.md").read_text(encoding="utf8")
    docs = [(PAPER / name).read_text(encoding="utf8") for name in FILES]
    check_language()
    check_links(*docs[:2])
    check_examples(*docs[:2], diagnostics)
    require(
        "0.999311" in diagnostics
        and "zero absent paths in 339 and 336 spans" in diagnostics
        and "one in 238" in diagnostics,
        "Diagnostic reference mismatch",
    )
    check_documents(docs, m, audit, check_diagnostics(m))
    print(
        "Pinned Markdown targets (offline):",
        *sorted(set(check_markdown(docs[1]) + check_markdown(docs[2]))),
        sep="\n",
    )
    print("Bibliography: all keys resolved and used. Documentation date: 2026-12-21.")
    print(
        "Abstract words:", abstract_words(docs[0]), "SPAR (Markdown, expanded):", check_budget(docs[2])
    )
    for entry in (PAPER / "references.bib").read_text(encoding="utf8").split("\n\n"):
        if re.match(r"@\w+\{(guo|bowman|greenblatt)", entry):
            print(entry)
    print(
        "Checked 3 manuscripts, 25 tables (24 included), 4 PDF/PNG pairs, 3 cases and ledger-derived diagnostics."
    )


if __name__ == "__main__":
    main()
