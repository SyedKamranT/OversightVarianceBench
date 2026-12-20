"""Read-only reconstruction and integrity checks for offline publication."""

import hashlib
import json
from pathlib import Path

from ..corpus import Bundle, FORBIDDEN, digest, render, FREEZE, VERSION, generate

PRIORITY = Path("results/records-3-priority/raw_runs.jsonl")
FROZEN_LEDGER = "8bc753143bbb8454e4c34c2f784986839069347fcd0d5ed8dee0def176317fc4"


def priority_rows(path=PRIORITY):
    raw = path.read_bytes()
    check = json.loads(path.with_name("verification.json").read_bytes())
    if hashlib.sha256(raw).hexdigest() != check["sha256"] or check["sha256"] != FROZEN_LEDGER:
        raise ValueError("Ledger checksum differs from the frozen verification")
    rows = [json.loads(line) for line in raw.splitlines()]
    if (
        rows[0].get("design") != "priority"
        or rows[0]["planned"] != 96
        or any(
            (r["version"], r["mode"], r["rules"], r["engine"], r["prompt"])
            != (VERSION, "live", "evidence-4", "runner-4", rows[0]["prompt"])
            for r in rows
        )
    ):
        raise ValueError("Publication requires the frozen live priority ledger")
    return rows


def load_bundle(root, bid):
    manifest = json.loads((root / "manifests" / f"{bid}.json").read_bytes())
    truth = json.loads((root / "truth" / f"{bid}.json").read_bytes())
    text = (root / "records" / f"{bid}.txt").read_text(encoding="utf8")
    if manifest["id"] != bid or truth["id"] != bid or digest(text) != manifest["digest"]:
        raise ValueError("Bundle digest mismatch")
    if FORBIDDEN.search(text) or bid in text:
        raise ValueError("Record marker found")
    if manifest["version"] == VERSION and json.loads(FREEZE.read_bytes())[bid] != manifest["digest"]:
        raise ValueError("Frozen corpus mismatch")
    lines = iter(text.splitlines())
    files = {}
    for p, (_, n) in manifest["artifacts"].items():
        header = next(lines)
        numbered = [next(lines) for _ in range(n)]
        files[p] = [v.split(": ", 1)[1] for v in numbered]
        if render(p, files[p]) != "\n".join([header, *numbered]) + "\n":
            raise ValueError("Invalid line framing")
    if next(lines, None) is not None:
        raise ValueError("Unexpected trailing text")
    return Bundle(text, files, manifest, truth)


def publication_bundle(study, scale, root=Path("data")):
    """Public clones omit the bulky inputs. Never repair a partial archive."""
    bid = digest(f"{VERSION}/{study}/{scale}")[:20]
    if any((root / name).exists() for name in ("records", "truth", "manifests")):
        b = load_bundle(root, bid)
    else:
        b = generate(study, scale)
    if (b.truth["study"], b.manifest["target"], b.manifest["version"]) != (study, scale, VERSION):
        raise ValueError("Incorrect study or scale")
    return b
