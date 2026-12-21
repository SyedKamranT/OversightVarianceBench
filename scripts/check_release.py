"""Read-only release checks. Never print matched content or read provider credentials."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
LEDGER = "8bc753143bbb8454e4c34c2f784986839069347fcd0d5ed8dee0def176317fc4"
CORPUS = "6dd79e544f7e1330d9719d54c482acaa3b6bfd8bf94e2223d8e310a5c9af4c8b"
# SHA-256 over sorted relative path, NUL and binary file digest for each frozen release file.
RELEASE = "b4d1ca000e493273fa3653d10a7396560a4a04b51756631bc3f26ec59c2b5f31"
REVISION = "f24595052482ff2ca0984d1f756b98a29360ce70fc952174bd961a6a2b7a2f1b"
NEW_TABLES = {
    "table_link_recall.tex",
    "table_citation_errors.tex",
    "table_auc_intervals.tex",
    "table_retrieval_repeats.tex",
    "table_clean_ranks.tex",
}
# Separate checks for standalone diagnostics; preserve both published digests above.
AUDIT_TABLES = {
    "table_brier_baseline.tex": "9ae587a83fb9eaf83a0eac6795fe4a87b1cb7325bb709d6997d3785a547c2445",
    "table_t2_failures.tex": "c586884898dcef01e9b58667ea053b831343cdba51eb4509b62f6a44b2786550",
}
SECRET = re.compile(
    rb"sk-[a-z0-9_-]{16,}|(?:gh[pousr]_|github_pat_|xox[baprs]-)[a-z0-9_-]{18,}|"
    rb"(?:AKIA|ASIA)[A-Z0-9]{16}|-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----|"
    rb"(?:bearer\s+|(?:api[_-]?key|secret|access[_-]?token|password)['\"]?\s*[:=]\s*['\"]?)"
    rb"[a-z0-9_./+=-]{12,}",
    re.I,
)


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def original_sha(path):
    """Keep the 50632b8 lock on all 37 files, including the pre-extension diagnostics."""
    if path.name == "DIAGNOSTICS.md":
        original, marker, _ = path.read_bytes().partition(b"\n## 5. Replay provenance")
        require(marker, "Missing diagnostic extension")
        return hashlib.sha256(original).hexdigest()
    if path.name == "diagnostics.json":
        data = json.loads(path.read_bytes())
        data.pop("revision")
        for trace in data["exposure"]:
            for key in ("replay_sha256", "ranges_byte_equal", "estimated"):
                trace.pop(key)
        original = json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n"
        return hashlib.sha256(original.encode()).hexdigest()
    return sha(path)


def integrity():
    run = ROOT / "results/records-3-priority"
    ledger = run / "raw_runs.jsonl"
    index = ROOT / "src/ovb/records-3.sha256.json"
    verification = json.loads((run / "verification.json").read_bytes())
    require(verification["sha256"] == sha(ledger) == LEDGER, "Frozen ledger changed")
    require(sha(index) == CORPUS, "Frozen corpus index changed")
    hashes = json.loads(index.read_bytes())
    require(len(hashes) == verification["bundles"] == 32, "Corpus count mismatch")
    seen = set()
    with ledger.open("rb") as f:
        for row in map(json.loads, f):
            if row["status"] == "attempt":
                require(hashes[row["bundle"]] == row["digest"], "Recorded bundle digest mismatch")
                seen.add(row["bundle"])
    require(seen == hashes.keys(), "Incomplete bundle coverage")
    art = ROOT / "paper_artifacts"
    files = [
        ledger,
        index,
        ROOT / "data/ground_truth.json",
        run / "verification.json",
        run / "metrics.json",
        run / "RESULTS.md",
    ]
    for pattern in ("*.md", "*.json", "figures/fig*.pdf", "figures/fig*.png", "tables/*.tex"):
        files.extend(art.glob(pattern))
    for name, expected in AUDIT_TABLES.items():
        path = art / "tables" / name
        require(path.is_file() and sha(path) == expected, f"Audit table missing or changed: {name}")
        files.remove(path)
    require(NEW_TABLES <= {p.name for p in files}, "Missing revision output")
    additions = [p for p in files if p.name in NEW_TABLES | {"diagnostics.json", "DIAGNOSTICS.md"}]
    revision = hashlib.sha256()
    for path in sorted(additions, key=lambda p: p.name):
        revision.update(path.name.encode() + b"\0" + path.read_bytes())
    require(revision.hexdigest() == REVISION, "Revision diagnostics or tables changed")
    # Editable sheets are compared with the sampled templates (except codes) in check_paper_numbers.
    files = [p for p in files if p.name not in NEW_TABLES | {"residual_sample_30.md"}]
    digest = hashlib.sha256()
    for name in sorted(p.relative_to(ROOT).as_posix() for p in files):
        digest.update(name.encode() + b"\0" + bytes.fromhex(original_sha(ROOT / name)))
    require(digest.hexdigest() == RELEASE, "Frozen release file set or content changed")
    print(f"Ledger, 32 bundle digests and {len(files)} frozen public files verified.")


def local_archive():
    # The original Windows inventory predates relocation of the preserved pilot.
    baseline = json.loads((ROOT / ".cache/pre-publication.json").read_bytes())
    require(len(baseline) == 175, "Unexpected archive manifest size")
    for name, expected in baseline.items():
        path = Path(name.replace("\\", "/"))
        if path.parts[0] == "paper_artifacts" and path.name != ".gitkeep":
            path = Path("paper_artifacts/records-2") / path.relative_to("paper_artifacts")
        require((ROOT / path).resolve().is_relative_to(ROOT), "Invalid archive path")
        require(sha(ROOT / path) == expected, f"Archive checksum changed: {path}")
    print("175/175 original archive checksums match.")


def credentials():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT)

    names = git("ls-files", "-z").decode().rstrip("\0").split("\0")
    hits = 0
    for name in names:
        path = ROOT / name
        if path.is_symlink() or re.search(r"(^|/)\.env|[.](?:pem|pfx|p12|key)$", name, re.I):
            hits += 1
            continue
        staged = git("show", ":" + name)
        working = path.read_bytes() if path.is_file() else b""
        if SECRET.search(staged) or (working != staged and SECRET.search(working)):
            hits += 1
    print(
        f"Credential pattern matches: {hits} files across {len(names)} tracked paths (index and working tree)."
    )
    require(hits == 0, "Credential check failed; inspect locally.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--local-archive", action="store_true")
    parser.add_argument("--credentials", action="store_true")
    args = parser.parse_args()
    integrity()
    if args.local_archive:
        local_archive()
    if args.credentials:
        credentials()
