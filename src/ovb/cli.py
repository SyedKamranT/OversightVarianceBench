import argparse
import asyncio
import json
import math
import time
from contextlib import ExitStack
from pathlib import Path
import httpx
from filelock import FileLock
from .corpus import SCALES, VERSION, FREEZE, generate
from .runner import MICRO
from .ledger import ledger
from .runner import SMOKE, ENGINE, RULES, PROMPT, Interrupted, Runner, plan, run_design, smoke_requests
from .subq_client import Bounds, authorized, credential, free_offer


async def execute(args, log, bounds, secret):
    async with httpx.AsyncClient(
        trust_env=False, follow_redirects=False, timeout=httpx.Timeout(900, connect=25)
    ) as client:
        runner = Runner(
            log,
            bounds,
            client=None if args.mock else client,
            secret=secret,
            attempts=1 if args.smoke else args.attempts,
            stop_after=args.stop_after,
            concurrency=args.concurrency,
            deadline=args.deadline,
        )
        if args.smoke:
            b, requests = smoke_requests()
            for role, req in zip(("single", "snap"), requests):
                await runner.call(runner.identity(b, 1, role), req, None)
        else:
            await run_design(runner, args.preset, args.seeds)
        return runner.calls


def main(kind="matrix"):
    parser = argparse.ArgumentParser(description="Static research audits. Defaults to offline dry run.")
    actions = parser.add_mutually_exclusive_group()
    for flag in ("dry-run", "generate", "mock", "smoke", "live"):
        actions.add_argument("--" + flag, action="store_true")
    parser.add_argument(
        "--preset",
        choices=("pilot", "full", "priority", MICRO),
        default="pilot" if kind == "pilot" else "full",
    )
    parser.add_argument("--seeds", type=int, choices=range(1, 11))
    parser.add_argument("--extended", action="store_true")
    parser.add_argument("--concurrency", type=int, default=5, choices=range(1, 9))
    parser.add_argument("--attempts", type=int, choices=range(1, 7), default=6)
    parser.add_argument("--dotenv", type=Path, default=Path("../.env"))
    parser.add_argument("--stop-after", type=int)
    parser.add_argument("--max-estimated-usd", "--max-usd", type=float)
    for k in ("requests", "input", "output"):
        parser.add_argument("--max-" + k, type=int)
    a = parser.parse_args()
    start = time.monotonic()
    if a.generate:
        for i in range(8):
            for scale in SCALES:
                generate(i, scale).save("data")
        print(f"32 bundles saved in {time.monotonic() - start:.2f}s")
        return 0
    if a.extended:
        a.seeds = 5
    a.deadline = None
    if a.preset == MICRO:
        if a.seeds not in (None, 2) or a.smoke:
            parser.error("Micro-validation requires K=2 and cannot run as a smoke test")
        a.seeds = None
        if a.live:
            a.deadline = start + 900
            if not FREEZE.is_file():
                parser.error("Missing frozen records-3 digests")
    if a.stop_after and not a.mock:
        parser.error("--stop-after requires --mock")
    budget = a.max_estimated_usd
    if budget is None:
        budget = {MICRO: 10.0, "pilot": 15.0}.get(a.preset, 120.0)
    if a.preset == MICRO and budget > 10:
        parser.error("The micro-validation budget cannot exceed USD 10")
    base = plan(a.preset, 1, a.seeds)
    high = plan(a.preset, a.attempts, a.seeds)

    def limit(arg, key):
        return min(arg, high[key]) if arg is not None else high[key]

    bounds = Bounds(
        limit(a.max_requests, "max_requests"),
        limit(a.max_input, "estimated_input_upper"),
        limit(a.max_output, "output_upper"),
        budget,
    )
    if a.smoke:
        bounds = SMOKE
    else:
        print(
            json.dumps(
                dict(
                    **base, attempt_limit=a.attempts, hard_bounds=vars(bounds), concurrency=a.concurrency
                ),
                indent=2,
            ),
            flush=True,
        )
        if not (a.mock or a.live):
            return 0
        if (
            not math.isfinite(budget)
            or budget < base["uncached_total_upper"]
            or bounds.requests < base["max_requests"]
            or bounds.inputs < base["estimated_input_upper"]
            or bounds.outputs < base["output_upper"]
        ):
            parser.error("Caps cannot cover one worst-case pass of the design")
    mode = "mock" if a.mock else "live"
    design = a.preset + (f"-k{a.seeds}" if a.seeds else "")
    path = (
        Path("results/mock") / (design + ".jsonl")
        if a.mock
        else Path("results/records-3-micro/raw_runs.jsonl")
        if design == MICRO
        else Path("results/records-3-priority/raw_runs.jsonl")
        if design == "priority"
        else Path("results/raw_runs.jsonl")
        if design == "pilot"
        else Path("results") / design / "raw_runs.jsonl"
    )
    if a.smoke:
        path = Path("results/live/smoke.jsonl")
    if a.live and design == "priority" and path.with_name("verification.json").is_file():
        parser.error("The verified priority archive is frozen; no requests sent.")
    with ExitStack() as stack:
        log = stack.enter_context(ledger(path))
        if a.live and design == MICRO and log.rows:
            parser.error("Micro-validation already recorded. No repeat or resume permitted.")
        if a.smoke and log.rows:
            print("Existing smoke preserved; no requests sent.")
            return 0
        identity = dict(mode=mode, version=VERSION, prompt=PROMPT, rules=RULES, engine=ENGINE)
        if any(any(r.get(k) != v for k, v in identity.items()) for r in log.rows):
            parser.error("Incompatible ledger; refusing to mix runs")
        if a.live and design == "priority":
            if not FREEZE.is_file():
                parser.error("Missing frozen records-3 digests")
            if log.rows and (
                log.rows[0]["design"] != design
                or log.rows[0]["limits"] != vars(bounds)
                or log.rows[0]["concurrency"] != a.concurrency
            ):
                parser.error("Priority resume requires the original design and limits")
        secret = None
        if not a.mock:
            stack.enter_context(FileLock("results/transport.lock", timeout=0))
            with httpx.Client(trust_env=False, follow_redirects=False, timeout=30) as client:
                try:
                    if not free_offer(client):
                        parser.error("Current free pricing unconfirmed; no inference sent")
                    secret = credential(a.dotenv)
                    if not authorized(client, secret):
                        parser.error("Model access unconfirmed; no inference sent")
                except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError) as exc:
                    parser.error(f"Preflight blocked: {type(exc).__name__}; no inference sent")
            print("Free promotion, model prices and key access confirmed.", flush=True)
        if not log.rows:
            log.append(
                dict(
                    **identity,
                    key="design",
                    status="plan",
                    design=design,
                    planned=base["runs"],
                    concurrency=a.concurrency,
                    limits=vars(bounds),
                    deadline_s=900 if a.deadline else None,
                    time=time.time(),
                )
            )
        try:
            calls = asyncio.run(execute(a, log, bounds, secret))
        except Interrupted:
            print("Stopped with saved reservations and replies.")
            return 75
        failed = sum(r["status"] not in ("ok", "plan") for r in log.latest.values())
        print(f"{path}: {calls} new attempts, {failed} unresolved, {time.monotonic() - start:.2f}s")
        return int(bool(failed))
