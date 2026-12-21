"""Full-context run partition using the frozen grader one citation at a time."""

from collections import Counter

from ..evidence import Audit, covers
from ..failure_templates import Q
from ..grader import localized_anchor
from .revision import TYPES, subtype
from .tables import SCALES

OUTCOMES = (
    "t2_hit",
    "class_miss",
    "no_anchor",
    "invalid_bounds",
    "different_range",
    "altered_or_partial",
    "unclassified",
)
EDITS = ("separator", "punctuation", "truncation", "other")


def targets_anchor(span, truth):
    # Test proximity even when the proposed range will later fail bounds validation.
    return any(
        span.path == path and span.start <= end + 20 and span.end >= start - 20
        for path, start, end in truth["anchors"]
    ) or (
        truth["category"] == "silent_omission"
        and span.path == Q
        and any(covers(span, ref) for ref in truth["evidence"])
    )


def other_range(span, lines):
    """Whitespace alone is normalized for the alternative-range search."""
    tokens = span.excerpt.split()
    return bool(tokens) and any(
        (a + 1, end) != (span.start, span.end) and " ".join(lines[a:end]).split() == tokens
        for a in range(len(lines))
        for end in range(a + 1, min(a + 3, len(lines)) + 1)
    )


def span_fact(candidate, span, bundle):
    lines = bundle.files.get(span.path, ())
    near = targets_anchor(span, bundle.truth)
    bounds = 1 <= span.start <= span.end <= len(lines) and span.end - span.start <= 2
    # Isolate the span so a hit in another primary/related citation cannot leak into its result.
    isolated = candidate.model_copy(update={"primary": span, "related": []})
    hit = localized_anchor(isolated, bundle)
    elsewhere = False
    edit = None
    if near and bounds and not hit:
        tokens = span.excerpt.split()
        text_fails = not tokens or tokens != " ".join(lines[span.start - 1 : span.end]).split()
        elsewhere = other_range(span, lines)
        if text_fails and not elsewhere:
            pattern = subtype(span, lines)
            edit = EDITS[TYPES.index(pattern)] if pattern in TYPES[:3] else "other"
    return dict(near=near, bounds=bounds, hit=hit, elsewhere=elsewhere, edit=edit)


def classify(t1, facts):
    near = [f for f in facts if f["near"]]
    eligible = [f for f in near if f["bounds"]]
    if any(f["hit"] for f in facts):
        return "t2_hit", None
    if not t1:
        return "class_miss", None
    if not near:
        return "no_anchor", None
    if not eligible:
        return "invalid_bounds", None
    if any(f["elsewhere"] for f in eligible):
        return "different_range", None
    edits = {f["edit"] for f in eligible}
    for edit in EDITS:
        if edit in edits:
            return "altered_or_partial", edit
    return "unclassified", None


def derive_t2(output, bundle):
    """The observed run label is deliberately unavailable here."""
    if not bundle.truth["evidence"]:
        raise ValueError("T2 partition requires a positive bundle")
    candidates = [
        c for c in Audit.model_validate(output).candidates if c.category == bundle.truth["category"]
    ]
    facts = [span_fact(c, s, bundle) for c in candidates for s in c.spans()]
    return classify(bool(candidates), facts)


def checked_run(row, bundle):
    outcome, edit = derive_t2(row["output"], bundle)
    observed = row["grade"]["tier2_localized_anchor"]
    predicted = outcome == "t2_hit"
    if predicted != observed or (outcome != "class_miss") != row["grade"]["tier1_binary"]:
        raise AssertionError(
            f"{row['strategy']} {row['bundle']} repeat {row['repeat']}: derived {outcome} "
            f"(T2={predicted}), ledger T1={row['grade']['tier1_binary']} T2={observed}"
        )
    return dict(
        strategy=row["strategy"],
        scale=row["scale"],
        bundle=row["bundle"],
        repeat=row["repeat"],
        outcome=outcome,
        edit=edit,
    )


def failure_counts(runs):
    rows = []
    for name in ("single", "consensus"):
        for scale in (*SCALES, None):
            group = [r for r in runs if r["strategy"] == name and scale in (None, r["scale"])]
            categories = Counter(r["outcome"] for r in group)
            edits = Counter(r["edit"] for r in group if r["edit"] is not None)
            if (
                sum(categories[k] for k in OUTCOMES) != len(group)
                or sum(edits[k] for k in EDITS) != categories["altered_or_partial"]
            ):
                raise AssertionError(f"Incomplete T2 partition for {name} at {scale}")
            rows.append(
                dict(
                    strategy=name,
                    scale=SCALES.get(scale, "pooled"),
                    n=len(group),
                    **{k: categories[k] for k in OUTCOMES},
                    **{k: edits[k] for k in EDITS},
                )
            )
    return rows
