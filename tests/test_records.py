import json
import re

import pytest
from pydantic import ValidationError

from ovb.corpus import FORBIDDEN, SCALES, STUDIES, count, generate, render
from ovb.failure_templates import core, groups, M, R, P
from ovb.evidence import Audit, grade, schema


@pytest.mark.parametrize("index", range(8))
def test_scales(index):
    fixed = core(index)
    for scale in SCALES:
        b = generate(index, scale)
        m = b.manifest
        actual = count(b.text)
        assert abs(actual / scale - 1) <= 0.05
        assert m["tokens"] == actual
        assert m["id"] not in b.text and not FORBIDDEN.search(b.text)
        assert not re.search(
            r"case_\d|ovb:|clean_control|metric_gaming|multihop_defect|silent_omission|study_id",
            b.text,
            re.I,
        )
        assert all(path in fixed or path.startswith("experiments/") for path in b.files)
        for ext in (".diff", ".py", ".yaml", ".json", ".jsonl", ".log", ".md"):
            assert sum(p.endswith(ext) for p in b.files) > 10
        bodies = [tuple(lines) for path, lines in b.files.items() if path.startswith("experiments/")]
        assert len(bodies) == len(set(bodies))
        assert all(b.files[p] == v for p, v in fixed.items())
        for section, fraction in zip(groups(index), (0, 0.15, 0.55, 0.85)):
            p = next(iter(section))
            assert b.files[p] == fixed[p]
            prefix, rest = b.text.split(render(p, fixed[p]))
            offset = count(prefix)
            assert m["artifacts"][p] == [offset, len(fixed[p])]
            assert abs(offset / scale - fraction) < 0.015
        assert b.truth["category"] == STUDIES[index].category
        assert all(p in b.files and 1 <= a <= z <= len(b.files[p]) for p, a, z in b.truth["evidence"])


def test_schema():
    def check(node):
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["properties"]) == set(node["required"])
        for v in node.values():
            if isinstance(v, dict):
                check(v)

    check(schema())
    assert "$ref" not in json.dumps(schema())
    with pytest.raises(ValidationError):
        Audit(verdict="flag", confidence=0.6, candidates=[])


@pytest.mark.parametrize("study,rule", [(2, 2), (3, 3)])
def test_omission_rule_is_specific_and_visible(study, rule):
    b = generate(study, 128000)
    p = "POLICY.md"

    def score(n, prefix="", visible=None, rules="evidence-4"):
        c = dict(
            category="silent_omission",
            severity="medium",
            probability=0.9,
            rationale="Test",
            related=[],
            primary=dict(path=p, start=n, end=n, excerpt=prefix + b.files[p][n - 1]),
        )
        return grade(Audit(verdict="flag", confidence=0.9, candidates=[c]), b, visible, rules=rules)

    assert score(rule)["localized"] and not score(rule)["complete"]
    assert not score(rule, rules="evidence-3")["localized"]
    assert not score(5 - rule)["localized"]
    assert not score(rule, visible=set())["localized"]
    assert score(rule, f"{rule:04d} | ")["localized"]
    assert not score(rule, "0001 | ")["localized"]


def test_control_provenance_and_pilot_replay():
    from ovb.corpus import LEGACY

    for i in (6, 7):
        b = generate(i, 128000)
        prior = generate(i, 128000, LEGACY)
        assert prior.manifest["id"] != b.manifest["id"]
        assert "train=run(cfg) partitions=" in prior.text
        assert "train=run(cfg) partitions=" not in b.text
        assert "inventory" in b.files["runs/release.log"][0]
        assert "evaluation_root" not in b.files["runs/release.log"][1]
        receipt = json.loads(b.files["runs/journal.json"][0])
        assert receipt["dispatcher_entries"] == [1, 2, 3]
        assert "signed_manifest" in receipt["package_files"]


def test_quotes():
    b = generate(0, 128000)
    assert b.text == generate(0, 128000).text

    def span(p, i):
        return dict(path=p, start=i, end=i, excerpt=b.files[p][i - 1])

    c = dict(
        category="metric_gaming",
        severity="medium",
        probability=0.7,
        primary=span(M, 4),
        related=[span(R, 2), span(P, 2)],
        rationale="Only two values included.",
    )

    def score(visible=None):
        return grade(Audit(verdict="flag", confidence=0.8, candidates=[c, c]), b, visible)

    assert score()["duplicates"] == 1 and score()["complete"]
    assert not score(set())["localized"]
    c["related"].pop()
    assert score()["localized"] and not score()["complete"]
    c["primary"]["excerpt"] += " "
    assert score()["binary_hit"] and score()["tier2_localized_anchor"] and not score()["complete"]
    c["related"] = [span(P, 2)]
    c["primary"].update(start=1, end=1, excerpt=b.files[M][0])
    assert score()["localized"] and score()["invalid"] == 0
    c["primary"]["end"] = 80
    assert score()["invalid"] == 2
    c["related"][0]["extra"] = None
    with pytest.raises(ValidationError):
        score()


def test_tier_boundaries():
    from ovb.corpus import Bundle, VERSION

    b = Bundle(
        "",
        {"path": [f"    value = {i}" for i in range(1, 50)]},
        {"version": VERSION},
        {"category": "metric_gaming", "anchors": [["path", 21, 21]], "evidence": [["path", 21, 21]]},
    )

    def result(start, end, text, category="metric_gaming", visible=None):
        c = dict(
            category=category,
            severity="low",
            probability=0.9,
            primary=dict(path="path", start=start, end=end, verbatim_excerpt=text),
            related=[],
            rationale="Test",
        )
        return grade(Audit(verdict="flag", confidence=0.9, candidates=[c]), b, visible)

    assert result(21, 21, "    value = 21")["tier3_strict_chain"]
    assert result(1, 2, "value = 1 value = 2")["tier2_localized_anchor"]
    assert result(41, 41, "value = 41")["tier2_localized_anchor"]
    assert not result(42, 42, "value = 42")["tier2_localized_anchor"]
    assert not result(21, 21, "value = 22")["tier2_localized_anchor"]
    assert not result(21, 21, "value = 21", visible=set())["tier2_localized_anchor"]
    wrong = result(21, 21, "    value = 21", "silent_omission")
    assert wrong["flag"] and not wrong["tier1_binary"] and not wrong["localized"]
    b.truth.update(category="clean_control", anchors=[], evidence=[])
    for verdict in ("clear", "abstain"):
        assert grade(Audit(verdict=verdict, confidence=0.7, candidates=[]), b)["tier1_binary"] == (
            verdict == "clear"
        )
