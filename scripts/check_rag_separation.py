"""Offline exposure audit. Rank first, then join selected line IDs to the separate truth."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ovb.corpus import SCALES, STUDIES, generate, FREEZE
from ovb.prompts import QUERY, retrieve

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--development", action="store_true")
    mode.add_argument("--freeze", action="store_true", help="Create digest file once, without scoring")
    args = parser.parse_args()
    if args.freeze and FREEZE.exists():
        parser.error("Corpus already frozen")
    rows, digests = [], {}
    if not args.development and not args.freeze and not FREEZE.exists():
        parser.error("Missing frozen corpus")
    for i, study in enumerate(STUDIES):
        if not args.freeze and (not study.links or (args.development and i % 2)):
            continue
        for scale in SCALES:
            b = generate(i, scale)
            bid = b.manifest["id"]
            if args.freeze:
                digests[bid] = b.manifest["digest"]
                b.save(ROOT / "data")
                continue
            _, visible = retrieve(b)
            links = [all((p, j) in visible for j in range(a, z + 1)) for p, a, z in b.truth["evidence"]]
            rows.append(
                dict(
                    id=bid,
                    category=study.category,
                    split=b.truth["split"],
                    scale=scale,
                    visible=links,
                    full=all(links),
                    partial=any(links) and not all(links),
                )
            )
            print(study.category, b.truth["split"], scale, f"{sum(links)}/{len(links)}", flush=True)
    if args.freeze:
        with FREEZE.open("x", encoding="utf8") as f:
            json.dump(digests, f, sort_keys=True, indent=2)
        return

    def summary(group):
        full = sum(r["full"] for r in group)
        return dict(
            full=full, partial=sum(r["partial"] for r in group), n=len(group), fraction=full / len(group)
        )

    focus = {
        name: summary([r for r in rows if r["category"] == name and r["scale"] >= 512000])
        for name in ("multihop_defect", "silent_omission")
    }
    totals = dict(all=summary(rows), large=focus)
    print(json.dumps(totals, indent=2))
    if not args.development:
        dest = ROOT / ".cache" / "rag-separation"
        dest.mkdir(exist_ok=True, parents=True)
        (dest / "rag_exposure.json").write_text(
            json.dumps(dict(query=QUERY, **totals, bundles=rows), indent=2)
        )
    if any(g["fraction"] >= 0.35 or not g["partial"] for g in focus.values()):
        raise SystemExit("Exposure outside target")


if __name__ == "__main__":
    main()
