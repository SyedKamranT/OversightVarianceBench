"""Paper figures, with explicit coverage and fixed-size export canvases."""

import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", str(Path(".cache/mpl").resolve()))
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm
from matplotlib.lines import Line2D
import numpy as np

from ..prompts import STRATEGIES
from .tables import SCALES

INK = "#182C40"
BLUE, ORANGE = "#0072B2", "#D55E00"
COLORS = ["#222222", BLUE, ORANGE, "#009E73", "#CC79A7", "#E69F00"]
NAMES = ["Retrieval", "Single", "Consensus", "Single + Snap", "Consensus + Snap", "RAG + Snap"]
MARKERS = "os^DvP"
PAIRS = [(0, 5), (1, 3), (2, 4)]
STYLE = {
    "font.size": 10,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.titleweight": "bold",
    "axes.titlepad": 10,
    "axes.edgecolor": "#9BA9B4",
    "text.color": INK,
    "axes.labelcolor": INK,
    "xtick.color": INK,
    "ytick.color": INK,
    "pdf.fonttype": 42,
    "axes.axisbelow": True,
}


def annotation(cell, field):
    if not cell or not cell["n"]:
        return "no pairs"
    a, b = cell["misses"]
    n = cell["n"]
    value = cell[field]
    if a in (0, n) or b in (0, n):
        counts = f"{a}/{n} miss" if a == b else f"{a}/{n} · {b}/{n}"
        return counts if value is None else f"{value:.2f}\n{counts}"
    return f"{value:.2f}\nn={n}"


def save(fig, out, name, banner):
    if banner.startswith("MOCK"):
        fig.text(0.99, 0.997, "SIMULATED", ha="right", va="top", color=ORANGE, fontsize=8)
    fig.savefig(out / f"{name}.pdf", metadata={"CreationDate": None, "ModDate": None, "Title": banner})
    fig.savefig(out / f"{name}.png", dpi=300)
    plt.close(fig)


def points(ax, x, ys, intervals, i, **kwargs):
    color = COLORS[i]
    line = ax.plot(
        x,
        [np.nan if y is None else y for y in ys],
        color=color,
        marker=MARKERS[i],
        markerfacecolor="white" if i >= 3 else color,
        ms=5,
        markeredgewidth=1.25,
        lw=1.55,
        label=NAMES[i],
        **kwargs,
    )[0]
    for u, (lo, hi) in zip(x, intervals):
        if lo is not None:
            ax.vlines(u, lo, hi, color=color, lw=1, alpha=0.85)
            ax.scatter([u, u], [lo, hi], marker="_", color=color, s=18)
    return line


def paired_figure(results, stats, variance):
    scales = sorted({s for v in results for s in v["strata"]["scale"]})
    fig, axes = plt.subplots(1, 2, figsize=(10.6, 4.55))
    fig.subplots_adjust(left=0.065, right=0.985, top=0.78, bottom=0.225, wspace=0.18)
    handles = []
    for j, ax in enumerate(axes):
        for slot, i in enumerate(k for pair in PAIRS for k in pair):
            v = results[i]
            if j == 1 and variance:
                data = v["streak"]
                x = np.array(list(data)) + 0.041 * (slot - 2.5)
                ax.plot(x, [r["independent"] for r in data.values()], ls="--", color=COLORS[i], lw=1.1)
                points(
                    ax, x, [r["observed"] for r in data.values()], [r["ci"] for r in data.values()], i
                )
                ax.set(xticks=list(data), xlabel="First k repeats", title="B   At least one Tier 1 miss")
            else:
                metric = "jaccard" if variance else ("localized", "false_alarm")[j]
                cells = [v["strata"]["scale"].get(s, {}) for s in scales]
                x = np.arange(len(scales)) + 0.055 * (slot - 2.5)
                ci = [
                    c.get("jaccard_ci", (None, None))
                    if variance
                    else c.get("ci", {}).get(metric, (None, None))
                    for c in cells
                ]
                handle = points(ax, x, [c.get(metric) for c in cells], ci, i)
                if j == 0:
                    handles.append(handle)
                title = (
                    "A   Pairwise finding Jaccard"
                    if variance
                    else ("A   Tier 2 localized recall", "B   Clean false-alarm rate")[j]
                )
                ax.set(
                    xticks=range(len(scales)),
                    xticklabels=[SCALES[s] for s in scales],
                    xlabel="Context target",
                    title=title,
                )
        ax.set(ylim=(-0.055, 1.055), yticks=np.linspace(0, 1, 6))
        ax.grid(axis="y", color="#DFE6EB", lw=0.7)
    fig.legend(
        handles=handles,
        loc="upper center",
        bbox_to_anchor=(0.52, 0.99),
        ncol=6,
        columnspacing=1.4,
        handlelength=1.5,
        frameon=False,
        fontsize=9.2,
    )
    kept = sum(v["retained"] for v in stats["gates"].values())
    total = stats["pooled_gate"]["snap"]["n"]
    note = (
        "Dashed: independence reference. Bars: 95% scenario bootstrap intervals. Only observed repeat pairs contribute."
        if variance
        else f"Snap retained {kept}/{total} candidates. Gated and source rates coincide; markers are offset for visibility."
        if all(
            results[i][key] == results[j][key] for i, j in PAIRS for key in ("localized", "false_alarm")
        )
        else f"Snap retained {kept}/{total} candidates. Markers are offset for visibility."
    )
    fig.text(
        0.52,
        0.031,
        note + ("" if variance else " Bars: 95% scenario bootstrap CIs."),
        ha="center",
        fontsize=9,
    )
    return fig


def heatmaps(stats):
    fig, axes = plt.subplots(2, 3, figsize=(11.5, 7.65))
    fig.subplots_adjust(left=0.148, right=0.99, top=0.93, bottom=0.227, hspace=0.4, wspace=0.065)
    cmap = LinearSegmentedColormap.from_list("paired", [ORANGE, "#FEFEFE", BLUE])
    cmap.set_bad("#E7EDF2")
    names = {
        "ALL POSITIVE": "All positive",
        "silent_omission": "Omission",
        "metric_gaming": "Metric gaming",
        "multihop_defect": "Multihop",
    }
    images = {}
    for (i, j), ax in np.ndenumerate(axes):
        tier = list(stats["error_panels"])[i]
        src = stats["error_panels"][tier]["single" if j == 2 else "specialists"]
        field = ("phi", "kappa", "miss_ratio")[j]
        pairs = sorted({p for cat in src.values() for p in cat})
        if not pairs:
            ax.set_axis_off()
            ax.text(0.5, 0.5, "No matched pairs", ha="center")
            continue
        arr = np.array([[row.get(p, {}).get(field) for p in pairs] for row in src.values()], dtype=float)
        norm = TwoSlopeNorm(1, 0, 3) if j == 2 else TwoSlopeNorm(0, -1, 1)
        images[j] = ax.imshow(arr, cmap=cmap, norm=norm, aspect="auto", interpolation="nearest")
        for r, c in np.ndindex(arr.shape):
            value = annotation(src[list(src)[r]].get(pairs[c]), field)
            ax.text(
                c,
                r,
                value,
                ha="center",
                va="center",
                linespacing=1.23,
                fontsize=10,
                color="white" if norm(arr[r, c]) > 0.86 else INK,
            )
        ax.set(
            xticks=range(len(pairs)),
            yticks=range(len(src)),
            xticklabels=[p if j == 2 else " / ".join(x[0].upper() for x in p.split("/")) for p in pairs],
            yticklabels=[names.get(x, x) for x in src] if j == 0 else [],
            title=("Specialist φ", "Specialist κ", "Single miss ratio")[j],
        )
        ax.set_xticks(np.arange(0.5, len(pairs) - 0.5), minor=True)
        ax.set_yticks(np.arange(0.5, len(src) - 0.5), minor=True)
        ax.grid(which="minor", color="#C8D4DD", lw=0.65)
        ax.tick_params(which="both", length=0, pad=6)
        if j == 0:
            ax.set_ylabel(("T1  ·  Class", "T2  ·  Citation")[i], weight="bold", labelpad=11)
    for j, rect, ticks, labels, title in [
        (
            0,
            [0.208, 0.135, 0.415, 0.016],
            [-1, -0.5, 0, 0.5, 1],
            ["−1.0", "−0.5", "0.0", "+0.5", "+1.0"],
            "Specialists · φ and κ",
        ),
        (
            2,
            [0.738, 0.135, 0.231, 0.016],
            [0, 0.5, 1, 2, 3],
            ["0.0", "0.5", "1.0", "2.0", "3.0+"],
            "Single · ratio (1 = independence)",
        ),
    ]:
        if j in images:
            bar = fig.colorbar(images[j], cax=fig.add_axes(rect), orientation="horizontal")
            bar.set_ticks(ticks, labels=labels)
            bar.ax.set_xlabel(title, fontsize=9.5)
            bar.outline.set_visible(False)
    fig.text(
        0.54,
        0.019,
        "M = metrics   ·   P = protocol   ·   C = consistency     |     Gray = undefined. Constant margins show misses in pair order.",
        ha="center",
        fontsize=9,
    )
    return fig


def calibration_figure(stats, results):
    fig, axes = plt.subplots(1, 3, figsize=(13.7, 5.95))
    fig.subplots_adjust(left=0.055, right=0.985, top=0.81, bottom=0.382, wspace=0.235)
    pools = [("pooled_gate", "All"), ("full_context_gate", "Full")]
    handles = []
    for i, (metric, title) in enumerate(
        [
            ("defect_true", "A   Defect class · 10 bins"),
            ("tier2_localized_anchor", "B   Tier 2 citation · 10 bins"),
        ]
    ):
        ax = axes[i]
        ax.plot([0, 1], [0, 1], ":", color="#8696A4", lw=1)
        data = []
        for k, (pool, scope) in enumerate(pools):
            for scorer, name, col, marker in [
                ("source", "Source", BLUE, "o"),
                ("snap", "Snap 1.3", ORANGE, "^"),
            ]:
                cell = stats[pool][metric][scorer]
                curve = ax.plot(
                    [v["score"] for v in cell["bins"]],
                    [v["rate"] for v in cell["bins"]],
                    color=col,
                    ls="-" if not k else "--",
                    lw=2 if not k else 1.3,
                    marker=marker,
                    ms=7 if not k else 4,
                    mfc=col if not k else "white",
                    mew=1.1,
                )[0]
                if not i:
                    handles.append(
                        Line2D(
                            [],
                            [],
                            **{
                                key: plt.getp(curve, key)
                                for key in ("color", "ls", "marker", "mfc", "lw", "ms")
                            },
                            label=f"{scope} · {name}  (n={cell['n']})",
                        )
                    )
                data.append(
                    [
                        f"{scope} · {name}",
                        *[
                            "NA" if cell[key] is None else f"{cell[key]:.3f}"
                            for key in ("ece", "brier", "roc_auc", "pr_auc")
                        ],
                    ]
                )
        ax.set(title=title, xlim=(-0.04, 1.045), ylim=(-0.04, 1.06), xlabel="Mean candidate probability")
        if not i:
            ax.set_ylabel("Observed positive fraction")
        ax.grid(color="#E0E7ED", lw=0.65)
        tab = ax.table(
            cellText=data,
            colLabels=["Pool · scorer", "ECE", "Brier", "ROC", "PR"],
            cellLoc="right",
            colLoc="right",
            colWidths=[0.37, 0.145, 0.16, 0.16, 0.165],
            bbox=[-0.055, -0.713, 1.10, 0.445],
            edges="",
        )
        tab.auto_set_font_size(False)
        tab.set_fontsize(9.2)
        for (r, c), cell in tab.get_celld().items():
            if r == 0:
                cell.visible_edges = "B"
                cell.set_edgecolor("#ADBECA")
                cell.get_text().set_weight("bold")
            if c == 0:
                cell.get_text().set_ha("left")
                if r:
                    cell.get_text().set_color([BLUE, ORANGE][(r - 1) % 2])
    fig.legend(handles=handles, ncol=4, frameon=False, loc="upper center", bbox_to_anchor=(0.51, 0.985))
    ax = axes[2]
    frontier = sorted((v["usd"], v["localized"]) for v in results if v["frontier"])
    if frontier:
        ax.plot(*zip(*frontier), color="#788A98", lw=1.4, ls="--", zorder=1)
    dx = max(v["usd"] for v in results) * 0.018
    for i, v in enumerate(results):
        points(
            ax,
            [v["usd"] + (-dx if i < 3 else dx)],
            [v["localized"]],
            [v["ci"]["localized"]],
            i,
            ls="none",
        )
    for row, (i, j) in enumerate(PAIRS):
        for column, k in enumerate((i, j)):
            x, y = column * 0.55 - 0.025, -0.413 - row * 0.128
            ax.plot(
                x,
                y,
                marker=MARKERS[k],
                ms=6,
                color=COLORS[k],
                mfc=COLORS[k] if k < 3 else "white",
                transform=ax.transAxes,
                clip_on=False,
            )
            cost = results[k]["cost_tp"]
            ax.text(
                x + 0.035,
                y,
                (NAMES[k] if k < 3 else "+ Snap"),
                va="center",
                transform=ax.transAxes,
                fontsize=9.2,
            )
            ax.text(
                x + 0.475,
                y,
                "NA" if cost is None else f"${cost:.4f}",
                va="center",
                ha="right",
                transform=ax.transAxes,
                fontsize=9.2,
            )
    ax.text(
        0.5,
        -0.293,
        "Estimated $ / localized true positive",
        ha="center",
        weight="bold",
        transform=ax.transAxes,
        fontsize=9.5,
    )
    ax.set(
        title="C   Cost and detection frontier",
        xlabel="Standalone estimated cost (USD)",
        ylabel="Tier 2 recall",
        ylim=(0.25, 1.0) if all((v["localized"] or 0) > 0.3 for v in results) else (-0.05, 1.05),
    )
    ax.grid(axis="y", color="#E0E7ED", lw=0.65)
    fig.text(
        0.51,
        0.025,
        "All includes Retrieval. Full = Single and Consensus only. ROC and PR are areas. "
        "Dashed frontier uses observed rates with unequal coverage; markers are offset.",
        ha="center",
        fontsize=9.1,
    )
    return fig


def figures(out, banner, stats):
    out.mkdir(exist_ok=True, parents=True)
    results = [stats["strategies"][k] for k in STRATEGIES]
    with plt.rc_context(STYLE):
        save(paired_figure(results, stats, False), out, "fig1_context_decay", banner)
        save(paired_figure(results, stats, True), out, "fig2_variance_evasion", banner)
        save(heatmaps(stats), out, "fig3_correlated_errors", banner)
        save(calibration_figure(stats, results), out, "fig4_calibration_pareto", banner)
