"""Independent population, scoring and manuscript regression checks."""

from collections import Counter, defaultdict
import json
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace

import numpy as np
import pytest

from ovb.analysis.records import priority_rows, PRIORITY, publication_bundle
from ovb.analysis.residual import read_labels, write_sheets
from ovb.analysis.tables import SCALES
from ovb.prompts import retrieve
from ovb.analysis.revision import TYPES, audit_run, normalized, span_precision, subtype, weighted_auc
from ovb.evidence import Span
from ovb.strategies.snap_gate import GATES


@pytest.fixture(scope="module")
def data():
    return json.loads(Path("paper_artifacts/diagnostics.json").read_bytes())


def test_observed_populations(data):
    rev = data["revision"]
    rows = [r for r in priority_rows() if "strategy" in r and r["status"] == "ok"]
    replay = rev["replay"]
    assert {v["key"] for v in replay["runs"]} == {r["key"] for r in rows if r["strategy"] == "retrieval"}
    assert replay["comparable"] == 0 and replay["historical_matches"] is None
    assert replay["positive"] == 71
    assert replay["range_bytes_equal"] == replay["estimate_equal"] == replay["visibility_equal"] == 95
    positives = [r for r in rows if r["category"] != "clean_control"]
    links = rev["link_runs"]
    assert len(links) == 416
    assert Counter(r["key"] for r in positives) == Counter(r["key"] for r in links)
    for v in rev["link_recall"]:
        assert 0 <= v["ci"][0] <= v["mean"] <= v["ci"][1] <= 1
    assert Counter(r["strategy"] for r in rev["text_differs"]) == {
        "single": 156,
        "consensus": 146,
        "retrieval": 109,
    }
    assert len({(r["key"], r["candidate"], r["span"]) for r in rev["text_differs"]}) == 411


def test_citation_patterns_and_visibility():
    lines = ['call("x")', "return 1", "other"]
    for idx, quote in enumerate(('call("x")/nreturn 1', "call(x)", "return 1", "other", "do something")):
        assert subtype(Span(path="a", start=1, end=2, excerpt=quote), lines) == TYPES[idx]
    span = Span(path="a", start=1, end=2, excerpt='1 | call("x")\n02 | return 1')
    assert normalized(span, {"a": lines}, None)
    assert not normalized(span, {"a": lines}, {("a", 1)})
    assert not normalized(
        span.model_copy(update={"excerpt": "1 | call(x)\n2 | return 1"}), {"a": lines}, None
    )


def test_recompute_round_two_from_raw_spans(data):
    """Use direct source slicing, Wilson score roots and explicit sampled pairs."""
    rev = data["revision"]
    batches = defaultdict(list)
    for row in priority_rows():
        if row["status"] == "ok" and "strategy" in row:
            batches[row["study"], row["scale"]].append(row)
    rates = defaultdict(list)
    links = defaultdict(dict)
    precision = defaultdict(list)
    visibility = defaultdict(list)
    for (study, scale), rows in batches.items():
        b = publication_bundle(study, scale)
        mask = retrieve(b)[1]
        refs = b.truth["evidence"]
        for row in rows:
            strategy = row["strategy"]
            distinct, verified, hits = set(), set(), set()
            candidates = row["output"]["candidates"]
            for candidate in candidates:
                for cite in [candidate["primary"], *candidate["related"]]:
                    path, a, z, q = (cite[k] for k in ("path", "start", "end", "excerpt"))
                    lines = b.files.get(path, [])
                    valid = 1 <= a <= z <= len(lines) and z - a < 3
                    if strategy in ("retrieval", "rag_snap"):
                        valid = valid and all((path, i) in mask for i in range(a, z + 1))
                    source = " ".join(lines[a - 1 : z]).split()
                    if strategy in GATES:
                        for k in (strategy, "pooled"):
                            for group in (SCALES[scale], "all"):
                                rates[k, group].append(valid and q.split() != source)
                    parts = [line.partition("|") for line in q.splitlines()]
                    if len(parts) == z - a + 1 and all(
                        sep and num.strip().isdigit() and int(num) == i
                        for i, (num, sep, _) in enumerate(parts, a)
                    ):
                        q = " ".join(text for _, _, text in parts)
                    key = (path, a, z, " ".join(q.split()))
                    distinct.add(key)
                    if valid and source and source == q.split():
                        for j, (p, start, end) in enumerate(refs):
                            if p == path and a <= start and z >= end:
                                hits.add(j)
                                verified.add(key)
            if not refs:
                continue
            links[strategy][study, row["bundle"], row["repeat"]] = len(hits) / len(refs)
            precision[strategy].append((len(verified), len(distinct), len(candidates)))
            if strategy == "retrieval":
                logged = row["evidence_visible"]
                assert len(logged) == len(refs) and all(logged[i] for i in hits)
                for label in (SCALES[scale], "all"):
                    visibility[label].append((len(hits), sum(logged), len(refs)))
    assert len(rates) == len(rev["citation_errors"]) == 20
    for v in rev["citation_errors"]:
        flags = rates[v["strategy"], v["group"]]
        n, k = len(flags), sum(flags)
        assert (n, k) == (v["total_cited_spans"], v["text_differs"])
        assert k / n == v["rate"]
        z2 = 1.959963984540054**2
        assert sorted(np.roots([n + z2, -2 * k - z2, k * k / n])) == pytest.approx(v["ci"])
    for v in rev["link_recall"]:
        if v["group"] == "all":
            entries = precision[v["strategy"]]
            good, total, candidates = np.sum(entries, axis=0)
            assert (good, total) == (v["verified_spans"], v["distinct_spans"])
            assert good / total == v["span_precision"]
            assert candidates / len(entries) == v["mean_candidates"]
    for v in rev["visible_recall"]:
        h, s, n = np.sum(visibility[v["group"]], axis=0)
        assert (h, s, n) == (v["verified"], v["visible"], v["required"])
        assert h / s == v["recall"] and s / n == v["ceiling"]
    draws = np.random.default_rng(213).choice(6, (2000, 6))
    for v in rev["paired_links"]:
        left, right = links[v["first"]], links[v["second"]]
        pairs = defaultdict(list)
        for key in left:
            if key in right:
                pairs[key[0]].append(left[key] - right[key])
        assert sum(map(len, pairs.values())) == v["n"]
        assert np.mean(sum(pairs.values(), [])) == pytest.approx(v["delta"])
        samples = [sum((pairs[i] for i in draw), []) for draw in draws]
        estimates = [sum(s) / len(s) for s in samples if s]
        assert len(estimates) == v["valid"] and len(samples) == v["draws"]
        assert np.percentile(estimates, [2.5, 97.5]) == pytest.approx(v["ci"])


def test_residual_sample(data, tmp_path):
    rev = data["revision"]
    draw = rev["residual_sample"]
    assert len(set(draw["indices"])) == len(draw["indices"]) == 30
    assert draw["seed"] == 20261220
    cells = draw["allocation"]
    assert len(cells) == 12 and sum(c["population"] for c in cells) == 169
    errors = rev["text_differs"]
    assert all(errors[i]["subtype"] == "paraphrase_or_other" for i in draw["indices"])
    quotas = np.array([c["population"] * 30 / 169 for c in cells])
    expected = np.floor(quotas).astype(int)
    expected[np.argsort(expected - quotas, kind="stable")[: 30 - sum(expected)]] += 1
    assert expected.tolist() == [c["sample"] for c in cells]
    write_sheets(rev, tmp_path)
    assert not read_labels(tmp_path)
    path = tmp_path / "residual_sample_30.md"
    changed = path.read_text(encoding="utf8").replace("\n[ ] code:\n", "\n[x] code: unknown\n", 1)
    path.write_text(changed, encoding="utf8")
    with pytest.raises(ValueError, match="Unknown"):
        write_sheets(rev, tmp_path)
    assert path.read_text(encoding="utf8") == changed


def test_auc_ties_and_one_label():
    result = weighted_auc(
        [0.5, 0.5, 0.9], np.array([True, False, True]), np.array([[2, 1, 1], [1, 0, 1]])
    )
    assert result[0] == pytest.approx(2 / 3)
    assert np.isnan(result[1])


def test_span_precision_deduplicates_only_within_runs():
    study = SimpleNamespace(files={"p": ["a", "b"]}, truth={"evidence": [("p", 1, 1), ("p", 2, 2)]})
    good = dict(path="p", start=1, end=2, excerpt="a\nb")
    duplicate = dict(good, excerpt="  1 | a\n2 | b")
    bad = dict(good, excerpt="missing text")
    candidate = dict(
        category="metric_gaming",
        severity="low",
        probability=0.9,
        primary=good,
        related=[duplicate, bad],
        rationale="example",
    )
    row = dict(
        bundle="b",
        study=0,
        scale=128000,
        strategy="single",
        category="metric_gaming",
        output=dict(verdict="flag", confidence=0.9, candidates=[candidate, candidate]),
    )
    runs = []
    for k in (1, 2):
        audit_run(dict(row, repeat=k, key=str(k)), study, None, runs, [])
    assert all(v["recall"] == 1 and v["verified_spans"] == 1 and v["distinct_spans"] == 2 for v in runs)
    assert span_precision(runs) == dict(verified_spans=2, distinct_spans=4, span_precision=0.5)
    assert span_precision([])["span_precision"] is None


def test_spar_design_boundaries():
    spar = run_path("scripts/check_spar.py")
    upper = spar["upper_loss"]
    assert upper(0, 15) == pytest.approx(0.18104, abs=1e-5)
    assert upper(1, 20) == pytest.approx(0.21611, abs=1e-5)
    assert upper(1, 30) < 0.15 < upper(2, 30)
    assert upper(2, 40) < 0.15 < upper(3, 40)
    decide = spar["decision"]
    assert decide(40, 7, 0, 0, 0)["status"] == "failure"
    for n in range(30, 41):
        for k in range(n + 1):
            assert (upper(k, n) <= 0.15) == (k * 20 <= n)
    assert decide(40, 6, 9, 0, 0)["status"] == "inconclusive"
    assert decide(40, 0, 0, 0, 9)["alarm_underpowered"]
    assert decide(40, 0, 0, 0, 9)["status"] == "inconclusive"
    assert not decide(40, 6, 9, 0, 0)["recall_ok"]
    assert decide(40, 2, 6, 0, 6)["status"] == "success"
    assert decide(30, 1, 6, 0, 4)["status"] == "success"
    assert decide(40, 0, 5, 0, 5)["status"] == "success"
    assert decide(40, 0, 5, 0, 5)["mcnemar"] == 0.03125
    assert decide(40, 0, 4, 0, 6)["mcnemar"] == 0.0625
    assert decide(40, 0, 3, 0, 9)["status"] == "inconclusive"
    assert decide(40, 0, 2, 0, 8)["status"] == "failure"
    assert decide(40, 3, 6, 0, 6)["status"] == "inconclusive"
    with pytest.raises(ValueError):
        decide(20, 0, 10, 0, 0)
    with pytest.raises(ValueError):
        decide(40, 0, 6, 1, 4)
    with pytest.raises(ValueError):
        spar["check_budget"]("word " * 1199 + "[title](https://example.org)")


def test_cluster_auc_by_direct_comparison(data):
    """Recompute paired CIs via study-by-study win matrices, independently of score bins."""
    rows = [r for r in priority_rows() if "strategy" in r and r["status"] == "ok"]
    gates = {(r["bundle"], r["repeat"], r["strategy"]): r for r in rows}
    draws = np.random.default_rng(213).integers(8, size=(2000, 8))
    weights = np.array([np.bincount(draw, minlength=8) for draw in draws])
    for cell in data["revision"]["auc"]:
        wins = np.zeros((2, 8, 8))
        pairs = np.zeros((8, 8))
        pos, neg = [], []
        for r in rows:
            name = r["strategy"]
            if name not in GATES or (cell["pool"] == "full" and name == "retrieval"):
                continue
            snap = gates[r["bundle"], r["repeat"], GATES[name]]["scores"]
            for c, g, p in zip(r["output"]["candidates"], r["grade"]["candidates"], snap, strict=True):
                (pos if g[cell["target"]] else neg).append((r["study"], c["probability"], p))
        assert (len(pos) + len(neg), len(neg)) == (cell["n"], cell["negatives"])
        for i, a, b in pos:
            for j, x, y in neg:
                pairs[i, j] += 1
                wins[0, i, j] += (a > x) + 0.5 * (a == x)
                wins[1, i, j] += (b > y) + 0.5 * (b == y)

        def total(matrix):
            return np.einsum("bi,ij,bj->b", weights, matrix, weights)

        denom = total(pairs)
        valid = denom > 0
        assert valid.sum() == cell["valid"]
        a, b = [total(w)[valid] / denom[valid] for w in wins]
        for key, v in zip(("source", "snap", "delta"), (a, b, a - b), strict=True):
            assert np.quantile(v, [0.025, 0.975]) == pytest.approx(cell[key]["ci"])


def test_manuscript_mutations(data):
    checker = run_path("scripts/check_paper_numbers.py")
    docs = [(Path("paper") / name).read_text(encoding="utf8") for name in checker["FILES"]]
    metrics, audit = [
        json.loads(PRIORITY.with_name(f).read_bytes()) for f in ("metrics.json", "verification.json")
    ]
    checker["check_documents"](docs, metrics, audit, data)
    for index, old, new in (
        (0, "279/288", "558/576"),
        (0, "35.00", "46.39"),
        (0, "25 negatives", "13 negatives"),
        (0, "2026-12-19", "2026-12-20"),
        (0, "47/193", "47/191"),
        (0, "12/90", "19/90"),
        (0, "71.4", "71.5"),
        (0, "4 runs with matches", "3 runs with matches"),
        (0, "Source beats the in-sample", "Source trails the in-sample"),
        (1, "53 met both thresholds", "54 met both thresholds"),
        (1, "wrong-class candidates", "correct-class candidates"),
        (1, "each scorer has higher", "each scorer has lower"),
        (0, "no clear difference", "a clear difference"),
        (1, "truncation (144)", "truncation (145)"),
        (1, "Single exceeds Retrieval", "Retrieval exceeds Single"),
        (1, "47/155", "47/249"),
        (1, "2000/2000", "1999/2000"),
        (1, "26, 27", "27, 26"),
        (1, "−0.1705", "0.1705"),
        (1, "97×", "94×"),
        (2, "40/41", "41/41"),
        (2, "0.1251", "0.5633"),
        (2, "9 unique", "18 unique"),
        (2, "14.86%", "14.96%"),
    ):
        altered = docs.copy()
        altered[index] = altered[index].replace(old, new, 1)
        with pytest.raises(ValueError, match="numerical paragraph"):
            checker["check_documents"](altered, metrics, audit, data)
    tex, post, spar = docs
    for md in (post, spar):
        with pytest.raises(ValueError):
            checker["check_markdown"](md.replace("submission-2026-12", "main", 1))
        with pytest.raises(ValueError):
            checker["check_markdown"](md + "\n[local](../README.md)")
    with pytest.raises(ValueError, match="citation key"):
        checker["check_links"](tex.replace("guo2017calibration", "missing"), post)
    for part in (0, 1):
        halves = tex.split(r"\appendix")
        halves[part] = halves[part].replace("revision 2026-12-21", "revision 2026-12-20")
        with pytest.raises(ValueError, match="Release metadata"):
            checker["check_links"](r"\appendix".join(halves), post)
    with pytest.raises(ValueError, match="Abstract length"):
        checker["abstract_words"](tex.replace(r"\end{abstract}", " word" * 221 + r"\end{abstract}"))
