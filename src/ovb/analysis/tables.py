"""Small, standalone booktabs fragments. Requires graphicx and booktabs."""

SCALES = {128000: "128K", 512000: "512K", 1000000: "1M", 2000000: "2M"}


def fmt(value):
    if value is None:
        return "NA"
    if isinstance(value, float):
        return f"{0.0 if abs(value) < 0.00005 else value:.4f}"
    return str(value)


def tex(value):
    special = {c: "\\" + c for c in "_%#$&{}"}
    special.update({"\\": r"\textbackslash{}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"})
    return "".join(special.get(c, c) for c in fmt(value))


def table(folder, name, columns, records):
    return panels(folder, name, [(columns, records)])


def panels(folder, name, blocks):
    """Stack independent booktabs panels in a single input fragment."""
    folder.mkdir(exist_ok=True, parents=True)
    fragments, markdown = zip(
        *(render_table(name, cols, rows, compact=i > 0) for i, (cols, rows) in enumerate(blocks))
    )
    path = folder / f"{name}.tex"
    content = "\n\\par\\medskip\n".join(fragments) + "\n"
    if not path.exists() or path.read_bytes() != content.encode():
        path.write_text(content, encoding="utf8", newline="\n")
    return "\n\n".join(markdown)


def render_table(name, columns, records, compact=False):
    data = [[fmt(v) for v in record] for record in records]
    if any(len(row) != len(columns) for row in data):
        raise ValueError(f"Ragged table: {name}")
    lines = [
        r"% Requires \usepackage{booktabs,graphicx}",
        r"\begingroup",
        r"\small\setlength{\tabcolsep}{4pt}\renewcommand{\arraystretch}{1.12}",
    ]
    # Keep the short supplemental panels centered without magnifying their text.
    box = (
        r"\centering\resizebox{.64\linewidth}{!}{%"
        if compact
        else r"\noindent\resizebox{\linewidth}{!}{%"
    )
    for start in range(0, max(len(data), 1), 24):
        if start:
            lines.append(r"\par\medskip")
        lines.extend(
            [
                box,
                r"\begin{tabular}{@{}l" + "r" * (len(columns) - 1) + r"@{}}",
                r"\toprule",
                " & ".join(map(tex, columns)) + r" \\",
                r"\midrule",
            ]
        )
        lines.extend(" & ".join(map(tex, row)) + r" \\" for row in data[start : start + 24])
        lines.extend([r"\bottomrule", r"\end{tabular}%", "}"])
    if compact:
        lines.append(r"\par")
    lines.append(r"\endgroup")
    markdown = "\n".join(
        "| " + " | ".join(row) + " |" for row in [columns, ["---"] * len(columns), *data]
    )
    return "\n".join(lines), markdown


def source_table(folder, stats):
    columns = [
        "Pool",
        "Target",
        "N",
        *[
            f"{model} {metric}"
            for model in ("Source", "Snap 1.3")
            for metric in ("ECE", "Brier", "ROC-AUC", "PR-AUC")
        ],
    ]
    return table(
        folder,
        "table_source_vs_snap",
        columns,
        [
            [
                name,
                target,
                base[target]["snap"]["n"],
                *[
                    base[target][model][metric]
                    for model in ("source", "snap")
                    for metric in ("ece", "brier", "roc_auc", "pr_auc")
                ],
            ]
            for name, base in {"pooled": stats["pooled_gate"], **stats["gates"]}.items()
            for target in ("defect_true", "tier2_localized_anchor")
        ],
    )
