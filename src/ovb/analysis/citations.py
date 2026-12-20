"""Post hoc formatting diagnostic only. Never change a recorded grade or gate."""

from collections import Counter, defaultdict
from ..corpus import generate
from ..prompts import retrieve
from ..evidence import Audit, valid, covers


def compare(span, files, visible):
    if valid(span, files, visible):
        return "exact"
    lines = files.get(span.path, [])
    if not (1 <= span.start <= span.end <= len(lines) and span.end - span.start <= 2):
        return "invalid_bounds"
    if visible is not None and not all(
        (span.path, i) in visible for i in range(span.start, span.end + 1)
    ):
        return "unseen"
    source = "\n".join(lines[span.start - 1 : span.end])
    if source.split() == span.excerpt.split():
        return "whitespace_only"
    return "different_text"


def sensitivity(rows):
    grouped = defaultdict(list)
    for r in rows:
        if r.get("strategy") and r["status"] == "ok":
            grouped[r["study"], r["scale"]].append(r)
    summary = defaultdict(Counter)
    for (study, scale), subset in grouped.items():
        b = generate(study, scale, subset[0]["version"])
        visible = retrieve(b)[1]
        for r in subset:
            if r["digest"] != b.manifest["digest"]:
                raise ValueError("Cannot reconstruct citation source")
            counts = summary[r["strategy"]]
            counts["positive_runs"] += int(bool(b.truth["anchors"]))
            counts["exact_localized"] += int(
                any(c.get("exact_localized", c["localized"]) for c in r["grade"]["candidates"])
            )
            hits = []
            for c in Audit.model_validate(r["output"]).candidates:
                spans = c.spans()
                checks = [
                    compare(s, b.files, visible if r["strategy"] in ("retrieval", "rag_snap") else None)
                    for s in spans
                ]
                counts.update(checks)
                good = [k in ("exact", "whitespace_only") for k in checks]
                hits.append(
                    c.category == b.truth["category"]
                    and good[0]
                    and any(
                        ok and covers(s, ref) for s, ok in zip(spans, good) for ref in b.truth["anchors"]
                    )
                )
            counts["whitespace_localized"] += int(any(hits))
    return dict(summary)
