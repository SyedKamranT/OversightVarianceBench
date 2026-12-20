import json
import subprocess
import sys
from pathlib import Path

import pytest
from ovb.analysis.citations import compare
from ovb.evidence import Span

from ovb.analysis.stats import (
    calibration,
    contrast,
    dependence,
    jaccard,
    paired,
    decay,
    repeat_errors,
    specialist_errors,
    overlapping,
    rates,
)


def test_statistics():
    assert jaccard([], []) == 1 and jaccard(["a", "a"], ["a", "b"]) == pytest.approx(1 / 3)
    d = dependence([(1, 1), (0, 0)])
    assert d["kappa"] == d["phi"] == 1 and d["miss_ratio"] == 2
    d = dependence([(1, 0), (0, 1)])
    assert d["kappa"] == d["phi"] == -1 and d["miss_ratio"] == 0
    d = dependence([(0, 0)])
    assert d["kappa"] is d["phi"] is d["miss_ratio"] is None
    scores = calibration([(0.25, 0), (0.75, 1)])
    assert scores["brier"] == 0.0625 and scores["ece"] == 0.25
    assert calibration([])["ece"] is None
    assert calibration([(0.02, 0), (0.12, 1)])["ece"] == pytest.approx(0.45)
    assert scores["roc_auc"] == scores["pr_auc"] == 1 and len(scores["sweep"]) == 19
    assert overlapping([("x", "p", 1, 4)], [("x", "p", 1, 2), ("x", "p", 3, 3)]) == 0.5
    assert paired([1, 1, 1]) == dict(delta=1, clusters=3, lo=1, hi=1, p=0.25)
    assert paired([])["p"] is None


def test_diagnostic_only():
    files = {"a": ["    x = 3", "    y = 4", "    z = 5"]}
    s = Span(path="a", start=1, end=2, excerpt="x = 3 y = 4")
    assert compare(s, files, None) == "whitespace_only"
    assert compare(s, files, {("a", 1)}) == "unseen"
    assert compare(s.model_copy(update={"start": 2, "end": 3}), files, None) == "different_text"
    assert compare(s.model_copy(update={"end": 4}), files, None) == "invalid_bounds"
    assert compare(s.model_copy(update={"excerpt": "    x = 3\n    y = 4"}), files, None) == "exact"


def test_pairing():
    def row(i, size, rep, hit):
        return dict(
            study=i, bundle=(i, size), scale=size, repeat=rep, category="metric", grade={"complete": hit}
        )

    left = [row(0, 1, 1, 1), row(0, 1, 2, 1), row(0, 2, 1, 0), row(1, 1, 1, 0), row(1, 1, 2, 0)]
    right = [row(0, 1, 1, 0), row(0, 1, 2, 0), row(0, 2, 1, 1), row(1, 1, 1, 1)]
    c = contrast(left, right)
    assert c["clusters"] == 2 and c["n"] == 4 and c["delta"] == 0.5


def test_calibration_tiers_and_constant_cells():
    from ovb.analysis.stats import gate_metrics, error_panels
    from ovb.analysis.figures import annotation

    rows = [
        dict(
            bundle=str(i),
            repeat=k,
            category="clean_control" if i == 2 else "metric_gaming",
            grade=dict(
                tier1_binary=True,
                defect_true=i != 2,
                tier2_localized_anchor=i == 0,
                tier3_strict_chain=False,
            ),
        )
        for i in range(3)
        for k in (1, 2)
    ]
    panels = error_panels([dict(r, role=role) for r in rows for role in ("metrics", "protocol")], rows)
    t1 = panels["tier1_binary"]["specialists"]["ALL POSITIVE"]["metrics/protocol"]
    assert t1["n"] == 4 and annotation(t1, "phi") == "0/4 miss"
    assert panels["tier2_localized_anchor"]["single"]["metric_gaming"]["1/2"]["miss_ratio"] == 2
    assert (
        panels["tier2_localized_anchor"]["specialists"]["ALL POSITIVE"]["metrics/protocol"]["kappa"] == 1
    )
    scores = gate_metrics([(0.5, 0.9, rows[0]["grade"]), (0.4, 0.1, rows[2]["grade"])])
    assert scores["snap"]["roc_auc"] == scores["snap"]["pr_auc"] == 1
    assert scores["tier3_strict_chain"]["snap"]["roc_auc"] is None
    assert scores["defect_true"]["snap"]["roc_auc"] is None
    assert scores["tier2_localized_anchor"]["snap"]["positives"] == 1
    assert scores["defect_true"]["snap"]["positives"] == 2


def test_priority_projection_uses_rate_limits_and_censoring():
    from runpy import run_path

    script = Path(__file__).resolve().parents[1] / "scripts/estimate_priority.py"
    project = run_path(str(script))["micro_projection"]
    pilot = [
        dict(model="subq-savant-1.4", scale=scale, role=role, status="ok", provider=dict(elapsed_s=1))
        for scale in (128000, 512000)
        for role in ("single", "metrics", "protocol", "consistency", "retrieval", "consensus")
    ]
    result = project([dict(pilot[6], status="cancelled", provider=dict(elapsed_s=90))], 7, pilot)
    assert result["measured_seconds"][512000]["single"]["cancelled"] == 1
    assert result["measured_seconds"][512000]["consensus"]["fallback"]
    fast, slow = result["scenarios"].values()
    assert list(fast["hours_by_scale"]) == [128000, 2000000, 512000, 1000000]
    # 144 calls cannot fit into fewer than 21 rolling output windows; at 2M
    # the 120 full reads need at least 60 input windows.
    assert fast["hours_by_scale"][128000] >= 20 / 60
    assert fast["hours_by_scale"][2000000] >= 59 / 60
    assert fast["total_hours"] < slow["total_hours"]


def test_errors_and_decay():
    def sample(i, s, r, y):
        return dict(
            study=i,
            scale=s,
            bundle=f"{i}-{s}",
            repeat=r,
            category="metric_gaming",
            grade=dict(
                flag=y,
                binary_hit=y,
                localized=y,
                complete=y,
                false_alarm=False,
                clean_clear=False,
                abstain=False,
                duplicates=0,
                invalid=0,
                candidates=[],
            ),
        )

    rows = [sample(i, s, r, s == 128000) for i in range(3) for s in (128000, 2000000) for r in (1, 2)]
    result = decay(rows)
    assert result["mcnemar"] == 0.03125 and result["delta"] == -1 and result["clusters"] == 3
    assert repeat_errors(rows)["1/2"]["miss_ratio"] == 2
    pairs = specialist_errors(
        [dict(r, role=k) for r in rows for k in ("metrics", "protocol", "consistency")]
    )
    assert all(v["phi"] == v["kappa"] == 1 for v in pairs.values())
    v = rates(rows)
    assert v["precision"] == 1 and v["f1"] == pytest.approx(2 / 3) and v["ci"]["localized"] == [0.5, 0.5]


def test_pilot_cli(tmp_path):
    scripts = Path(__file__).resolve().parents[1] / "scripts"

    def run(*args, expected=0):
        proc = subprocess.run(
            [sys.executable, str(scripts / args[0]), *args[1:]],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert proc.returncode == expected, proc.stdout + proc.stderr
        return proc.stdout

    cmd = ("run_pilot.py", "--mock")
    run(*cmd, "--stop-after", "4", expected=75)
    p = tmp_path / "results/mock/pilot.jsonl"
    prefix = p.read_bytes()
    with p.open("ab") as f:
        f.write(b'{"mode":')
    run(*cmd)
    complete = p.read_bytes()
    assert complete.startswith(prefix)
    rows = [json.loads(x) for x in complete.splitlines()]
    ok = [r for r in rows if r["status"] == "ok"]
    assert len(ok) == len({r["key"] for r in ok})
    assert sum("strategy" in r for r in ok) == 96
    assert sum(r.get("strategy") == "rag_snap" for r in ok) == 16
    assert sum(r["role"] == "single" for r in ok) == 16
    assert "0 new attempts" in run(*cmd)
    assert p.read_bytes() == complete
    run("build_paper_artifacts.py", "--design", "pilot")
    d = tmp_path / "paper_artifacts/mock/pilot"
    assert "MOCK" in (d / "RESULTS.md").read_text(encoding="utf8")
    assert len(list((d / "tables").glob("*.tex"))) >= 3
    for suffix in ("pdf", "png"):
        assert len([f for f in (d / "figures").glob("*." + suffix) if f.stat().st_size > 1000]) == 4
    assert not (tmp_path / "results/live").exists()
