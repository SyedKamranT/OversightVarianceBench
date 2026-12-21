"""Render the same result passages for the paper, forum and application checks."""

from collections import defaultdict
from pathlib import Path
import re

from check_spar import decision, upper_loss

TAG = "submission-2026-12"
REPO = "SyedKamranT/OversightVarianceBench"
BLOB = f"https://github.com/{REPO}/blob/{TAG}/"
RAW = f"https://raw.githubusercontent.com/{REPO}/{TAG}/"
ROOT = Path(__file__).resolve().parents[1]


def pin_links(text):
    def pin(match):
        url = match[1]
        if url == f"https://github.com/{REPO}":
            url = BLOB + "README.md"
        elif url.endswith("/paper/main.pdf"):
            url = RAW + "paper/main.pdf"
        elif url.startswith("../"):
            url = (RAW if url.endswith(".png") else BLOB) + url[3:]
        elif url == "main.tex":
            url = BLOB + "paper/main.tex"
        return "](" + url + ")"

    return re.sub(r"\]\(([^)]+)\)", pin, text)


def rank_rows():
    """Take both stop and covering ranks from the generated fragment, in study order."""
    source = (ROOT / "paper_artifacts/tables/table_clean_ranks.tex").read_text(encoding="ascii")
    rows = defaultdict(list)
    for line in source.splitlines():
        if " & " in line and line[0].isdigit():
            scale, _, stop, train, evaluation, glob, alarms = line.rstrip(" \\").split(" & ")
            if train != evaluation:
                raise ValueError("Train and evaluation ranks differ")
            rows[scale].append((stop, train, glob, *map(int, alarms.split("/"))))
    for scale, entries in rows.items():
        stops, prefixes, globs, hits, n = zip(*entries, strict=True)
        cols = " | ".join(", ".join(c).replace("*", "×") for c in (stops, prefixes, globs))
        yield f"| {scale} | {cols} | {sum(hits)}/{sum(n)} |"


def paired_text(v):
    verdict = v["verdict"]
    lo, hi = v["ci"]
    return (
        f"{verdict[0].upper() + verdict[1:]}: {v['delta'] * 100:+.2f} pp "
        f"[{lo * 100:+.2f}, {hi * 100:+.2f}] across {v['n']} pairs "
        f"({v['valid']}/{v['draws']} valid draws)."
    )


def passages(data):
    rev = data["revision"]
    rates = [r for r in rev["citation_errors"] if r["strategy"] == "pooled"]
    overall = rates[-1]
    mismatch = rev["mismatch_trend"]
    strategies = [v for v in rev["link_recall"] if v["group"] == "all"]
    base = strategies[:3]
    pairs = rev["paired_links"]
    visible = rev["visible_recall"][0]
    ceiling = (
        f"According to the logged visibility vectors, the 24K excerpts contained {visible['visible']}/{visible['required']} required links "
        f"(visibility ceiling {visible['ceiling']:.2%}). Retrieval verified "
        f"{visible['verified']}/{visible['visible']} visible links ({visible['recall']:.2%})."
    )
    a, b = rev["run_dates"]
    dates = a if a == b else a + " to " + b
    savant, snap = rev["models"]
    models = rf"\texttt{{{savant}}} (preview) and \texttt{{{snap}}}"
    description = f"Subquadratic's `{savant}`, a 4M-token reasoning model (preview)"
    verifier = f"`{snap}`, a Decision model"
    auc = sorted(rev["auc"], key=lambda r: (r["target"], r["pool"] == "full"))
    valid = {r["valid"] for r in auc}
    if len(valid) != 1:
        raise ValueError("Report valid ROC counts separately")
    n_draws = auc[0]["draws"]
    counts = ", ".join(
        f"{r['strategy'].title()} {r['verified_spans']}/{r['distinct_spans']}" for r in base
    )
    extra = ", ".join(
        f"{r['verified_spans']}/{r['distinct_spans']}" for r in [strategies[5], *strategies[3:5]]
    )
    replay = rev["replay"]
    empty = replay["n"] - replay["positive"]
    controls = [
        e["outcomes"]["retrieval"]
        for e in data["exposure"]
        if e["category"] == "clean_control" and e["scale"] == 512000
    ]
    if len(controls) != 2 or any(c["n"] != 3 for c in controls):
        raise ValueError("Clean repeats changed")
    alarms = f"{sum(c['alarms'] for c in controls)}/{sum(c['n'] for c in controls)}"
    tex = {
        "models": rf"We used {models} \citep{{subq2026docs}}. Live requests ran on {dates} UTC.",
        "mismatch": (
            f"Pre-gate text mismatches: {overall['text_differs']}/{overall['total_cited_spans']} spans "
            f"({overall['rate']:.2%}; Wilson 95% CI {overall['ci'][0]:.2%} to {overall['ci'][1]:.2%}). "
            + mismatch
        ).replace("%", r"\%"),
        "scope": (
            rf"The documentation listed \texttt{{{savant}}} as preview on 2026-12-21. "
            f"Live requests ran on {dates} UTC. Model revisions may change these estimates. "
            f"Excluding single-label draws left {valid.pop()}/{n_draws} valid ROC draws per target and pool. "
            "With eight resampling units, these intervals are descriptive."
        ),
        "boundary": (
            f"Clean controls have no required links. Their {empty} empty visibility vectors say nothing about whether "
            "the loader or configuration was present. The missing configuration is inferred from deterministic "
            f"offline reconstruction and matching token estimates. At 512K, {alarms} reflects two excerpts, "
            "each shared by three repeats."
        ),
        "caption": (
            r"Link recall [95\% study interval] (runs). Precision: within-run distinct spans verifying a required "
            f"link divided by all distinct cited spans, pooled over positive runs ({counts}; "
            f"gated copies in the same order: {extra})."
        ),
        "visible": ceiling.replace("%", r"\%"),
        "comparisons": " ".join(p["verdict"] + "." for p in pairs),
    }
    forum = {
        "models": (
            f"I used {description}, and {verifier}, to check proposed findings. "
            f"Live requests ran on {dates} UTC. I checked the model status on 2026-12-21."
        ),
        "retrieval": (
            "At 512K the excerpt kept the suspicious loader but not the configuration that clears it; "
            "at 2M it kept neither (per offline replay; no intervention isolated the cause)."
        ),
        "rates": "\n".join(
            [
                "| Scale | Text mismatches / cited spans | Rate [Wilson 95% CI] |",
                "|---|---:|---:|",
                *[
                    f"| {r['group']} | {r['text_differs']}/{r['total_cited_spans']} | {r['rate']:.2%} [{r['ci'][0]:.2%}, {r['ci'][1]:.2%}] |"
                    for r in rates
                ],
            ]
        )
        + "\n\n"
        + mismatch,
        "links": "\n".join(
            [
                "| Strategy | Mean link recall [95% CI] | Candidates/run | Verified/distinct spans | Precision |",
                "|---|---:|---:|---:|---:|",
                *[
                    f"| {v['strategy'].title()} | {v['mean']:.2%} [{100 * v['ci'][0]:.2f}–{100 * v['ci'][1]:.2f}] | "
                    f"{v['mean_candidates']:.2f} | {v['verified_spans']}/{v['distinct_spans']} | {v['span_precision']:.2%} |"
                    for v in base
                ],
            ]
        ),
        "visible": ceiling,
        "paired": "\n".join("- " + paired_text(p) for p in pairs),
        "ranks": "\n".join(rank_rows()),
        "boundary": (
            f"Repeats share one excerpt per bundle. Because clean controls have no required links, the {empty} empty visibility vectors "
            "say nothing about whether the loader or configuration was present; the missing-configuration claim rests on offline deterministic "
            f"reconstruction and matching token counts, and '{alarms}' reflects two excerpts repeated three times."
        ),
        "roc": "\n".join(
            [
                "| Pool and target | Source | Snap | Source minus Snap | Valid draws |",
                "|---|---:|---:|---:|---:|",
                *[
                    f"| {'All' if r['pool'] == 'pooled' else 'Full'}, {'class' if r['target'] == 'defect_true' else 'localization'} | "
                    + " | ".join(
                        f"[{r[k]['ci'][0]:.4f}, {r[k]['ci'][1]:.4f}]".replace("-", "−")
                        for k in ("source", "snap", "delta")
                    )
                    + f" | {r['valid']}/{n_draws} |"
                    for r in auc
                ],
            ]
        ),
    }
    spar = {
        "model": description,
        "verifier": verifier,
        "paired": (
            "Paired link-recall intervals favor Consensus over both alternatives and Single over Retrieval."
            if all(p["ci"][0] > 0 for p in pairs)
            else "; ".join(p["verdict"] for p in pairs) + "."
        ),
        "limits": (
            f"One loss costs {100 / 40:.1f}–{100 / 30:.1f} pp. At 30 and 40 pairs, the exact one-sided 95% Clopper–Pearson upper bounds "
            f"are {upper_loss(0, 30):.2%} and {upper_loss(0, 40):.2%} for zero losses, "
            f"{upper_loss(1, 30):.2%} and {upper_loss(1, 40):.2%} for one, respectively."
        ),
        "tails": (
            f"Removing five alarms with none added gives p = {decision(40, 0, 5, 0, 5)['mcnemar']:.5f}; "
            f"removing four gives {decision(40, 0, 4, 0, 6)['mcnemar']:.4f}."
        ),
    }
    return tex, forum, spar
