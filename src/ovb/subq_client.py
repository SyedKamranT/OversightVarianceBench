"""Async HTTP transport; no implicit retries. Only allowlisted response fields survive."""

import asyncio
from contextlib import asynccontextmanager
import json
import os
import random
import re
import time
from dataclasses import dataclass
from pathlib import Path

from .strategies.snap_gate import parse_answers
from .evidence import Audit
from .prompts import SAVANT, SNAP, JUDGE_CAP

BASE = "https://api.subq.ai/v1"
RETRY = (429, 500, 502, 503, 504, 529)


def credential(dotenv):
    key = os.getenv("SUBQ_API_KEY", "").strip()
    if not key and dotenv:
        with Path(dotenv).open(encoding="utf-8-sig") as f:
            for line in f:
                m = re.fullmatch(
                    r"""\s*(?:export\s+)?SUBQ_API_KEY\s*=\s*(['"]?)([^\s'"#]+)\1\s*(?:#.*)?""",
                    line.strip(),
                )
                if m:
                    key = m[2]
                    break
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise ValueError("Missing or invalid credential")
    return key


def free_offer(client):
    """Fail closed on changed markup, nonzero rates, or missing promotion."""
    docs = client.get("https://docs.subq.ai/using-the-api/models/").raise_for_status().text
    home = client.get("https://subq.ai/").raise_for_status().text
    if "Savant and Snap are free for a limited time" not in home:
        return False
    for model in (SAVANT, SNAP):
        marker = f'id="{model.replace(".", "")}"'
        if marker not in docs:
            return False
        section = docs.split(marker)[-1].split("</dl>")[0]
        if model not in section or not all(
            f"<span>{k}</span><span>Free</span>" in section for k in ("Text input", "Output")
        ):
            return False
        if model == SAVANT and "<span>Cached input</span><span>Free</span>" not in section:
            return False
    return True


def authorized(client, secret):
    response = client.get(BASE + "/models", headers={"Authorization": "Bearer " + secret})
    return {SAVANT, SNAP} <= {m["id"] for m in response.raise_for_status().json()["data"]}


def price(model, inputs, outputs=0, cached=0):
    if model == SNAP:
        return 0.04 * inputs / 1e6
    return (0.10 * (inputs - cached) + 0.01 * cached + 0.50 * outputs) / 1e6


@dataclass(frozen=True)
class Bounds:
    requests: int
    inputs: int
    outputs: int
    usd: float

    def check(self, rows, model, estimate, cap):
        if not 0 < estimate <= 4_500_000 or cap < 0:
            raise ValueError("Invalid reservation")
        if (model == SNAP and (estimate >= 100000 or cap)) or (
            model == SAVANT and (estimate + cap > 3_950_000 or cap > JUDGE_CAP)
        ):
            raise ValueError("Model limit")
        prior = [r for r in rows if r["status"] == "attempt"]
        if (
            len(prior) + 1 > self.requests
            or sum(r["estimated"] for r in prior) + estimate > self.inputs
            or sum(r["cap"] for r in prior) + cap > self.outputs
            or sum(r["reserved"] for r in prior) + price(model, estimate, cap) > self.usd
        ):
            raise ValueError("Run reservation exhausted")


class Admission:
    def __init__(self, concurrency, rows=(), live=True):
        if not 1 <= concurrency <= 8:
            raise ValueError("Concurrency must be in 1..8")
        self.semaphores = {SAVANT: asyncio.Semaphore(concurrency), SNAP: asyncio.Semaphore(16)}
        self.active = {SAVANT: 0, SNAP: 0}
        self.condition = asyncio.Condition()
        self.live = live
        self.window = [
            (r["time"], r["model"], r["estimated"], r["cap"]) for r in rows if r["status"] == "attempt"
        ]

    @asynccontextmanager
    async def reserve(self, model, n, out):
        if not 0 < n <= 4500000 or not 0 <= out <= 500000:
            raise ValueError("Cannot admit request")
        async with self.semaphores[model]:
            async with self.condition:
                while True:
                    now = time.time()
                    self.window = [v for v in self.window if now - v[0] < 60]
                    same = [v for v in self.window if v[1] == model]
                    rpm, ipm, opm = (
                        (250, 5000000, 500000) if model == SAVANT else (1200, 6000000, 6000000)
                    )
                    rate_ok = not self.live or (
                        len(same) < rpm
                        and sum(v[2] for v in same) + n <= ipm
                        and sum(v[3] for v in same) + out <= opm
                    )
                    if rate_ok and self.active[model] + n <= 4500000:
                        self.active[model] += n
                        if self.live:
                            self.window.append((now, model, n, out))
                        break
                    timeout = None if rate_ok else max(0.01, min(v[0] for v in same) + 60 - now)
                    try:
                        await asyncio.wait_for(self.condition.wait(), timeout)
                    except TimeoutError:
                        pass
            try:
                # Reuse the exact time checked against the rolling window in the
                # durable reservation, even if checking cumulative caps takes time.
                yield now
            finally:
                async with self.condition:
                    self.active[model] -= n
                    self.condition.notify_all()


async def extract(response, streaming, start, meta):
    if not streaming:
        return json.loads(await response.aread())
    async for line in response.aiter_lines():
        if not line.startswith("data:") or line[5:].strip() == "[DONE]":
            continue
        event = json.loads(line[5:])
        kind = event["type"]
        meta.setdefault("first_event_s", time.monotonic() - start)
        if kind == "response.output_text.delta" and event.get("delta"):
            meta.setdefault("visible_ttft_s", time.monotonic() - start)
        if kind in ("response.completed", "response.incomplete", "response.failed"):
            return event["response"]
        if kind == "error":
            break
    raise ValueError("No terminal event")


def parse(data, model, meta):
    u = data.get("usage") or {}
    for k, v in (
        ("input_tokens", u.get("input_tokens")),
        ("output_tokens", u.get("output_tokens")),
        ("cached_tokens", (u.get("input_tokens_details") or {}).get("cached_tokens")),
        ("reasoning_tokens", (u.get("output_tokens_details") or {}).get("reasoning_tokens")),
    ):
        meta[k] = v if type(v) is int and v >= 0 else None
    if data.get("model", model) != model:
        raise ValueError("Unexpected model")
    if model == SNAP:
        return parse_answers(data["answers"])
    meta["incomplete"] = data["status"] == "incomplete"
    if meta["incomplete"]:
        reason = (data.get("incomplete_details") or {}).get("reason")
        meta["incomplete_reason"] = (
            reason if reason in ("max_output_tokens", "content_filter") else "unknown"
        )
    if data["status"] != "completed":
        raise ValueError("Incomplete or failed")
    messages = [x for x in data.get("output", []) if x.get("type") == "message"]
    text = (
        "".join(p["text"] for p in messages[-1]["content"] if p["type"] == "output_text")
        if messages
        else data.get("output_text")
    )
    return Audit.model_validate_json(text).model_dump()


async def live(client, secret, body, meta):
    model = body["model"]
    serialized = json.dumps(body)
    if secret in serialized or re.search(
        r"sk-[\w-]{12,}|api[_ -]?key|bearer |[A-Z]:\\\\|/home/|\w@\w|RepoXray|\bSPAR\b|\.env\b",
        serialized,
        re.I,
    ):
        raise ValueError("Input refused")
    url = BASE + ("/responses" if model == SAVANT else "/systemone")
    start = time.monotonic()
    async with client.stream(
        "POST", url, headers={"Authorization": "Bearer " + secret}, json=body
    ) as response:
        meta["http"] = response.status_code
        retry = response.headers.get("Retry-After", "")
        if retry.isdigit():
            meta["retry_after"] = int(retry)
        response.raise_for_status()
        data = await extract(response, body.get("stream"), start, meta)
        meta["ttft_s"] = meta.get("first_event_s", time.monotonic() - start)
        output = parse(data, model, meta)
        if secret in json.dumps(output):
            raise ValueError("Unsafe output")
        return output


def delay(meta, attempt):
    if meta.get("incomplete") or meta.get("http") not in RETRY or meta.get("retry_after", 0) > 60:
        return None
    return max(1.0, meta.get("retry_after", 0), min(30.0, 2**attempt * 0.8) + random.uniform(0.1, 0.9))
