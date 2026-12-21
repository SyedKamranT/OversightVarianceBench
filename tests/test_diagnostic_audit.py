"""Offline cross-checks against the observed records-3 candidates and run flags."""

from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from ovb.analysis import revision
from ovb.analysis.diagnostics import audit_tables
from ovb.analysis.forensics import judge_counts
from ovb.analysis.localization import checked_run, derive_t2, failure_counts
from ovb.analysis.records import priority_rows
from ovb.evidence import Audit
from ovb.failure_templates import core
from ovb.strategies.snap_gate import GATES


@pytest.fixture(scope="module")
def results():
    return {
        (r["bundle"], r["repeat"], r["strategy"]): r
        for r in priority_rows()
        if "strategy" in r and r["status"] == "ok"
    }


@pytest.fixture(scope="module")
def calibration(results):
    roc, brier = revision.calibration_audit(results)
    published = json.loads(Path("paper_artifacts/diagnostics.json").read_bytes())
    assert roc == published["revision"]["auc"]
    return brier


def test_roc_mismatch_stops_before_any_brier(results, monkeypatch):
    monkeypatch.setitem(revision.PUBLISHED_ROC, ("full", "tier2_localized_anchor"), "changed")
    monkeypatch.setattr(revision, "brier_cell", lambda *args: pytest.fail("Brier ran before ROC checks"))
    with pytest.raises(AssertionError, match="ROC mismatch.*full.*tier2"):
        revision.calibration_audit(results)


def test_brier_explicit_resampling(calibration, results):
    """Expand candidates by study, fit a constant prediction and score it like the other forecasts."""
    draws = np.random.default_rng(213).integers(8, size=(2000, 8))
    assert len(calibration) == 4
    for cell in calibration:
        groups = [[] for _ in range(8)]
        for (bid, rep, name), row in results.items():
            if name not in GATES or (name == "retrieval" and cell["pool"] == "full"):
                continue
            scores = results[bid, rep, GATES[name]]["scores"]
            for c, g, snap in zip(
                row["output"]["candidates"], row["grade"]["candidates"], scores, strict=True
            ):
                groups[row["study"]].append((g[cell["target"]], c["probability"], snap))
        groups = [np.asarray(group, dtype=float).reshape(-1, 3) for group in groups]

        def losses(indices):
            y, a, b = np.concatenate([groups[i] for i in indices]).T
            if not y.any() or y.all():
                return None
            return [((y - prediction) ** 2).mean() for prediction in (y.mean(), a, b)]

        actual = np.concatenate(groups)
        assert (len(actual), actual[:, 0].sum()) == (cell["n"], cell["positives"])
        observed = losses(range(8))
        assert observed == pytest.approx([cell[k] for k in ("constant", "source", "snap")], abs=1e-12)
        samples = np.array([v for draw in draws if (v := losses(draw)) is not None])
        assert len(samples) == cell["valid"] == cell["draws"] == 2000
        for key, i, j in (("constant_source", 0, 1), ("constant_snap", 0, 2), ("snap_source", 2, 1)):
            assert cell[key]["value"] == pytest.approx(observed[i] - observed[j], abs=1e-12)
            ci = np.percentile(samples[:, i] - samples[:, j], [2.5, 97.5])
            assert cell[key]["ci"] == pytest.approx(ci, abs=1e-12)


def test_degenerate_draws_and_zero_endpoints():
    y = np.arange(218) < 193
    weights = np.stack([np.ones(218, int), y, ~y, np.ones(218, int)])
    cell = revision.brier_cell("pooled", "defect_true", y, y.astype(float), (~y).astype(float), weights)
    assert (cell["valid"], cell["draws"]) == (1, 3)
    assert cell["snap_source"]["ci"] == [1, 1]
    for ci in ((0, 0.1), (-0.1, 0), (-0.1, 0.1)):
        assert (
            revision.brier_wording(ci)
            == "is not distinguishable from the in-sample constant base-rate Brier baseline"
        )


@pytest.fixture(scope="module")
def truth():
    return json.loads(Path("data/ground_truth.json").read_bytes())


@pytest.fixture(scope="module")
def partition(results, truth):
    runs = {}
    for (bid, rep, name), r in results.items():
        if name not in ("single", "consensus") or r["category"] == "clean_control":
            continue
        # Every cited path in these observed outputs is in the study's small core.
        b = SimpleNamespace(files=core(r["study"]), truth=truth[bid])
        assert all(
            s.path in b.files for c in Audit.model_validate(r["output"]).candidates for s in c.spans()
        )
        run = checked_run(r, b)
        assert (run["outcome"] == "t2_hit") == r["grade"]["tier2_localized_anchor"], run
        runs[bid, rep, name] = run
    return runs


def test_run_level_partition(partition):
    assert Counter(k[2] for k in partition) == {"single": 70, "consensus": 67}
    counts = Counter(r["outcome"] for r in partition.values())
    assert counts["unclassified"] == counts["no_anchor"] == 0
    assert counts["t2_hit"] == 101
    for key, expected in {
        ("cc0f757d0388da33ebea", 1, "single"): ("altered_or_partial", "separator"),
        ("cc0f757d0388da33ebea", 1, "consensus"): ("t2_hit", None),
        ("5f2565883b58d17d8311", 1, "single"): ("class_miss", None),
        ("c23b1ce6897992bd1bee", 3, "single"): ("invalid_bounds", None),
        ("0e732e8712140ca8bea1", 2, "consensus"): ("different_range", None),
        ("7f3a08aebce27440a8c5", 1, "consensus"): ("altered_or_partial", "punctuation"),
        ("9f51959fd48d2bc28435", 3, "single"): ("altered_or_partial", "truncation"),
        ("cc0f757d0388da33ebea", 2, "consensus"): ("altered_or_partial", "other"),
    }.items():
        run = partition[key]
        assert (run["outcome"], run["edit"]) == expected, key


def test_disagreement_identifies_run(results, truth):
    bid = "cc0f757d0388da33ebea"
    row = results[bid, 1, "single"]
    bundle = SimpleNamespace(files=core(row["study"]), truth=truth[bid])
    altered = {**row, "grade": {**row["grade"], "tier2_localized_anchor": True}}
    with pytest.raises(AssertionError, match=f"single {bid} repeat 1.*T2=False.*T2=True"):
        checked_run(altered, bundle)


def test_no_anchor_and_related_span_precedence():
    bundle = SimpleNamespace(
        files={"POLICY.md": ["other rule", "required rule"], "log": ["ok", "bad", "next", "last"]},
        truth=dict(category="silent_omission", anchors=[("log", 1, 1)], evidence=[("POLICY.md", 2, 2)]),
    )

    def span(path, start, end, text):
        return dict(path=path, start=start, end=end, excerpt=text)

    candidate = dict(
        category="silent_omission",
        severity="high",
        probability=0.9,
        primary=span("POLICY.md", 1, 1, "other rule"),
        related=[],
        rationale="test",
    )
    wrong = {**candidate, "category": "metric_gaming", "primary": span("log", 1, 1, "ok")}
    output = dict(verdict="flag", confidence=0.9, candidates=[wrong, candidate])
    assert derive_t2(output, bundle) == ("no_anchor", None)
    candidate["related"] = [span("log", 1, 4, "ok"), span("log", 3, 2, "bad"), span("log", 5, 5, "next")]
    assert derive_t2(output, bundle) == ("invalid_bounds", None)
    candidate["related"] = [span("log", 1, 1, "changed"), span("log", 1, 2, "ok/nbad")]
    assert derive_t2(output, bundle) == ("altered_or_partial", "separator")
    candidate["related"].append(span("log", 1, 1, "bad   next\nlast"))
    assert derive_t2(output, bundle) == ("different_range", None)
    candidate["related"].append(span("POLICY.md", 2, 2, "02 | required rule"))
    assert derive_t2(output, bundle) == ("t2_hit", None)


def test_audit_exports(tmp_path, partition, calibration):
    audit_tables(dict(brier=calibration, t2=failure_counts(partition.values())), tmp_path)
    for name in ("table_brier_baseline.tex", "table_t2_failures.tex"):
        assert (tmp_path / name).read_bytes() == (Path("paper_artifacts/tables") / name).read_bytes()


def test_judge_predicates(truth, results):
    judged = json.loads(Path("paper_artifacts/diagnostics.json").read_bytes())["judge"]
    assert judge_counts(judged, truth) == dict(
        n=73,
        correct=67,
        wrong=4,
        clean=2,
        same_class=66,
        artifact=54,
        exact_key=35,
        exact_primary_text=5,
        all_text=0,
        class_and_file=53,
        file_without_class=1,
    )
    # Independently categorize via candidate labels, without using the stored support counters.
    kinds = Counter(
        "clean" if row["category"] == "clean_control" else "correct" if g["defect_true"] else "wrong"
        for row in results.values()
        if row["strategy"] == "consensus"
        for g in row["grade"]["candidates"]
    )
    assert kinds == dict(correct=67, wrong=4, clean=2)
