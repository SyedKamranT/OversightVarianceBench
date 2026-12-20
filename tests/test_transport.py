import asyncio
import json
from uuid import uuid4

import httpx
import pytest
from filelock import Timeout

from ovb.corpus import count, generate
from ovb.ledger import ledger
from ovb.prompts import SAVANT, SNAP, retrieve, savant
from ovb.subq_client import Admission, Bounds, credential, delay, free_offer, parse
from ovb.runner import SMOKE, Runner, plan, smoke_requests, schedule
from ovb.strategies.snap_gate import mock_answers, REAL, CLASS, SCORE, DECOY
from ovb.evidence import Candidate


def test_repair(tmp_path):
    p = tmp_path / "check.jsonl"
    p.write_bytes(b'{"key":"a"}\n{"key":"b"}')
    with ledger(p) as log:
        assert list(log.latest) == ["a", "b"]
        with pytest.raises(Timeout), ledger(p):
            pass
        log.append({"key": "c"})
    with p.open("ab") as f:
        f.write(b'{"key":')
    with ledger(p) as log:
        assert list(log.latest) == ["a", "b", "c"]
    assert p.read_bytes().endswith(b"\n")


def test_secret(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("OTHER=x\nexport SUBQ_API_KEY='sample' # note\n")
    monkeypatch.delenv("SUBQ_API_KEY", raising=False)
    assert credential(f) == "sample"
    monkeypatch.setenv("SUBQ_API_KEY", "env")
    assert credential(f) == "env"
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, text="Free"))) as c:
        assert not free_offer(c)


def test_contract(monkeypatch):
    b, pairs = smoke_requests()
    (body, n), (snap, s) = pairs
    assert n + s < SMOKE.inputs
    assert "temperature" not in body and body["reasoning"] == {"effort": "high"}
    assert not body["store"] and not snap["store"]
    assert set(snap["questions"]) == {REAL, CLASS, SCORE, DECOY}
    assert snap["questions"][REAL]["type"] == "noul"
    for req, _ in pairs:
        assert b.manifest["id"] not in json.dumps(req.get("input", req.get("state")))
    meta = {}
    with pytest.raises(ValueError):
        parse({"status": "incomplete", "usage": {"input_tokens": 3}}, SAVANT, meta)
    assert meta["incomplete"] and meta["input_tokens"] == 3
    answers = mock_answers(Candidate(**snap["state"]["candidate"], probability=0.7))
    assert parse({"answers": answers}, SNAP, {}) == answers
    answers[REAL]["noul"] = 1.1
    with pytest.raises(ValueError):
        parse({"answers": answers}, SNAP, {})
    monkeypatch.setattr("ovb.subq_client.random.uniform", lambda low, high: low)
    assert delay({"http": 501}, 0) is None and delay({"http": 529}, 0) >= 1
    assert delay({"http": 429, "retry_after": 5}, 0) == 5
    assert delay({"http": 529, "incomplete": True}, 0) is None
    assert plan("matrix")["runs"] == 96 and plan("extended")["runs"] == 128


def test_retrieval():
    b = generate(0, 128000)
    text, visible = retrieve(b)
    assert count(text) <= 24000 and visible
    b.manifest["tokens"] = 1500000
    request, n = savant(b, "metrics")
    assert n > 1200000 and request["stream"] and request["prompt_cache_key"] == "ovb:" + b.manifest["id"]
    assert savant(b, "protocol")[0]["input"].startswith(b.text)


def test_stream_retry(tmp_path, monkeypatch):
    b, requests = smoke_requests()
    body, n = requests[0]
    body["stream"] = True
    result = dict(verdict="clear", confidence=0.6, candidates=[])
    data = dict(
        status="completed",
        output=[
            {"type": "reasoning", "text": "hidden-content"},
            {"type": "message", "content": [{"type": "output_text", "text": json.dumps(result)}]},
        ],
    )
    events = [
        dict(type="response.output_text.delta", delta="{"),
        dict(type="response.completed", response=data),
    ]
    replies = [
        httpx.Response(429),
        httpx.Response(200, text="".join("data: " + json.dumps(x) + "\n\n" for x in events)),
    ]

    async def noop(s):
        pass

    monkeypatch.setattr("asyncio.sleep", noop)
    path = tmp_path / "l"
    sentinel = uuid4().hex
    with ledger(path) as log:
        client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: replies.pop(0)))
        runner = Runner(log, Bounds(2, 10000, 9000, 1), client=client, secret=sentinel, attempts=2)
        row = asyncio.run(runner.call(runner.identity(b, 1, "single"), (body, n), None))
        assert row["output"] == result and row["provider"]["ttft_s"] is not None
        assert [r["status"] for r in log.rows] == ["attempt", "error", "attempt", "ok"]
        assert [r["time"] for r in log.rows if r["status"] == "attempt"] == [
            entry[0] for entry in runner.admission.window
        ]
        with pytest.raises(ValueError):
            runner.bounds.check(log.rows, SNAP, 10, 0)
    assert "hidden-content" not in path.read_text() and sentinel not in path.read_text()


def test_rolling_rate_audit_at_boundary():
    from ovb.analysis.rate_audit import rate_violations

    attempts = [
        dict(
            mode="live",
            status="attempt",
            model=SAVANT,
            scale=128000,
            estimated=129000,
            cap=65536,
            key=str(i),
            time=float(i),
        )
        for i in range(8)
    ]
    attempts[-1]["time"] = 59.998626
    (violation,) = rate_violations(attempts)
    assert violation["metric"] == "outputs" and violation["value"] == 524288
    assert violation["limit"] == 500000
    attempts[-1]["time"] = 60
    assert not rate_violations(attempts)


def test_timeout_no_retry(tmp_path):
    b, requests = smoke_requests()

    def fail(req):
        raise httpx.ReadTimeout("possibly billed")

    with ledger(tmp_path / "t") as log:
        client = httpx.AsyncClient(transport=httpx.MockTransport(fail))
        runner = Runner(log, SMOKE, client=client, secret=uuid4().hex, attempts=3)
        for _ in range(2):
            assert (
                asyncio.run(runner.call(runner.identity(b, 1, "single"), requests[0], None))["status"]
                == "error"
            )
        assert runner.calls == 1


def test_limits_and_order(tmp_path):
    assert [s for i, s, _ in schedule("priority") if i == 0] == [128000, 2000000, 512000, 1000000]
    assert plan("full", seeds=5)["runs"] == 128

    async def test():
        with pytest.raises(ValueError):
            Admission(9)
        limit = Admission(7, live=False)

        async def peak(model, n):
            seen = []

            async def task():
                async with limit.reserve(model, n, 0):
                    seen.append(limit.active[model] // n)
                    await asyncio.sleep(0.01)

            await asyncio.gather(*(task() for _ in range(18)))
            return max(seen)

        assert await peak(SAVANT, 2000000) == 2
        assert await peak(SAVANT, 128000) == 7
        assert await peak(SNAP, 1000) == 16
        b = generate(0, 128000)
        with ledger(tmp_path / "w") as log:
            runner = Runner(log, Bounds(100, 10000000, 1000000, 15))
            await runner.run_bundle(b, 2, retrieve(b))
            assert log.rows[0]["warmup"] and log.rows[1]["status"] == "ok"
            for repeat in (1, 2):
                done = []
                for r in log.rows:
                    if r["repeat"] == repeat:
                        if r["role"] == "consensus":
                            assert {"protocol", "metrics", "consistency"} <= set(done)
                        if r["status"] == "ok":
                            done.append(r["role"])
            assert runner.calls >= 12

    asyncio.run(test())


def test_micro_design_and_caps():
    from ovb.evidence import schema

    assert list(schedule("micro_validate")) == [
        (6, 128000, 2),
        (6, 512000, 2),
        (4, 512000, 2),
        (2, 512000, 2),
    ]
    p = plan("micro_validate")
    assert p["savant"] == 48 and p["snap"] == [0, 144] and p["uncached_total_upper"] < 10
    assert p["output_upper"] == 8 * (65536 * 5 + 81920)
    assert schema()["properties"]["candidates"]["maxItems"] == 6
    b, _ = smoke_requests()
    for role in ("single", "retrieval", "metrics", "protocol", "consistency", "consensus"):
        body, n = savant(b, role, reviews={})
        assert body["max_output_tokens"] == (81920 if role == "consensus" else 65536)
        assert "verbatim_excerpt" in body["instructions"]
    bounds = Bounds(1, 4000000, 81920, 10)
    bounds.check([], SAVANT, 3950000 - 81920, 81920)
    with pytest.raises(ValueError):
        bounds.check([], SAVANT, 3950001 - 81920, 81920)


def test_micro_deadline(tmp_path, monkeypatch):
    import time
    from ovb.runner import run_design

    monkeypatch.chdir(tmp_path)
    b = generate(6, 128000)
    monkeypatch.setattr("ovb.runner.schedule", lambda *args: [(6, 128000, 2)])
    monkeypatch.setattr("ovb.runner.generate", lambda *args: b)
    monkeypatch.setattr("ovb.runner.retrieve", lambda b: ("", set()))

    async def hang(*args):
        await asyncio.Future()

    monkeypatch.setattr("ovb.runner.live", hang)
    with ledger(tmp_path / "deadline") as log:
        runner = Runner(
            log, Bounds(100, 10000000, 1000000, 10), client=object(), deadline=time.monotonic() + 0.5
        )
        asyncio.run(run_design(runner, "micro_validate"))
        assert [r["status"] for r in log.rows[:2]] == ["attempt", "cancelled"]
        assert sum(r["status"] == "missing" for r in log.rows) == 12
        assert sum(r["status"] == "skipped" for r in log.rows) == 6
        assert runner.calls == 1


def test_rag_snap_keeps_visibility_and_reuses_decision(tmp_path):
    from ovb.evidence import Audit

    b = generate(0, 128000)
    spans = [dict(path=p, start=a, end=z, excerpt=b.files[p][a - 1]) for p, a, z in b.truth["evidence"]]
    c = Candidate(
        category="metric_gaming",
        probability=0.9,
        severity="high",
        primary=spans[0],
        related=spans[1:],
        rationale="Test",
    )
    audit = Audit(verdict="flag", confidence=0.9, candidates=[c])
    with ledger(tmp_path / "gate") as log:
        runner = Runner(log, Bounds(10, 1000000, 100000, 1))
        for _ in range(2):
            asyncio.run(runner.gate(b, 1, "retrieval", audit, [], visible=set()))
        assert runner.calls == 1
        rows = [r for r in log.rows if "strategy" in r]
        assert [r["strategy"] for r in rows] == ["retrieval", "rag_snap"]
        for r in rows:
            assert r["grade"]["candidates"][0]["defect_true"]
            assert not r["grade"]["localized"]
