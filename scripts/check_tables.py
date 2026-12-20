"""Validate generated booktabs fragments and typeset them with a local TeX installation."""

import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def validate(path):
    text = path.read_text(encoding="ascii")
    if re.search(r"(?<!\\)_|\b(?:128000|512000|1000000|2000000|1000K|2000K)\b", text):
        raise ValueError(f"{path}: unescaped underscore or raw context scale")
    parts = re.findall(r"\\begin{tabular}{@{}(l[r]*)@{}}(.*?)\\end{tabular}", text, re.S)
    if not parts or len(parts) != text.count(r"\begin{tabular}") or text.count("{") != text.count("}"):
        raise ValueError(f"{path}: malformed fragment")
    for align, body in parts:
        if re.findall(r"\\(toprule|midrule|bottomrule)", body) != ["toprule", "midrule", "bottomrule"]:
            raise ValueError(f"{path}: missing rules")
        rows = [line for line in body.splitlines() if line.strip() and not line.startswith("\\")]
        if not rows or any(
            len(re.split(r"(?<!\\)&", line)) != len(align) or not line.endswith(r"\\") for line in rows
        ):
            raise ValueError(f"{path}: malformed row")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--static-only", action="store_true")
    args = p.parse_args()
    files = sorted((ROOT / "paper_artifacts/tables").glob("*.tex"))
    if not files:
        raise SystemExit("No tables found")
    for f in files:
        validate(f)
    print(f"{len(files)} table fragments passed static checks.", flush=True)
    if args.static_only:
        return
    if shutil.which("pdflatex"):
        cmd = ["pdflatex", "-no-shell-escape", "-halt-on-error", "-interaction=nonstopmode"]
    elif shutil.which("tectonic"):
        cmd = ["tectonic", "--only-cached", "--keep-logs"]
    else:
        raise SystemExit(
            "Compilation unavailable: install local pdflatex or cached Tectonic with booktabs and graphicx"
        )
    cache = ROOT / ".cache"
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        folder = Path(tmp)
        parts = [
            r"\documentclass[10pt]{article}",
            r"\usepackage{booktabs,graphicx}",
            r"\setlength{\textwidth}{500pt}\setlength{\textheight}{680pt}",
            r"\begin{document}",
        ]
        for f in files:
            shutil.copyfile(f, folder / f.name)
            parts.append(r"\input{" + f.name + r"}\par\clearpage")
        parts.append(r"\end{document}")
        (folder / "check.tex").write_text("\n".join(parts), encoding="ascii")
        proc = subprocess.run(
            [*cmd, "check.tex"], cwd=folder, capture_output=True, text=True, errors="replace"
        )
        log = folder / "check.log"
        details = log.read_text(errors="replace") if log.exists() else proc.stdout + proc.stderr
        if proc.returncode or not (folder / "check.pdf").is_file() or "Overfull" in details:
            raise SystemExit(details[-4000:])
        print(f"Compiled {len(files)} tables with {cmd[0]}.")


if __name__ == "__main__":
    main()
