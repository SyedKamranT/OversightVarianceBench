"""Deterministic sampling and blank, editable human-coding sheets."""

from collections import Counter
import csv
import io
import json
import random
import re

from .tables import SCALES

SEED = 20261220
SIZE = 30
NAME = "residual_sample_30"
LABELS = ("paraphrase", "merged_lines", "comment_edit", "invented_or_wrong_code", "other")


def sample(errors):
    cells = [(name, scale) for name in ("retrieval", "single", "consensus") for scale in SCALES]
    population = {cell: [] for cell in cells}
    for i, e in enumerate(errors):
        if e["subtype"] == "paraphrase_or_other":
            population[e["strategy"], e["scale"]].append(i)
    total = sum(map(len, population.values()))
    if total != 169:
        raise ValueError("Residual population changed")
    quotas = {c: divmod(SIZE * len(population[c]), total) for c in cells}
    # Stable ties use strategy order above, then increasing scale.
    extra = sorted(cells, key=lambda c: -quotas[c][1])[: SIZE - sum(q for q, _ in quotas.values())]
    rng = random.Random(SEED)
    allocation, indices = [], []
    for c in cells:
        number = quotas[c][0] + int(c in extra)
        allocation.append(
            dict(strategy=c[0], scale=SCALES[c[1]], population=len(population[c]), sample=number)
        )
        indices.extend(rng.sample(population[c], number))
    return dict(seed=SEED, allocation=allocation, indices=indices)


def sheets(rev):
    draw = rev["residual_sample"]
    md = [
        f"# Residual coding sheet · seed {draw['seed']}",
        "Single coder, unblinded. Enter a label after `[ ] code:` here or in the CSV code column. "
        "Suggested labels: " + ", ".join(LABELS) + ".",
        "Largest remainders; ties follow the cell order below. Sampling without replacement.",
        "| Strategy | Scale | Population | Sample |\n|---|---|---:|---:|\n"
        + "\n".join(
            f"| {v['strategy']} | {v['scale']} | {v['population']} | {v['sample']} |"
            for v in draw["allocation"]
        ),
    ]
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        [
            "id",
            "seed",
            "strategy",
            "scale",
            "population",
            "sample",
            "bundle",
            "repeat",
            "role",
            "candidate",
            "span",
            "location",
            "quoted_text",
            "source_text",
            "code",
        ]
    )
    for i in draw["indices"]:
        e = rev["text_differs"][i]
        name, scale = e["strategy"], SCALES[e["scale"]]
        cell = next(c for c in draw["allocation"] if (c["strategy"], c["scale"]) == (name, scale))
        loc = f"{e['path']}:{e['start']}-{e['end']}"
        ident = f"R{i:03d}"
        writer.writerow(
            [
                ident,
                draw["seed"],
                name,
                scale,
                cell["population"],
                cell["sample"],
                e["bundle"],
                e["repeat"],
                e["role"],
                e["candidate"],
                e["span"],
                loc,
                e["excerpt"],
                e["source"],
                "",
            ]
        )
        md.extend(
            [
                f"## {ident} · {name} · {scale}",
                f"Bundle `{e['bundle']}`, repeat {e['repeat']}, role `{e['role']}`, "
                f"candidate {e['candidate']}, span {e['span']} · `{loc}`",
                (
                    "Quoted text:\n\n```text\n" + e["excerpt"] + "\n```"
                    if e["excerpt"].strip()
                    else "Quoted text (JSON string; whitespace only): `" + json.dumps(e["excerpt"]) + "`"
                ),
                "Source text:\n\n```text\n" + e["source"] + "\n```",
                "[ ] code:",
            ]
        )
    return {"md": "\n\n".join(md) + "\n", "csv": buf.getvalue()}


def labels_and_content(text, ext):
    if ext == "md":
        keys = re.findall(r"^## (R\d+) ·", text, re.M)
        values = re.findall(r"^\[[ xX]\] code:([^\n]*)$", text, re.M)
        blank = re.sub(r"^\[[ xX]\] code:[^\n]*$", "[ ] code:", text, flags=re.M)
    else:
        header, *rows = csv.reader(io.StringIO(text))
        keys = [v[0] for v in rows]
        values = [v[-1] for v in rows]
        buf = io.StringIO(newline="")
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(header)
        w.writerows([*v[:-1], ""] for v in rows)
        blank = buf.getvalue()
    if len(set(keys)) != SIZE or len(keys) != SIZE or len(values) != SIZE:
        raise ValueError("Missing or duplicate coding items")
    return dict(zip(keys, map(str.strip, values), strict=True)), blank


def read_labels(folder):
    labels = {}
    for ext in ("md", "csv"):
        raw = (folder / f"{NAME}.{ext}").read_text(encoding="utf-8-sig")
        codes, _ = labels_and_content(raw, ext)
        if labels and labels.keys() != codes.keys():
            raise ValueError("Coding IDs disagree")
        for key, code in codes.items():
            if code and (code not in LABELS or labels.get(key) not in (None, "", code)):
                raise ValueError(f"Unknown or conflicting code: {key}")
            labels[key] = code or labels.get(key, "")
    return Counter(v for v in labels.values() if v)


def write_sheets(rev, folder):
    for ext, template in sheets(rev).items():
        path = folder / f"{NAME}.{ext}"
        if not path.exists():
            path.write_text(template, encoding="utf8", newline="\n")
        elif labels_and_content(path.read_text(encoding="utf-8-sig"), ext)[1] != template:
            raise ValueError(f"Refusing to overwrite edited coding sheet: {path}")
    read_labels(folder)
