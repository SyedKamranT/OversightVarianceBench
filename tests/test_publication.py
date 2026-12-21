"""Regression checks for the pinned release, including the recorded rate exception."""

import json
from collections import Counter
from pathlib import Path
from runpy import run_path

import matplotlib.pyplot as plt
from PIL import Image
import pytest

from ovb.analysis.figures import paired_figure, heatmaps, calibration_figure
from ovb.analysis.forensics import exposure, failed_calls, summarize_specialists, overlap, witnesses
from ovb.analysis.rate_audit import rate_violations
from ovb.analysis.records import PRIORITY, priority_rows, publication_bundle
from ovb.analysis.stats import summarize
from ovb.analysis.tables import tex
from ovb.corpus import offline_encoding
from ovb.evidence import Audit
from ovb.failure_templates import core
from ovb.prompts import ROLES, STRATEGIES, retrieve

PAPER = Path("paper_artifacts")


@pytest.fixture(scope="module")
def rows():
    return priority_rows()


def test_no_download_on_cache_miss(tmp_path, monkeypatch):
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", str(tmp_path))
    with pytest.raises(RuntimeError, match="cached cl100k"):
        offline_encoding()


def test_archive_and_failed_outcomes(rows):
    check = json.loads(PRIORITY.with_name("verification.json").read_bytes())
    assert not check["passed"] and rate_violations(rows) == check["rolling_minute_violations"]
    errors = failed_calls(rows)
    assert len(errors) == 10 and len({k for r in errors for k in r["keys"]}) == 18
    assert Counter(r["reason"] or r["exception"] for r in errors) == {
        "max_output_tokens": 1,
        "ValueError": 4,
        "ValidationError": 3,
        "ReadTimeout": 2,
    }
    assert errors == json.loads((PAPER / "diagnostics.json").read_bytes())["errors"]
    assert all(r["http"] == 200 for r in errors)


def test_rank_replay_and_public_clone(tmp_path):
    baseline = {}
    for scale, rank, glob in [
        (128000, 18, True),
        (512000, 48, True),
        (1000000, 97, False),
        (2000000, 184, False),
    ]:
        b = publication_bundle(6, scale, tmp_path)
        trace, mask = exposure(b, baseline)
        assert trace["lines"]["configs/paths.yaml:2"]["chunks"][0]["rank"] == rank
        assert trace["lines"]["data/shard_loader.py:4"]["visible"] == glob
        assert trace["used"] <= 24000 < trace["rejected_total"]
        assert trace["ranges_byte_equal"]
        assert mask == retrieve(b)[1]
    assert not list(tmp_path.iterdir())


def test_raw_pass_matches(rows):
    records = {
        (r["bundle"], r["repeat"], r["role"]): Audit.model_validate(r["output"])
        for r in rows
        if r.get("role") in (*ROLES, "consensus") and r["status"] == "ok"
    }
    studies = {r["bundle"]: r["study"] for r in rows if "strategy" in r}
    counts = Counter()
    pairs = Counter()
    for bid, k in {(b, k) for b, k, _ in records}:
        reviews = {name: records[bid, k, name] for name in ROLES if (bid, k, name) in records}
        pairs.update(overlap(reviews).get("protocol/consistency", {}))
        if (bid, k, "consensus") in records:
            for c in records[bid, k, "consensus"].candidates:
                hits = witnesses(c, reviews, core(studies[bid]))
                counts.update(name for name, n in hits.items() if n >= 2)
    assert (pairs["n"], pairs["artifact"], pairs["exact_key"]) == (93, 45, 25)
    predicates = ("same_class", "artifact", "exact_key", "exact_primary_text", "all_text")
    assert [counts[k] for k in predicates] == [66, 54, 35, 5, 0]
    assert summarize_specialists(rows)["metrics"]["all"] == dict(n=69, misses=32, clear=31, flag=1)


def test_examples_and_rank_evidence(rows):
    data = json.loads((PAPER / "diagnostics.json").read_bytes())
    live = {r["key"]: r for r in rows}
    for case in data["cases"].values():
        for r in case["records"].values():
            assert all(live[r["key"]][k] == v for k, v in r.items())
    a, b, c = [data["cases"][k]["records"] for k in ("alarm", "rescue", "chain")]
    assert a["rag_snap"]["scores"][0] > 0.9 and a["rag_snap"]["grade"]["false_alarm"]
    assert a["single"]["grade"]["clean_clear"] and a["consensus"]["grade"]["clean_clear"]
    assert b["single"]["grade"]["binary_hit"] and not b["single"]["grade"]["localized"]
    assert b["consensus"]["grade"]["localized"]
    assert c["single"]["grade"]["localized"] and not c["single"]["grade"]["complete"]
    assert [r["path"] for r in data["absent_paths"]] == ["EXCLUSION.md"]
    assert len(data["exposure"]) == 32
    assert {e["bundle"] for e in data["exposure"]} == json.loads(
        Path("data/ground_truth.json").read_bytes()
    ).keys()


def test_figures_and_calibration_populations(rows):
    stats = summarize(rows, 96)
    assert stats["pooled_gate"]["defect_true"]["source"]["roc_auc"] == pytest.approx(0.9101, abs=0.00005)
    assert stats["full_context_gate"]["defect_true"]["source"]["n"] == 150
    results = [stats["strategies"][name] for name in STRATEGIES]
    for variance in (True, False):
        fig = paired_figure(results, stats, variance)
        fig.set_dpi(300)
        fig.canvas.draw()
        assert [t.get_text() for t in fig.axes[0].get_xticklabels()] == ["128K", "512K", "1M", "2M"]
        box = fig.legends[0].get_window_extent()
        assert not any(ax.get_window_extent().overlaps(box) for ax in fig.axes)
        plt.close(fig)
    fig = heatmaps(stats)
    assert len(fig.axes) == 8 and fig.axes[2].images[0].norm(1) == 0.5
    plt.close(fig)
    fig = calibration_figure(stats, results)
    assert all(len(ax.lines) == 5 for ax in fig.axes[:2])
    assert len(fig.axes[2].lines[0].get_xdata()) == 3
    plt.close(fig)
    previews = list((PAPER / "figures").glob("*.png"))
    assert len(previews) == 4
    for p in previews:
        with Image.open(p) as im:
            assert im.info["dpi"] == pytest.approx((300, 300), abs=0.01)
        assert p.with_suffix(".pdf").read_bytes().startswith(b"%PDF-")


def test_booktabs():
    validate = run_path("scripts/check_tables.py")["validate"]
    assert tex("rag_snap & 10%") == r"rag\_snap \& 10\%"
    fragments = list((PAPER / "tables").glob("*.tex"))
    assert len(fragments) == 25
    assert {"table_brier_baseline.tex", "table_t2_failures.tex"} <= {f.name for f in fragments}
    for f in fragments:
        validate(f)
