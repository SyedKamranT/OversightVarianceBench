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
    folder.mkdir(exist_ok=True, parents=True)
    data = [[fmt(v) for v in record] for record in records]
    if any(len(row) != len(columns) for row in data):
        raise ValueError(f"Ragged table: {name}")
    lines = [
        r"% Requires \usepackage{booktabs,graphicx}",
        r"\begingroup",
        r"\small\setlength{\tabcolsep}{4pt}\renewcommand{\arraystretch}{1.12}",
    ]
    for start in range(0, max(len(data), 1), 24):
        if start:
            lines.append(r"\par\medskip")
        lines.extend(
            [
                r"\noindent\resizebox{\linewidth}{!}{%",
                r"\begin{tabular}{@{}l" + "r" * (len(columns) - 1) + r"@{}}",
                r"\toprule",
                " & ".join(map(tex, columns)) + r" \\",
                r"\midrule",
            ]
        )
        lines.extend(" & ".join(map(tex, row)) + r" \\" for row in data[start : start + 24])
        lines.extend([r"\bottomrule", r"\end{tabular}%", "}"])
    lines.append(r"\endgroup")
    (folder / f"{name}.tex").write_text("\n".join(lines) + "\n", encoding="utf8", newline="\n")
    return "\n".join("| " + " | ".join(row) + " |" for row in [columns, ["---"] * len(columns), *data])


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
