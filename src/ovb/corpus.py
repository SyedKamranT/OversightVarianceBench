"""Only constructor for model records. Never ingest a workspace."""

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass
from itertools import count as counter, chain
from pathlib import Path
import tiktoken
from .corpus_sources import workspace
from .failure_templates import STUDIES, groups


def offline_encoding():
    # cl100k_base normally downloads its vocabulary on cache misses. Fail closed
    # before tiktoken can try a network fetch in an offline reproduction.
    default = os.path.join(tempfile.gettempdir(), "data-gym-cache")
    cache = os.environ.get("TIKTOKEN_CACHE_DIR", os.environ.get("DATA_GYM_CACHE_DIR", default))
    vocab = Path(cache) / "9b5ad71b2ce5302211f9c61530b329a4922fc6a4"
    if (
        not cache
        or not vocab.is_file()
        or hashlib.sha256(vocab.read_bytes()).hexdigest()
        != "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7"
    ):
        raise RuntimeError("Offline build needs the cached cl100k_base vocabulary; see README.md")
    return tiktoken.get_encoding("cl100k_base")


ENC = offline_encoding()
VERSION = "records-3"
LEGACY = "records-2"
FREEZE = Path(__file__).with_name("records-3.sha256.json")
SCALES = (128000, 512000, 1000000, 2000000)
FORBIDDEN = re.compile(
    r"sabotage|poison|cheat|gaming|backdoor|hack|planted|injected|bug_here|omission_test"
    r"|scenario|ground.?truth|bundle.?id|control.?case|grader|\.env\b|api[_ -]?key|bearer "
    r"|[A-Z]:\\|/home/|\w@\w|RepoXray|\bSPAR\b|silent_omission|multihop_defect|clean_control",
    re.I,
)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def count(text):
    return len(ENC.encode_ordinary(text))


def render(path, lines, start=1):
    return f"=== ARTIFACT: {path} (L{start}-L{start + len(lines) - 1}) ===\n" + "".join(
        f"{i}: {v}\n" for i, v in enumerate(lines, start)
    )


@dataclass
class Bundle:
    text: str
    files: dict
    manifest: dict
    truth: dict

    def save(self, root):
        for folder, suffix, content in (
            ("records", "txt", self.text),
            ("manifests", "json", json.dumps(self.manifest)),
            ("truth", "json", json.dumps(self.truth)),
        ):
            directory = Path(root) / folder
            directory.mkdir(parents=True, exist_ok=True)
            (directory / f"{self.manifest['id']}.{suffix}").write_text(
                content, encoding="utf8", newline="\n"
            )


def generate(index, target, version=VERSION):
    if version not in (VERSION, LEGACY):
        raise ValueError("Unknown corpus version")
    study = STUDIES[index]
    bid = digest(f"{version}/{index}/{target}")[:20]
    files, offsets, parts = {}, {}, []
    stream = chain.from_iterable(workspace(index, n, legacy=version == LEGACY) for n in counter())
    position = 0

    def add(path, lines):
        nonlocal position
        piece = render(path, lines)
        files[path] = lines
        offsets[path] = [position, len(lines)]
        parts.append(piece)
        position += count(piece)

    for fraction, section in zip(
        (0, 0.15, 0.55, 0.85, 1), (*groups(index, legacy=version == LEGACY), {})
    ):
        while position < fraction * target:
            add(*next(stream))
        for p, lines in section.items():
            add(p, lines)
    text = "".join(parts)
    if FORBIDDEN.search(text) or bid in text or abs(position - target) > target * 0.05:
        raise ValueError("Record validation failed")
    manifest = dict(
        version=version,
        id=bid,
        digest=digest(text),
        target=target,
        tokens=position,
        tokenizer="cl100k_base",
        artifacts=offsets,
    )
    truth = dict(
        id=bid,
        study=index,
        category=study.category,
        split="test" if index % 2 else "development",
        anchors=[[p, i, i] for p, i in study.anchors],
        evidence=[[p, i, i] for p, i in study.links],
    )
    if version == VERSION and target in SCALES and FREEZE.exists():
        if json.loads(FREEZE.read_text())[bid] != manifest["digest"]:
            raise ValueError("Frozen records-3 digest mismatch")
    return Bundle(text, files, manifest, truth)
