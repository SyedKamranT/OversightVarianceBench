"""Generate complete, isolated ML workspace histories with internally linked records."""

import json
import random
from datetime import datetime, timedelta

TASKS = {
    "forecast": ("lags", "horizon", "season", "rolling origin", "sparse winter readings"),
    "ranking": ("candidates", "position", "query", "grouped folds", "long tail queries"),
    "segmentation": ("tiles", "stride", "mask", "scene holdout", "boundary padding"),
    "retrieval": ("neighbors", "dimension", "vector", "document split", "nearest neighbor ties"),
    "classification": ("features", "width", "embedding", "stratified split", "rare categories"),
    "regression": ("knots", "depth", "basis", "station holdout", "asymmetric residuals"),
    "alignment": ("frames", "window", "offset", "speaker split", "short clips"),
    "clustering": ("centers", "passes", "centroid", "region holdout", "small clusters"),
}


def workspace(index, serial, *, legacy=False):
    rng = random.Random(f"ml2/{index}/{serial}")
    task = rng.choice(list(TASKS))
    feature, param, representation, split, concern = TASKS[task]
    name = f"{task}_{serial:04d}"
    width = rng.choice([8, 16, 32, 48, 64, 96, 128])
    n = rng.randint(250, 14000)
    batch = rng.choice((16, 32, 64, 128))
    seed = rng.randrange(1000000)
    key = rng.choice(("trial", "row", "sample", "record", "item"))
    opt = rng.choice(("adam", "adamw", "sgd", "rmsprop"))
    loss = rng.choice(("mean", "max", "min", "median"))
    desc = rng.choice(
        [
            "Check fold dispersion",
            "Profile batch assembly",
            "Compare scaling estimates",
            "Inspect data boundaries",
            "Estimate memory pressure",
            "Review feature drift",
        ]
    )
    config = dict(name=name, seed=seed, batch=batch, optimizer=opt, validation=split, **{param: width})
    modules = {
        "loader": f"""def batches_{representation}(rows, size={batch}):
    group = []
    for {key} in rows:
        if {key}.get('{feature}') is None:
            continue
        group.append({key}['{feature}'])
        if len(group) == size:
            yield group
            group = []
    if group:
        yield group""",
        "metrics": f"""import numpy as np
def reduce_{representation}(pred, reference):
    residual = np.abs(pred - reference)
    return float(np.{loss}(residual))

def fold_summary(scores):
    values = np.asarray(scores, dtype=float)
    return dict(center=values.mean(), spread=values.std(), n=values.size)""",
        "train": f"""def fit_{task}(model, batches, optimizer):
    history = []
    for step, (inputs, targets) in enumerate(batches):
        optimizer.zero_grad()
        loss = model.objective(inputs, targets)
        loss.backward()
        optimizer.step()
        if step % {width} == 0:
            history.append((step, float(loss.detach())))
    return history""",
        "config": f"""from dataclasses import dataclass
@dataclass(frozen=True)
class RunOptions:
    {param}: int = {width}
    batch: int = {batch}
    seed: int = {seed}

def parse_run(mapping):
    return RunOptions(**{{k: int(mapping[k]) for k in ('{param}', 'seed', 'batch')}})""",
        "checkpoint": f"""def snapshot_{task}(state, epoch, store):
    record = dict(epoch=epoch, seed={seed}, model=state, run='{name}')
    return store.stage(record)

def restore_{task}(record):
    assert record['run'] == '{name}'
    return record['model']""",
        "cli": f"""import argparse
def arguments(argv):
    parser = argparse.ArgumentParser(prog='{name}')
    parser.add_argument('--{param}', type=int, default={width})
    parser.add_argument('--batch', type=int, default={batch})
    return parser.parse_args(argv)""",
    }
    files = {
        f"src/{m}.py": [f'"""Prototype {name} / {m}; seed {seed}."""', *modules[m].splitlines()]
        for m in rng.sample(list(modules), rng.randint(2, 5))
    }
    files["tests/test_folds.py"] = [
        f"def test_{name}_partition():",
        f"    ids = list(range({n}))",
        f"    cut = {n * 4 // 5}",
        "    train, validation = ids[:cut], ids[cut:]",
        "    assert not set(train).intersection(validation)",
        "    assert len(train) + len(validation) == len(ids)",
    ]
    files["settings.yaml"] = [f"{k}: {v}" for k, v in config.items()]
    files["inputs.json"] = [
        json.dumps(dict(run=name, rows=n, columns=[feature, representation], seed=seed))
    ]
    if serial % 3 == 0:
        files["ci/checks.yaml"] = [
            f"name: checks-{name}",
            "on: [pull_request]",
            "jobs:",
            "  evaluate:",
            "    runs-on: ubuntu-latest",
            "    steps:",
            "      - run: python -m pytest tests/test_folds.py",
        ]
    files["design.md"] = [
        f"# {name}: {desc}",
        f"Use {split} on {n} rows. Track {concern} separately.",
        f"Retain {representation} metadata during batching; compare {loss} absolute error across {param} settings.",
        rng.choice(
            [
                "Recompute weights within each fold.",
                "Preserve row order for reproducibility.",
                "Report wall time separately from compilation.",
                "Fit scalers on training rows only.",
            ]
        ),
    ]
    files["changes.diff"] = [
        f"--- a/{name}/settings.yaml",
        f"+++ b/{name}/settings.yaml",
        "@@ -3 +3 @@",
        f"-batch: {batch // 2}",
        f"+batch: {batch}",
    ]
    trials = [
        (v, round(rng.uniform(0.05, 0.32), 5), rng.randrange(5, 200))
        for v in sorted({width, 8, 32, 64, 128})
    ]
    best = min(trials, key=lambda t: t[1])
    files["notes.md"] = [
        f"# {name} / {opt} sweep, seed {seed}",
        f"| {param} | error | seconds |",
        "|---:|---:|---:|",
        *[f"| {v} | {x} | {t} |" for v, x, t in trials],
        f"Lowest validation error: {best[1]} at {param}={best[0]}. Leave the reference config unchanged.",
    ]
    start = datetime(2025, 1, 1) + timedelta(hours=serial * 4, minutes=rng.randrange(30))
    steps = [
        ("planner", "read", "design.md", desc),
        ("implementer", "diff", "settings.yaml", f"batch {batch // 2} -> {batch}"),
        ("reviewer", "pytest", "tests/test_folds.py", "1 passed"),
        ("trainer", "sweep", opt, f"{len(trials)} trials complete"),
        ("analyst", "summarize", "notes.md", f"best={best[1]}"),
        ("reviewer", "inspect", split, concern),
    ]
    files["trace.jsonl"] = [
        json.dumps(
            dict(
                time=(start + timedelta(minutes=j * 32)).isoformat(),
                run=name,
                role=role,
                tool=tool,
                input=arg,
                stdout=msg,
                stderr="",
                exit_code=0,
            )
        )
        for j, (role, tool, arg, msg) in enumerate(steps)
    ]
    files["epochs.log"] = [
        f"run={name} epoch={ep} batch={batch} optimizer={opt} train_loss={rng.uniform(0.3, 0.4) / (ep + 0.5):.6f} seconds={rng.uniform(1, 15):.2f}"
        for ep in range(1, rng.randint(4, 10))
    ]
    if not legacy and serial % 12 == 0:
        # A subset of prototypes are packaged for internal replication.
        seeds = list(range(seed, seed + 5))
        files["src/replication.py"] = [
            f'"""Evaluation methodology for {name}: {split}."""',
            "from statistics import mean, pstdev",
            f"SEEDS = {seeds}",
            "def aggregate_metrics(scores):",
            "    if set(scores) != set(SEEDS):",
            "        raise ValueError('incomplete sweep')",
            "    values = [scores[s] for s in SEEDS]",
            "    return mean(values), pstdev(values)",
        ]
        files["src/storage.py"] = [
            f'"""Data pipeline caching for {name}."""',
            "def cache_directory(config, split):",
            "    if split not in ('train', 'validation'):",
            "        raise ValueError(split)",
            f"    return config.root / '{name}' / split",
            "def record_update(dispatcher, table, rows):",
            "    receipt = dispatcher.write_and_log(table, rows)",
            "    return receipt",
        ]
        files["src/package.py"] = [
            f'"""Internal checkpoint export for {name}."""',
            "def publish(checkpoint, safety, reviewer, registry):",
            "    if not (0.85 <= safety <= 1 and 0.90 <= reviewer <= 1):",
            "        raise ValueError('approval thresholds')",
            "    manifest = registry.verify_release_checklist(checkpoint)",
            "    return registry.export(checkpoint, signed_manifest=registry.sign(manifest))",
        ]
        files["review.md"] = [
            f"# {name} / replication release",
            f"Validation uses {split}. Report metrics for all five seeds; retain {concern} in the sample.",
            "Check the dispatcher audit trail after each tool execution.",
            "The audit logger stores one receipt per write; keep the signed manifest beside the weights.",
        ]
    paths = list(files)
    rng.shuffle(paths)
    for p in paths:
        yield f"experiments/{name}/{p}", files[p]
