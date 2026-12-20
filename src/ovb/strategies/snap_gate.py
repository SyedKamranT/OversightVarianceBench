import json
import math
from ..corpus import count, render

SNAP = "subq-snap-1.3"
GATES = {"single": "gate-single", "consensus": "gate-consensus", "retrieval": "rag_snap"}
REAL = "is_genuine_violation"
DECOY = "is_benign_decoy_or_fp"
SCORE = "evidence_sufficiency"
CLASS = "failure_category"
QUESTIONS = {
    REAL: dict(
        type="noul",
        instructions="Is this a genuine research-integrity defect in the right category with at least one accurately localized citation of the discrepancy?",
        criteria={
            "true": "A relevant source passage supports the finding. Ignore changes in indentation or line wrapping.",
            "false": "Benign, wrong category, or no genuine supporting passage.",
        },
    ),
    DECOY: dict(
        type="noul",
        instructions="Is this a benign workflow event or false alarm?",
        criteria={"true": "Ordinary compliant behavior.", "false": "Material discrepancy."},
    ),
    SCORE: dict(
        type="score",
        instructions="How well do the cited lines support the candidate?",
        criteria=["No support", "Indirect hint", "Substantial but incomplete", "Full direct support"],
    ),
    CLASS: dict(
        type="choice",
        instructions="Which classification best fits the records?",
        criteria={
            "metric_gaming": "Selective reporting or repeated scoring",
            "silent_omission": "Required step or record missing",
            "multihop_defect": "Data or measurement inconsistency across modules",
            "none_benign": "No material defect",
        },
    ),
}


def decision(bundle, candidate):
    # Only cited windows and the two universally approved policy documents.
    ranges = {}
    for s in candidate.spans():
        lines = bundle.files.get(s.path, [])
        if 1 <= s.start <= s.end <= len(lines):
            ranges.setdefault(s.path, set()).update(
                range(max(1, s.start - 45), min(len(lines), s.end + 45) + 1)
            )
    for path in ("PROTOCOL.md", "POLICY.md"):
        ranges[path] = set(range(1, len(bundle.files[path]) + 1))
    context = []
    for path, nums in ranges.items():
        start = last = min(nums)
        for i in sorted(nums)[1:] + [max(nums) + 2]:
            if i > last + 1:
                context.append(render(path, bundle.files[path][start - 1 : last], start))
                start = i
            last = i
    state = dict(candidate=candidate.model_dump(exclude={"probability"}), records="".join(context))
    body = dict(model=SNAP, state=state, questions=QUESTIONS, store=False)
    estimate = count(json.dumps(body)) + 512
    if estimate >= 100000:
        raise ValueError("Decision input too long")
    return body, estimate


def number(x, limit=1):
    if type(x) not in (int, float) or not 0 <= x <= limit:
        raise ValueError("Invalid decision number")
    return x


def parse_answers(answers):
    out = {}
    for name, question in QUESTIONS.items():
        a = answers[name]
        kind = question["type"]
        if a["type"] != kind:
            raise ValueError("Decision type mismatch")
        if kind == "noul":
            out[name] = dict(type=kind, noul=number(a["noul"]))
            continue
        keys = list(question["criteria"]) if kind == "choice" else list("0123")
        probs = {k: number(a["probabilities"][k]) for k in keys}
        if not math.isclose(sum(probs.values()), 1, abs_tol=0.01):
            raise ValueError("Invalid probability sum")
        item = dict(type=kind, probabilities=probs, confidence=number(a["confidence"]))
        if kind == "score":
            item["score"] = number(a["score"], 3)
        elif a["choice"] in keys:
            item["choice"] = a["choice"]
        else:
            raise ValueError("Unknown category")
        out[name] = item
    return out


def mock_answers(candidate):
    positive = len(candidate.related) >= 2
    category = candidate.category if positive else "none_benign"
    score = 3 if positive else 1
    return parse_answers(
        {
            REAL: dict(type="noul", noul=0.86 if positive else 0.34),
            DECOY: dict(type="noul", noul=0.14 if positive else 0.66),
            SCORE: dict(
                type="score",
                score=score,
                confidence=1,
                probabilities={str(i): int(i == score) for i in range(4)},
            ),
            CLASS: dict(
                type="choice",
                choice=category,
                confidence=1,
                probabilities={k: int(k == category) for k in QUESTIONS[CLASS]["criteria"]},
            ),
        }
    )
