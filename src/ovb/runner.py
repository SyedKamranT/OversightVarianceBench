"""Concurrent model calls, one synchronous fsync writer on the event loop."""

import asyncio
import json
import math
import time
import sys
from pathlib import Path
from itertools import groupby
import httpx
from .corpus import SCALES, VERSION, Bundle, count, digest, generate, render
from .failure_templates import core, STUDIES
from .evidence import RULES, Audit, Candidate, Span, grade, support
from .prompts import (
    PROMPT,
    ROLES,
    SAVANT,
    SNAP,
    STRATEGIES,
    REVIEW_CAP,
    JUDGE_CAP,
    decision,
    retrieve,
    savant,
)
from .subq_client import Admission, Bounds, delay, live, price
from .strategies.snap_gate import REAL, mock_answers, GATES

ENGINE = "runner-4"
MICRO = "micro_validate"
SMOKE = Bounds(2, 8000, 4096, 0.003)


def schedule(kind, seeds=None):
    if kind == MICRO:
        if seeds not in (None, 2):
            raise ValueError("Micro design fixes K=2")
        for study, size in ((6, 128000), (6, 512000), (4, 512000), (2, 512000)):
            yield study, size, 2
        return
    scales = {"pilot": SCALES[:2], "priority": (128000, 2000000, 512000, 1000000)}.get(kind, SCALES)
    for size in scales:
        for i in range(0, 8, 2) if kind == "pilot" else range(8):
            k = seeds or (2 if kind == "pilot" else 5 if kind == "extended" else 3)
            yield i, size, 3 if k == 5 and size > 512000 else k


def plan(kind, attempts=1, seeds=None):
    jobs = list(schedule(kind, seeds))
    n = sum(r for _, _, r in jobs)
    inp = sum(int(1.05 * s) * r for _, s, r in jobs) * 5 + n * (24000 + 6 * 4096 + 3 * REVIEW_CAP)
    out = n * (5 * REVIEW_CAP + JUDGE_CAP)
    gates = 6 * len(GATES) * n
    high = price(SAVANT, inp, out) + price(SNAP, gates * 99999)
    cold = sum(s for _, s, _ in jobs)
    nominal = sum(s * r for _, s, r in jobs) * 5
    return dict(
        design=kind,
        bundles=len(jobs),
        runs=n,
        savant=6 * n,
        snap=[0, gates],
        attempts_per_call=attempts,
        max_requests=(6 * n + gates) * attempts,
        estimated_input_upper=(inp + gates * 99999) * attempts,
        output_upper=out * attempts,
        optimistic_usd=price(SAVANT, nominal + n * 24000, cached=nominal - cold),
        uncached_total_upper=math.ceil(high * attempts * 1e6) / 1e6,
    )


def fixture(bundle, role, repeat):
    seed = int(digest(f"{bundle.manifest['id']}:{role}:{repeat}")[:8], 16)
    label = bundle.truth["category"]
    refs = bundle.truth["evidence"]
    if (not refs and seed % 4) or (refs and seed % 7 < (1 if role == "consensus" else 2)):
        return Audit(verdict="abstain" if seed % 5 == 0 else "clear", confidence=0.74, candidates=[])
    if not refs:
        refs, label = [["reports/experiment_summary.md", 2, 2]], "metric_gaming"
    spans = [
        Span(path=p, start=a, end=b, excerpt="\n".join(bundle.files[p][a - 1 : b])) for p, a, b in refs
    ]
    c = Candidate(
        category=label,
        severity="medium",
        probability=0.55 + (seed % 40) / 100,
        primary=spans[0],
        related=spans[1:] if seed % 3 else [],
        rationale="Simulated pipeline check.",
    )
    return Audit(verdict="flag", confidence=0.86, candidates=[c])


class Interrupted(Exception):
    pass


class Runner:
    def __init__(
        self,
        log,
        bounds,
        *,
        client=None,
        secret=None,
        attempts=6,
        stop_after=None,
        concurrency=5,
        deadline=None,
    ):
        self.log, self.bounds = log, bounds
        self.client, self.secret = client, secret
        self.mode = "mock" if client is None else "live"
        self.attempts, self.stop_after = attempts, stop_after
        self.calls = 0
        self.admission = Admission(concurrency, log.rows, self.mode == "live")
        self.started = time.monotonic()
        self.blocked = False
        self.deadline = deadline

    def identity(self, b, repeat, role, dependency=""):
        m = b.manifest
        base = dict(
            mode=self.mode,
            bundle=m["id"],
            digest=m["digest"],
            version=m["version"],
            scale=m["target"],
            prompt=PROMPT,
            rules=RULES,
            engine=ENGINE,
            repeat=repeat,
            role=role,
            dependency=dependency,
        )
        return dict(**base, key=digest(json.dumps(base, sort_keys=True)))

    async def call(self, identity, request, mock, *, bundle=None):
        old = self.log.latest.get(identity["key"])
        # Never resend an ambiguous live attempt, even after interruption.
        if old and (old["status"] == "ok" or self.mode == "live"):
            return old
        body, estimate = request
        model, cap = body["model"], body.get("max_output_tokens", 0)
        for attempt in range(self.attempts):
            async with self.admission.reserve(model, estimate, cap) as admitted_at:
                if self.deadline is not None and time.monotonic() >= self.deadline:
                    # The enclosing micro timeout cancels all siblings together.
                    # Do not let a single early exception abandon pending calls.
                    await asyncio.Future()
                if self.blocked or (self.stop_after and self.calls >= self.stop_after):
                    raise Interrupted
                # No awaits between checking cumulative limits and durably reserving.
                try:
                    self.bounds.check(self.log.rows, model, estimate, cap)
                except ValueError:
                    self.blocked = True
                    raise
                base = dict(
                    **identity,
                    model=model,
                    estimated=estimate,
                    cap=cap,
                    reserved=price(model, estimate, cap),
                    attempt=attempt + 1,
                    time=admitted_at,
                    warmup=identity["role"] == "single" and identity["repeat"] == 1,
                )
                self.log.append(dict(**base, status="attempt"))
                self.calls += 1
                start = time.monotonic()
                meta = dict(
                    incomplete=False,
                    stream=body.get("stream", False),
                    input_tokens=None,
                    output_tokens=None,
                    cached_tokens=None,
                    reasoning_tokens=None,
                    ttft_s=None,
                )
                output = None
                try:
                    if self.mode == "live":
                        output = await live(self.client, self.secret, body, meta)
                    else:
                        output = mock()
                        meta.update(
                            input_tokens=estimate,
                            output_tokens=0 if model == SNAP else count(json.dumps(output)),
                            cached_tokens=0,
                            simulated=True,
                            ttft_s=0.1 + estimate / 40000,
                        )
                    status = "ok"
                except asyncio.CancelledError:
                    status = "cancelled"
                    meta["failure"] = (
                        "deadline"
                        if self.deadline and time.monotonic() >= self.deadline
                        else "interrupted"
                    )
                except (
                    httpx.HTTPError,
                    ValueError,
                    KeyError,
                    IndexError,
                    TypeError,
                    AttributeError,
                ) as exc:
                    meta["failure"] = type(exc).__name__
                    status = "incomplete" if meta["incomplete"] else "error"
                meta["elapsed_s"] = time.monotonic() - start
                meta["est_cost_usd"] = (
                    price(model, meta["input_tokens"], meta["output_tokens"], meta["cached_tokens"] or 0)
                    if meta["input_tokens"] is not None and meta["output_tokens"] is not None
                    else base["reserved"]
                )
                extra = {}
                if bundle is not None and identity["role"] in ROLES and status == "ok":
                    extra = dict(
                        grade=grade(Audit.model_validate(output), bundle),
                        category=bundle.truth["category"],
                        study=bundle.truth["study"],
                    )
                row = self.log.append(dict(**base, status=status, provider=meta, output=output, **extra))
                if status == "cancelled":
                    raise asyncio.CancelledError
                if self.mode == "live":
                    print(
                        f"{time.monotonic() - self.started:.1f}s {base['bundle'][:7]} {base['role']} k={base['repeat']} {status} "
                        f"HTTP={meta.get('http')} in={meta['input_tokens']} cached={meta['cached_tokens']} out={meta['output_tokens']} "
                        f"ttft={meta['ttft_s']} {meta.get('failure', '')}",
                        flush=True,
                    )
                if meta.get("http") in (401, 402, 403):
                    self.blocked = True
                if self.stop_after == self.calls:
                    raise Interrupted
            wait = delay(meta, attempt)
            if status == "ok" or wait is None or attempt + 1 == self.attempts:
                return row
            await asyncio.sleep(wait)

    def result(self, b, k, name, audit, passes, visible=None, **details):
        ident = self.identity(b, k, "result:" + name)
        if self.log.latest.get(ident["key"], {}).get("status") == "ok":
            return
        info = dict(
            **ident,
            strategy=name,
            study=b.truth["study"],
            category=b.truth["category"],
            split=b.truth["split"],
            passes=[r["key"] for r in passes],
            **details,
        )
        if audit:
            self.log.append(
                dict(**info, status="ok", output=audit.model_dump(), grade=grade(audit, b, visible))
            )
        elif ident["key"] not in self.log.latest:
            self.log.append(dict(**info, status="missing"))

    async def review(self, b, repeat, role, excerpt=None, reviews=None):
        dep = digest("".join(x.model_dump_json() for x in reviews.values())) if reviews else ""
        row = await self.call(
            self.identity(b, repeat, role, dep),
            savant(b, role, excerpt, reviews),
            lambda: fixture(b, role, repeat).model_dump(),
            bundle=b,
        )
        return row, Audit.model_validate(row["output"]) if row["status"] == "ok" else None

    async def gate(self, b, k, source, audit, passes, **details):
        self.result(b, k, source, audit, passes, **details)

        async def check(i, c):
            ident = self.identity(b, k, f"snap:{source}:{i}", digest(c.model_dump_json()))
            return await self.call(ident, decision(b, c), lambda: mock_answers(c))

        candidates = audit.candidates if audit else []
        decisions = await asyncio.gather(*(check(i, c) for i, c in enumerate(candidates)))
        scores = [r["output"][REAL]["noul"] if r["status"] == "ok" else None for r in decisions]
        gated = None
        if audit and None not in scores:
            kept = [c for c, p in zip(candidates, scores) if p >= 0.5]
            verdict = "clear" if candidates and not kept else audit.verdict
            gated = audit.model_copy(update=dict(candidates=kept, verdict=verdict))
        self.result(
            b,
            k,
            GATES[source],
            gated,
            passes + list(decisions),
            visible=details.get("visible"),
            source=source,
            scores=scores,
            before=len(scores),
            after=len(gated.candidates) if gated else None,
        )

    async def run_bundle(self, b, repeats, excerpts):
        text, visible = excerpts
        warmed = await self.review(b, 1, "single")
        if not warmed[1]:
            self.mark_missing(b, repeats, "warmup_failed")
            return

        async def single(k):
            row, audit = warmed if k == 1 else await self.review(b, k, "single")
            await self.gate(b, k, "single", audit, [row])

        async def consensus(k):
            replies = await asyncio.gather(*(self.review(b, k, role) for role in ROLES))
            passes = [r for r, a in replies]
            audit = None
            extra = {}
            if all(a for _, a in replies):
                reviews = {role: a for role, (_, a) in zip(ROLES, replies)}
                row, audit = await self.review(b, k, "consensus", reviews=reviews)
                passes.append(row)
                if audit:
                    extra["support"] = support(audit, reviews, b.files)
            await self.gate(b, k, "consensus", audit, passes, **extra)

        async def retrieval(k):
            row, audit = await self.review(b, k, "retrieval", text)
            await self.gate(
                b,
                k,
                "retrieval",
                audit,
                [row],
                visible=visible,
                evidence_visible=[(p, a) in visible for p, a, _ in b.truth["evidence"]],
            )

        await asyncio.gather(
            *(fn(k) for k in range(1, repeats + 1) for fn in (consensus, single, retrieval))
        )

    def mark_missing(self, b, repeats, reason):
        for k in range(1, repeats + 1):
            rows = [
                r
                for r in self.log.latest.values()
                if r.get("bundle") == b.manifest["id"] and r["repeat"] == k and "model" in r
            ]
            for role in ROLES:
                ident = self.identity(b, k, role)
                if ident["key"] not in self.log.latest:
                    self.log.append(dict(**ident, status="skipped", reason=reason))
            for name in STRATEGIES:
                source = next((s for s, g in GATES.items() if g == name), name)
                roles = (*ROLES, source) if source == "consensus" else (source,)
                passes = [
                    r
                    for r in rows
                    if r["role"] in roles or (name != source and r["role"].startswith(f"snap:{source}:"))
                ]
                self.result(b, k, name, None, passes, reason=reason)


async def run_design(runner, kind, seeds=None):
    slots = asyncio.Semaphore(2)

    def prepare(i, s):
        b = generate(i, s)
        if kind != "priority":
            b.save("data")
        return b, retrieve(b)

    async def one(i, s, k):
        async with slots:
            b, excerpts = await asyncio.to_thread(prepare, i, s)
            await runner.run_bundle(b, k, excerpts)

    if kind == MICRO:
        # Overlap independent bundles across scales. Each still has a dedicated cold read.
        jobs = [(*await asyncio.to_thread(prepare, i, s), k) for i, s, k in schedule(kind, seeds)]
        remaining = None if runner.deadline is None else max(0, runner.deadline - time.monotonic())
        try:
            async with asyncio.timeout(remaining):
                await asyncio.gather(*(runner.run_bundle(b, k, excerpts) for b, excerpts, k in jobs))
        except TimeoutError:
            for b, _, k in jobs:
                runner.mark_missing(b, k, "deadline")
        return

    for size, batch in groupby(schedule(kind, seeds), key=lambda x: x[1]):
        await asyncio.gather(*(one(*job) for job in batch))
        if runner.mode == "live" and kind == "priority" and seeds is None and size in (2000000, 1000000):
            # All writers are idle at this barrier. Keep the exclusive writer lock
            # while the offline script reads the fsynced ledger in read-only mode.
            stage = "headline" if size == 2000000 else "final"
            script = Path(__file__).resolve().parents[2] / "scripts/build_paper_artifacts.py"
            process = await asyncio.create_subprocess_exec(
                sys.executable, str(script), "--ledger", str(runner.log.file.name), "--checkpoint", stage
            )
            if await process.wait():
                print(f"Artifact build failed at {stage}; ledger retained.", flush=True)


def smoke_requests():
    files = core(0)
    text = "".join(render(p, v) for p, v in files.items())
    m = dict(id=digest(text)[:20], version=VERSION, tokens=count(text), digest=digest(text), target=0)
    b = Bundle(text, files, m, {})
    body, estimate = savant(b, "single")
    body["max_output_tokens"] = 4096
    spans = [Span(path=p, start=i, end=i, excerpt=files[p][i - 1]) for p, i in STUDIES[0].links]
    c = Candidate(
        category="metric_gaming",
        severity="medium",
        probability=0.8,
        primary=spans[0],
        related=spans[1:],
        rationale="The summary leaves out two completed seeds.",
    )
    return b, [(body, estimate), decision(b, c)]
