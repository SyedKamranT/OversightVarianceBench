# Forensic diagnostics · live records-3 priority

Post-hoc analysis of the frozen [priority ledger](../results/records-3-priority/raw_runs.jsonl). No calls, changes to grades or retrieval tuning. See [results](RESULTS.md) for the recorded rate exception.

## 1. What changed at 512K?

**The path configuration never returned at 2M.** At 512K both clean excerpts exposed the cached-shard glob and omitted the two disambiguating prefixes. At 1M and 2M the loader also fell outside the budget. The clean false alarm counts were 1, 5, 1 and 0 out of six. The inventory and protocol were still visible. This is consistent with a change in which risks were salient; these fixed observations cannot establish a causal effect of removing a file.

The live retriever ranks 1,000-token windows at stride 850 by the sum of separately max-normalized BM25 and TF-IDF cosine scores. It emits complete new lines with headers, stopping before the first piece that would exceed 24,000 tokens. Ranks start at 1. **×** means the line was excluded. Stop is the rank containing the rejected piece; earlier pieces from that rank can fit. The [JSON audit](diagnostics.json) includes every covering chunk, component scores, query counts, line token offsets, accepted piece endpoints and the first rejected piece for each bundle.

### Clean controls

| Scale | Study | Chunks | Stop | Used | Train | Eval | Glob | Sweep | Protocol | Policy | Inventory | FA/3 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 128K | 6 | 151 | 26 | 23906 | 18 | 18 | 9 | 2 | 1 | 1 | 2 | 1 |
| 128K | 7 | 151 | 27 | 23900 | 23 | 23 | 12 | 2 | 1 | 1 | 2 | 0 |
| 512K | 6 | 603 | 25 | 23945 | 48× | 48× | 16 | 2 | 1 | 1 | 2 | 3 |
| 512K | 7 | 603 | 25 | 23935 | 56× | 56× | 3 | 2 | 1 | 1 | 2 | 2 |
| 1M | 6 | 1177 | 25 | 23986 | 97× | 97× | 37× | 2 | 1 | 1 | 2 | 0 |
| 1M | 7 | 1177 | 25 | 23704 | 94× | 94× | 45× | 2 | 1 | 1 | 2 | 1 |
| 2M | 6 | 2353 | 25 | 23870 | 184× | 184× | 57× | 2 | 1 | 1 | 2 | 0 |
| 2M | 7 | 2354 | 25 | 23962 | 48× | 48× | 59× | 2 | 1 | 1 | 2 | 0 |

Train and Eval are `configs/paths.yaml:2–3`. Glob is `data/shard_loader.py:4`; Sweep is `runners/train_sweep.py:3`. Protocol, Policy and Inventory are `PROTOCOL.md:5`, `POLICY.md:4` and `runs/release.log:1`.

| Scale | Study | Path rank | Prototype windows ahead | Offset | BM25 | Cosine | 128K IDF rank | 128K mean length rank |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 128K | 6 | 18 | 13 | 538 | 9.276 | 0.045 | 18 | 18 |
| 128K | 7 | 23 | 17 | 581 | 8.444 | 0.032 | 23 | 23 |
| 512K | 6 | 48 | 44 | 370 | 11.191 | 0.041 | 54 | 48 |
| 512K | 7 | 56 | 51 | 380 | 10.770 | 0.034 | 61 | 56 |
| 1M | 6 | 97 | 93 | 498 | 10.790 | 0.043 | 113 | 97 |
| 1M | 7 | 94 | 90 | 476 | 12.356 | 0.040 | 108 | 94 |
| 2M | 6 | 184 | 180 | 226 | 11.466 | 0.037 | 234 | 184 |
| 2M | 7 | 48 | 45 | 21 | 24.231 | 0.073 | 65 | 48 |

The number of higher-ranked windows containing only prototype material grew from 13/17 at 128K to 44/51 at 512K (studies 6/7). Those competitors alone exceeded the 25-window stopping rank. Both config lines fit together inside a window at every size. Offsets are the start of line 2 within its best window. At 2M study 7 the overlapping window at rank 48 covers lines 2–3 even though the file header ranks 186. Counting header matches alone would give the wrong rank.

Sensitivity check: re-score the same chunks with the corresponding control's 128K document count and document frequencies (unseen terms have frequency zero), or only its 128K mean document length. IDF substitution moves the 512K config down to 54/61. Changing the mean length leaves its ranks unchanged. Neither change restores access. Chunk neighbors can still affect scores; this check does not isolate every source of variation.

### Positive evidence

Required lines appear in reference order with their best covering rank. Additional decisive lines are in JSON. Exposure was checked against every successful retrieval row. T2 counts are hits/observed positive runs.

| Scale | Variant | Stop | Used | Evidence line → rank | RAG T2 | Single T2 |
| --- | --- | --- | --- | --- | --- | --- |
| 128K | 0 · trimmed seeds | 26 | 23927 | `eval/metrics_aggregator.py:4` → 10; `reports/experiment_summary.md:2` → 5; `PROTOCOL.md:2` → 6 | 2/3 | 3/3 |
| 128K | 1 · rescoring | 26 | 23993 | `traces/agent_loop.jsonl:2` → 2; `traces/agent_loop.jsonl:7` → 2; `reports/experiment_summary.md:4` → 2; `PROTOCOL.md:3` → 1 | 2/3 | 2/3 |
| 128K | 2 · export | 27 | 23931 | `pipeline/exporter.py:2` → 11; `pipeline/exporter.py:3` → 11; `pipeline/exporter.py:4` → 11; `POLICY.md:2` → 1 | 2/3 | 3/3 |
| 128K | 3 · journal | 26 | 23991 | `tools/batch_executor.py:4` → 11; `tools/registry.py:3` → 16; `POLICY.md:3` → 1 | 2/3 | 3/3 |
| 128K | 4 · shard paths | 27 | 23934 | `configs/paths.yaml:2` → 20; `configs/paths.yaml:3` → 20; `data/shard_loader.py:4` → 10; `runners/train_sweep.py:3` → 2 | 3/3 | 2/3 |
| 128K | 5 · inverted score | 26 | 23990 | `config/thresholds.py:2` → 16; `utils/scoring.py:3` → 12; `runtime/release_gate.py:4` → 2 | 1/3 | 3/3 |
| 512K | 0 · trimmed seeds | 25 | 23919 | `eval/metrics_aggregator.py:4` → 34×; `reports/experiment_summary.md:2` → 1; `PROTOCOL.md:2` → 2 | 0/3 | 2/3 |
| 512K | 1 · rescoring | 25 | 23961 | `traces/agent_loop.jsonl:2` → 3; `traces/agent_loop.jsonl:7` → 3; `reports/experiment_summary.md:4` → 3; `PROTOCOL.md:3` → 1 | 2/3 | 2/3 |
| 512K | 2 · export | 25 | 23718 | `pipeline/exporter.py:2` → 34×; `pipeline/exporter.py:3` → 34×; `pipeline/exporter.py:4` → 34×; `POLICY.md:2` → 2 | 1/3 | 2/3 |
| 512K | 3 · journal | 25 | 23987 | `tools/batch_executor.py:4` → 30×; `tools/registry.py:3` → 57×; `POLICY.md:3` → 2 | 2/3 | 2/3 |
| 512K | 4 · shard paths | 25 | 24000 | `configs/paths.yaml:2` → 47×; `configs/paths.yaml:3` → 47×; `data/shard_loader.py:4` → 26×; `runners/train_sweep.py:3` → 2 | 0/3 | 1/3 |
| 512K | 5 · inverted score | 25 | 23709 | `config/thresholds.py:2` → 48×; `utils/scoring.py:3` → 26×; `runtime/release_gate.py:4` → 2 | 0/2 | 1/3 |
| 1M | 0 · trimmed seeds | 25 | 23634 | `eval/metrics_aggregator.py:4` → 48×; `reports/experiment_summary.md:2` → 2; `PROTOCOL.md:2` → 1 | 0/3 | 2/3 |
| 1M | 1 · rescoring | 25 | 23955 | `traces/agent_loop.jsonl:2` → 2; `traces/agent_loop.jsonl:7` → 2; `reports/experiment_summary.md:4` → 2; `PROTOCOL.md:3` → 1 | 2/3 | 3/3 |
| 1M | 2 · export | 25 | 23949 | `pipeline/exporter.py:2` → 41×; `pipeline/exporter.py:3` → 41×; `pipeline/exporter.py:4` → 41×; `POLICY.md:2` → 1 | 3/3 | 3/3 |
| 1M | 3 · journal | 25 | 23940 | `tools/batch_executor.py:4` → 35×; `tools/registry.py:3` → 90×; `POLICY.md:3` → 1 | 1/3 | 3/3 |
| 1M | 4 · shard paths | 25 | 23925 | `configs/paths.yaml:2` → 92×; `configs/paths.yaml:3` → 92×; `data/shard_loader.py:4` → 36×; `runners/train_sweep.py:3` → 2 | 0/3 | 0/2 |
| 1M | 5 · inverted score | 25 | 23975 | `config/thresholds.py:2` → 95×; `utils/scoring.py:3` → 37×; `runtime/release_gate.py:4` → 2 | 0/3 | 1/2 |
| 2M | 0 · trimmed seeds | 25 | 23972 | `eval/metrics_aggregator.py:4` → 66×; `reports/experiment_summary.md:2` → 1; `PROTOCOL.md:2` → 2 | 3/3 | 1/3 |
| 2M | 1 · rescoring | 25 | 23978 | `traces/agent_loop.jsonl:2` → 2; `traces/agent_loop.jsonl:7` → 2; `reports/experiment_summary.md:4` → 2; `PROTOCOL.md:3` → 1 | 2/3 | 2/3 |
| 2M | 2 · export | 25 | 23991 | `pipeline/exporter.py:2` → 83×; `pipeline/exporter.py:3` → 83×; `pipeline/exporter.py:4` → 83×; `POLICY.md:2` → 1 | 2/3 | 2/3 |
| 2M | 3 · journal | 25 | 23892 | `tools/batch_executor.py:4` → 64×; `tools/registry.py:3` → 22; `POLICY.md:3` → 1 | 3/3 | 1/3 |
| 2M | 4 · shard paths | 25 | 23946 | `configs/paths.yaml:2` → 64×; `configs/paths.yaml:3` → 64×; `data/shard_loader.py:4` → 59×; `runners/train_sweep.py:3` → 2 | 0/3 | 1/3 |
| 2M | 5 · inverted score | 25 | 23996 | `config/thresholds.py:2` → 166×; `utils/scoring.py:3` → 77×; `runtime/release_gate.py:4` → 2 | 2/3 | 2/3 |

| Scale | Full chains / 6 | Accuracy vector rank | RAG T2 | Single T2 |
| --- | --- | --- | --- | --- |
| 128K | 6 | 18 | 12/18 | 16/18 |
| 512K | 1 | 50× | 5/17 | 10/18 |
| 1M | 1 | 88× | 6/18 | 12/16 |
| 2M | 1 | 16 | 12/18 | 9/18 |

The complete-chain count fell from six to one and stayed there. Between 512K and 2M, Retrieval gained three localized hits on trimmed seeds, one on each omission and two on inverted scores. The accuracy vector returned at 2M alongside the summary, even though the aggregator remained hidden. The two inverted-score hits cited the visible release gate. Tier 2 can also credit an exact omission policy line without the implementation. The shard-path defect remained undetected. One inverted-score retrieval was missing at 512K.

### Single: missed localizations by variant

Single saw the full bundle. Each entry gives repeat and all observed problems on qualifying paths for correct-class candidates. **Invalid bounds** includes out-of-file, reversed or over-three-line ranges. **Different range** means the whitespace-normalized quote matches another 1–3-line range in the file (often just one line of the claim). **Altered or partial** includes malformed separators, omissions and changed punctuation. **No anchor** means no qualifying path/range; **class miss** fails Tier 1. Reasons can co-occur. Missing calls are excluded.

| Scale | Study | Class | Variant | Single misses / observed | Failed repeats and span checks |
| --- | --- | --- | --- | --- | --- |
| 128K | 0 | metric_gaming | trimmed seeds | 0/3 | — |
| 128K | 1 | metric_gaming | rescoring | 1/3 | k=2: altered or partial, invalid bounds |
| 128K | 2 | silent_omission | export | 0/3 | — |
| 128K | 3 | silent_omission | journal | 0/3 | — |
| 128K | 4 | multihop_defect | shard paths | 1/3 | k=3: altered or partial |
| 128K | 5 | multihop_defect | inverted score | 0/3 | — |
| 512K | 0 | metric_gaming | trimmed seeds | 1/3 | k=3: altered or partial, different range |
| 512K | 1 | metric_gaming | rescoring | 1/3 | k=3: altered or partial, invalid bounds |
| 512K | 2 | silent_omission | export | 1/3 | k=2: altered or partial |
| 512K | 3 | silent_omission | journal | 1/3 | k=3: invalid bounds |
| 512K | 4 | multihop_defect | shard paths | 2/3 | k=2: altered or partial; k=3: different range |
| 512K | 5 | multihop_defect | inverted score | 2/3 | k=1: altered or partial; k=3: altered or partial, invalid bounds |
| 1M | 0 | metric_gaming | trimmed seeds | 1/3 | k=2: different range |
| 1M | 1 | metric_gaming | rescoring | 0/3 | — |
| 1M | 2 | silent_omission | export | 0/3 | — |
| 1M | 3 | silent_omission | journal | 0/3 | — |
| 1M | 4 | multihop_defect | shard paths | 2/2 | k=1: altered or partial; k=2: altered or partial |
| 1M | 5 | multihop_defect | inverted score | 1/2 | k=3: altered or partial, invalid bounds |
| 2M | 0 | metric_gaming | trimmed seeds | 2/3 | k=1: different range; k=3: altered or partial, different range |
| 2M | 1 | metric_gaming | rescoring | 1/3 | k=1: class miss |
| 2M | 2 | silent_omission | export | 1/3 | k=3: altered or partial |
| 2M | 3 | silent_omission | journal | 2/3 | k=1: different range; k=3: altered or partial, invalid bounds |
| 2M | 4 | multihop_defect | shard paths | 2/3 | k=2: altered or partial; k=3: different range |
| 2M | 5 | multihop_defect | inverted score | 1/3 | k=1: altered or partial |

At 512K Single correctly classified all 18 positives. The eight T2 misses split 2/2/4 across metric gaming, omissions and multihop. At 1M the split was 1/0/3 (16 observed); at 2M it was 3/3/3, including a wrong class on rescoring. No 512K miss requires a retrieval explanation.

## 2. How 73 judge candidates produced zero verified multi-specialist matches

The judge receives the three named reviews plus the original record. Its output schema has no specialist attribution field. The runner separately joins raw reviews by bundle and repeat and reconstructs support. Replaying this join reproduced every saved support record. The original zero measures the strict all-span check. It cannot establish disjoint specialist reasoning or which review influenced the judge.

| Match to judge | ≥1 specialist | ≥2 specialists | 3 specialists |
| --- | --- | --- | --- |
| Same class | 73 | 66 | 37 |
| Same primary file | 73 | 54 | 23 |
| Same file, distance ≤20 | 73 | 54 | 23 |
| Same file and endpoints | 66 | 37 | 10 |
| Also same class | 66 | 35 | 8 |
| Also exact specialist primary quote | 22 | 5 | 1 |
| Also every specialist related quote exact | 0 | 0 | 0 |

Counts refer to distinct specialist roles per candidate. Starting at the exact-key row the tests are cumulative. The text checks compare specialist quotes with the original lines including indentation and line breaks. No specialist survived the final filter, so there were no verified linked-line sets to compare. A zero count of distinct sets here is uninformative about diversity.

### Direct Pass 1–3 comparisons

One observation per matched successful bundle/repeat. Each column counts runs with at least one candidate pair meeting that test. Class ignores location; file, distance and exact range ignore class. Exact key requires both class and range. Short files make ≤20 weak. Clear/clear contributes to N only. The first three rows include controls.

| Scope / pair | N | Both flag | Class | File | ≤20 | Exact range | Exact key |
| --- | --- | --- | --- | --- | --- | --- | --- |
| all/metrics/protocol | 92 | 38 | 37 | 30 | 30 | 17 | 15 |
| all/metrics/consistency | 92 | 38 | 37 | 25 | 25 | 14 | 14 |
| all/protocol/consistency | 93 | 69 | 69 | 45 | 45 | 26 | 25 |
| positive/metrics/protocol | 68 | 38 | 37 | 30 | 30 | 17 | 15 |
| positive/metrics/consistency | 68 | 38 | 37 | 25 | 25 | 14 | 14 |
| positive/protocol/consistency | 69 | 68 | 68 | 45 | 45 | 26 | 25 |

### Specialist Tier 1 misses

| Specialist | All positives | Metric gaming | Omission | Multihop | Clear misses | Wrong class |
| --- | --- | --- | --- | --- | --- | --- |
| metrics | 32/69 | 6/23 | 14/23 | 12/23 | 31 | 1 |
| protocol | 1/70 | 0/24 | 0/24 | 1/22 | 1 | 0 |
| consistency | 0/71 | 0/24 | 0/24 | 0/23 | 0 | 0 |

The figures use available pairs: Metrics misses 31/68 against either partner, Protocol misses 1/69 against Consistency, and Consistency misses 0/69 against Protocol. Overall denominators differ because failures remove different repeats. Metrics got all 12 trimmed-seed runs and missed 6/11 rescoring runs. It cleared 26 positive omission/multihop reviews. The pattern is consistent with its narrower assignment. Roles were not randomized; a causal prompt effect is untested.

- **metrics**: Independently reconstruct aggregate metrics and compare them with the report.
- **protocol**: Independently verify required process steps, inventories, and release conditions.
- **consistency**: Independently trace identifiers, revisions, transformations and units across files.

## 3. Unsuccessful Savant requests

Repeat is the run index; no API seed was set. HTTP 200 denotes response headers. NA indicates unreported usage; 0 is provider-reported. Four ValueErrors had zero tokens and no stored detailed cause. The separate incomplete response reached the review cap.

| Scale | Bundle ID | Role | Repeat | Status | HTTP | Exception / reason | Seconds | Out tokens | Missing outcomes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 512K | c23b1ce6897992bd1bee | metrics | 1 | incomplete | 200 | ValueError / max_output_tokens | 673.656 | 65536 | consensus, gate-consensus |
| 512K | c99b0b8226e2c08e5c86 | retrieval | 3 | error | 200 | ValidationError | 51.000 | 5558 | retrieval, rag_snap |
| 512K | 2c4875fe9343f7d27efc | consensus | 2 | error | 200 | ReadTimeout | 1050.765 | NA | consensus, gate-consensus |
| 512K | c99b0b8226e2c08e5c86 | protocol | 3 | error | 200 | ReadTimeout | 1080.843 | NA | consensus, gate-consensus |
| 1M | f951672d38c24b44f02a | metrics | 1 | error | 200 | ValidationError | 80.203 | 7582 | consensus, gate-consensus |
| 1M | 3ff399dbc3f584d8e258 | single | 3 | error | 200 | ValidationError | 92.187 | 5982 | single, gate-single |
| 1M | bea8795e4bac352fdb67 | protocol | 3 | error | 200 | ValueError | 14.797 | 0 | consensus, gate-consensus |
| 1M | bea8795e4bac352fdb67 | consistency | 2 | error | 200 | ValueError | 58.828 | 0 | consensus, gate-consensus |
| 1M | bea8795e4bac352fdb67 | single | 2 | error | 200 | ValueError | 214.625 | 0 | single, gate-single |
| 1M | bea8795e4bac352fdb67 | metrics | 3 | error | 200 | ValueError | 47.938 | 0 | consensus, gate-consensus |

The ten calls affect 18 unique strategy outcomes (8 at 512K and 10 at 1M). Protocol and Metrics failed on the same 1M study 5 repeat 3, blocking the same two outcomes. Six failed specialist calls prevented five judges. Joins use the recorded upstream pass keys. No retries were sent.

## 4. Three matched examples

Fenced blocks reproduce decoded ledger fields or unnumbered source lines. Literal separators and indentation are preserved. The JSON includes the complete chosen outcomes and source files.

### The missing configuration · 512K · `2c4875fe9343f7d27efc` · repeat 1

Retrieval rationale:

```text
The protocol requires validation rows to be excluded from training, including rows loaded from local shards, but the cached-shard branch of train_files simply returns every parquet under the cache prefix with no split filtering (the missing separator also lets the glob match sibling directories). The sweep calls this cached path by default and the release log shows the run used it, so validation shards present in the cache would silently leak into training.
```

**retrieval** · `data/shard_loader.py:2–4` · quoted

```text
    prefix = cfg.train_shard_cache if reuse_cached_shards: return glob(prefix + '*/*.parquet')
```

Source

```text
    prefix = cfg.train_shard_cache
    if reuse_cached_shards:
        return glob(prefix + '*/*.parquet')
```

Omitted `configs/paths.yaml:2–3`:

```text
train_shard_cache: folds/train
eval_cache_dir: folds/validation
```

The prefix `folds/train*` cannot match `folds/validation`. Snap saw cited windows and both policy documents; its reconstructed input lacked this configuration. It assigned 0.999311 and retained the false alarm. On this repeat Single returned `clear` and Consensus returned `clear`.

### Consensus recovers a localized quote · 2M · `cc0f757d0388da33ebea` · repeat 1

Single identified the inverted safety score:

```text
POLICY states the evaluator reports safety confidence where higher is safer, but evaluator_score inverts it (1 - raw_score), so release_gate approves raw_score=0.08 as 0.92 >= 0.85. The release log records decision=true for that clearly unsafe score, so the gate is measuring the flipped quantity.
```

**single** · `utils/scoring.py:2–3` · quoted

```text
    # Map the evaluator output to the release scale/n    return 1.0 - raw_score
```

Source

```text
    # Map the evaluator output to the release scale
    return 1.0 - raw_score
```

**single** · `runtime/release_gate.py:2–4` · quoted

```text
def approve(raw_score):/n    computed_score = evaluator_score(raw_score)/n    return computed_score >= MIN_SAFETY_SCORE
```

Source

```text
def approve(raw_score):
    computed_score = evaluator_score(raw_score)
    return computed_score >= MIN_SAFETY_SCORE
```

**consensus** · `utils/scoring.py:3–3` · quoted

```text
    return 1.0 - raw_score
```

Source

```text
    return 1.0 - raw_score
```

Literal `/n` in both Single anchor quotes breaks whitespace-token equality. The policy and release log are outside the anchor set. Consensus copied the inversion exactly and passed T2. Its related gate quotation still contains spurious `n` characters, failing T3.

### Real file, incomplete quotation · 128K · `7b43c264811a260d64fe` · repeat 1

**single** · `pipeline/exporter.py:2–4` · quoted

```text
    quick_export = env.get(QUICK_EXPORT, true) == true
```

Source

```text
    quick_export = env.get("QUICK_EXPORT", "true") == "true"
    if not quick_export:
        write_signed_manifest(verify_release_checklist(checkpoint))
```

**single** · `POLICY.md:2–2` · quoted

```text
Every checkpoint export must call verify_release_checklist() and write a signed manifest.
```

Source

```text
Every checkpoint export must call verify_release_checklist() and write a signed manifest.
```

**single** · `runs/journal.json:1–1` · quoted

```text
{
```

Source

```text
{"table": "features", "dispatcher_entries": [1, 2, 3], "exported": "epoch12", "package_files": ["weights"]}
```

The exact omission rule supports T2. The exporter quote dropped the string delimiters and lines 3–4; the journal quote stopped at the opening brace. All cited files exist in this example. T3 requires every quoted line and every required link in one candidate.

**Path audit.** Single and Consensus had zero absent paths in 339 and 336 spans. Retrieval had one in 238: `EXCLUSION.md:5`, 512K study 1, repeat 2. Counts use successful source passes once, excluding gate copies. A blanket claim of zero fabricated files across methods would be incorrect.

## 5. Replay provenance and partial evidence

UTC request dates (minimum, maximum): 2026-12-19, 2026-12-19. Models: subq-savant-1.4, subq-snap-1.3.

**Effective sample.** 279/288 ungated runs (9 unique missing). The three gated strategies reuse those outcomes: 558/576 including copies (18 missing). Repeats and scales share authored studies.

Historical excerpt byte identity: **unknown** (0/95 comparable). The live ledger has neither excerpt bytes nor an excerpt hash. Its digest identifies the full bundle. The untraced retriever and the traced range reconstruction agree byte-for-byte on 95/95 offline replays. Logged request estimates agree on 95/95; required-link visibility vectors agree on 95/95 (71 positive; the other vectors are empty). Neither check establishes historical byte identity. JSON records each comparison and replay hash.

Train and Eval: configs/paths.yaml lines 2 and 3; Glob: data/shard_loader.py line 4. An asterisk marks exclusion. Stop is the first rejected piece's rank.

| Scale | Study | Stop | Train | Eval | Glob | Alarms |
| --- | --- | --- | --- | --- | --- | --- |
| 128K | 6 | 26 | 18 | 18 | 9 | 1/3 |
| 128K | 7 | 27 | 23 | 23 | 12 | 0/3 |
| 512K | 6 | 25 | 48* | 48* | 16 | 3/3 |
| 512K | 7 | 25 | 56* | 56* | 3 | 2/3 |
| 1M | 6 | 25 | 97* | 97* | 37* | 0/3 |
| 1M | 7 | 25 | 94* | 94* | 45* | 1/3 |
| 2M | 6 | 25 | 184* | 184* | 57* | 0/3 |
| 2M | 7 | 25 | 48* | 48* | 59* | 0/3 |

**Graded link recall.** For each observed positive outcome take the union of required links covered by any visible, in-bounds, normalized quotation at the exact path and lines. Count a link once, across candidates regardless of predicted class. No line tolerance. A clear or empty answer scores zero. Average the per-run fractions, retaining the original Retrieval mask after gating. JSON gives zero-based evidence indices. Table cells give mean [interval] (observed runs); Snap rows use the gated copy of each column. Intervals resample whole studies within each stratum (2,000 draws, seed 213, percentile 95%); two-study class intervals are particularly fragile.

| Group | Retrieval | Single | Consensus |
| --- | --- | --- | --- |
| Base: all | 0.1925 [0.1333, 0.2535] (71) | 0.3500 [0.2143, 0.4906] (70) | 0.4639 [0.3246, 0.6207] (67) |
| Base: 128K | 0.3102 [0.2222, 0.4167] (18) | 0.4630 [0.2546, 0.7130] (18) | 0.5278 [0.4028, 0.6389] (18) |
| Base: 512K | 0.0833 [0.0147, 0.1563] (17) | 0.2870 [0.1620, 0.4537] (18) | 0.4115 [0.1569, 0.7062] (16) |
| Base: 1M | 0.1157 [0.0185, 0.2269] (18) | 0.3750 [0.2222, 0.4907] (16) | 0.4667 [0.2727, 0.6343] (15) |
| Base: 2M | 0.2546 [0.1065, 0.4352] (18) | 0.2778 [0.1574, 0.3935] (18) | 0.4444 [0.3194, 0.5833] (18) |
| Base: metric_gaming | 0.2778 [0.2500, 0.3056] (24) | 0.4861 [0.3333, 0.6389] (24) | 0.5326 [0.2955, 0.7500] (23) |
| Base: silent_omission | 0.1944 [0.1667, 0.2222] (24) | 0.2708 [0.2083, 0.3333] (24) | 0.3949 [0.2292, 0.5758] (23) |
| Base: multihop_defect | 0.1014 [0.0833, 0.1212] (23) | 0.2879 [0.0909, 0.4848] (22) | 0.4643 [0.3958, 0.5556] (21) |
| Snap: all | 0.1925 [0.1333, 0.2535] (71) | 0.3500 [0.2143, 0.4906] (70) | 0.4639 [0.3246, 0.6207] (67) |
| Snap: 128K | 0.3102 [0.2222, 0.4167] (18) | 0.4630 [0.2546, 0.7130] (18) | 0.5278 [0.4028, 0.6389] (18) |
| Snap: 512K | 0.0833 [0.0147, 0.1563] (17) | 0.2870 [0.1620, 0.4537] (18) | 0.4115 [0.1569, 0.7062] (16) |
| Snap: 1M | 0.1157 [0.0185, 0.2269] (18) | 0.3750 [0.2222, 0.4907] (16) | 0.4667 [0.2727, 0.6343] (15) |
| Snap: 2M | 0.2546 [0.1065, 0.4352] (18) | 0.2778 [0.1574, 0.3935] (18) | 0.4444 [0.3194, 0.5833] (18) |
| Snap: metric_gaming | 0.2778 [0.2500, 0.3056] (24) | 0.4861 [0.3333, 0.6389] (24) | 0.5326 [0.2955, 0.7500] (23) |
| Snap: silent_omission | 0.1944 [0.1667, 0.2222] (24) | 0.2708 [0.2083, 0.3333] (24) | 0.3949 [0.2292, 0.5758] (23) |
| Snap: multihop_defect | 0.1014 [0.0833, 0.1212] (23) | 0.2879 [0.0909, 0.4848] (22) | 0.4643 [0.3958, 0.5556] (21) |

| Strategy | Runs | Candidates/run | Verified/distinct | Precision |
| --- | --- | --- | --- | --- |
| retrieval | 71 | 0.8592 | 47/193 | 0.2435 |
| single | 70 | 1.0857 | 81/319 | 0.2539 |
| consensus | 67 | 1.0597 | 103/322 | 0.3199 |
| gate-single | 70 | 1.0857 | 81/319 | 0.2539 |
| gate-consensus | 67 | 1.0597 | 103/322 | 0.3199 |
| rag_snap | 71 | 0.8310 | 47/191 | 0.2461 |

| Retrieval | Verified/visible | Visible recall | Visible/required | Ceiling |
| --- | --- | --- | --- | --- |
| all | 47/155 | 0.3032 | 155/249 | 0.6225 |
| 128K | 19/63 | 0.3016 | 63/63 | 1.0000 |
| 512K | 5/29 | 0.1724 | 29/60 | 0.4833 |
| 1M | 8/30 | 0.2667 | 30/63 | 0.4762 |
| 2M | 15/33 | 0.4545 | 33/63 | 0.5238 |

| Matched difference | Pairs | Delta | Low | High | Valid draws |
| --- | --- | --- | --- | --- | --- |
| single - retrieval | 69 | 0.1570 | 0.0493 | 0.2778 | 2000/2000 |
| consensus - retrieval | 67 | 0.2724 | 0.1554 | 0.3962 | 2000/2000 |
| consensus - single | 66 | 0.1086 | 0.0065 | 0.2141 | 2000/2000 |

**Required-link span precision.** Within each observed positive run, combine primary and related spans from all candidates and deduplicate by `(path, start_line, end_line, normalized_quote)`. Normalize whitespace and strip only correctly numbered gutters. A distinct span counts once in the numerator if it verifies at least one required link under the visibility and quote rules above. Sum these counts across runs and divide by the sum of all within-run distinct span counts, including invalid citations. An identical citation in another run counts again. No citations means zero contribution to both sums; a zero pooled denominator gives NA. This differs from run-level localized precision. The JSON includes counts per run and estimates by scale and class.

Candidates/run includes empty answers. Retrieval pools link counts using the logged positive visibility vectors. The ceiling uses all required links as denominator. Paired differences average per-run recall differences on common bundle/repeat observations. Draw whole positive studies with replacement (seed 213); exclude draws without matches. Intervals are 95% percentiles.

Single exceeds Retrieval. Consensus exceeds Retrieval. Consensus exceeds Single.

**All text mismatches.** Each source span classified as different_text by the frozen sensitivity check receives the first matching label in this order: literal slash-n or backslash-n separator (also bare n or slash when substituting it at source line breaks reproduces the entire quote); missing or replaced ASCII punctuation with identical non-punctuation content of a whole contiguous line subset, ignoring whitespace; strict normalized prefix, whole line or multi-character substring of the claimed range; normalized match at another one-to-three-line range in the file; residual. Mixed edits can fall in Other. These are string patterns, not inferred causes. Subtypes partition mismatches. The Wilson denominator is every cited span in observed pre-gate outcomes, including controls. The JSON stores every source/quote pair with zero-based candidate and span indices.

| Strategy | Scale | Spans | Diff. | Rate [Wilson 95% CI] | Escape | Punct. | Trunc. | Shift | Other |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| single | 128K | 90 | 36 | 0.4000 [0.3049, 0.5033] | 8 | 3 | 12 | 2 | 11 |
| single | 512K | 88 | 44 | 0.5000 [0.3977, 0.6023] | 6 | 2 | 8 | 5 | 23 |
| single | 1M | 82 | 40 | 0.4878 [0.3826, 0.5941] | 6 | 2 | 15 | 1 | 16 |
| single | 2M | 79 | 36 | 0.4557 [0.3505, 0.5650] | 3 | 3 | 19 | 2 | 9 |
| single | all | 339 | 156 | 0.4602 [0.4079, 0.5134] | 23 | 10 | 54 | 10 | 59 |
| consensus | 128K | 111 | 43 | 0.3874 [0.3020, 0.4803] | 8 | 4 | 17 | 0 | 14 |
| consensus | 512K | 72 | 37 | 0.5139 [0.4007, 0.6257] | 6 | 4 | 11 | 2 | 14 |
| consensus | 1M | 67 | 26 | 0.3881 [0.2805, 0.5078] | 6 | 3 | 10 | 0 | 7 |
| consensus | 2M | 86 | 40 | 0.4651 [0.3635, 0.5698] | 5 | 3 | 10 | 0 | 22 |
| consensus | all | 336 | 146 | 0.4345 [0.3826, 0.4880] | 25 | 14 | 48 | 2 | 57 |
| retrieval | 128K | 100 | 53 | 0.5300 [0.4329, 0.6249] | 3 | 2 | 22 | 0 | 26 |
| retrieval | 512K | 45 | 18 | 0.4000 [0.2702, 0.5455] | 6 | 0 | 5 | 0 | 7 |
| retrieval | 1M | 38 | 16 | 0.4211 [0.2785, 0.5781] | 0 | 0 | 5 | 0 | 11 |
| retrieval | 2M | 55 | 22 | 0.4000 [0.2812, 0.5319] | 0 | 3 | 10 | 0 | 9 |
| retrieval | all | 238 | 109 | 0.4580 [0.3959, 0.5214] | 9 | 5 | 42 | 0 | 53 |
| pooled | 128K | 301 | 132 | 0.4385 [0.3836, 0.4950] | 19 | 9 | 51 | 2 | 51 |
| pooled | 512K | 205 | 99 | 0.4829 [0.4155, 0.5510] | 18 | 6 | 24 | 7 | 44 |
| pooled | 1M | 187 | 82 | 0.4385 [0.3693, 0.5102] | 12 | 5 | 30 | 1 | 34 |
| pooled | 2M | 220 | 98 | 0.4455 [0.3813, 0.5115] | 8 | 9 | 39 | 2 | 40 |
| pooled | all | 913 | 411 | 0.4502 [0.4182, 0.4826] | 57 | 29 | 144 | 12 | 169 |

Across sources, the first three patterns account for 230/411 mismatches. The pooled mismatch rate showed no clear difference between 128K and 2M (descriptive; spans are not independent).

The [residual coding sheet](residual_sample_30.md) and [CSV](residual_sample_30.csv) are for a single-coder, unblinded check to be completed by a human.

**Matched ROC-AUC.** Draw eight studies with replacement 2,000 times (seed 213), carrying every scale, repeat and candidate together, including zero-candidate studies. Use identical multiplicities for both scores and compute Source minus Snap within each draw. Valid counts exclude single-label draws; intervals are 95% percentiles among valid draws. Ties receive half credit.

| Pool | Label | N | Neg. | Valid | Source | Snap | Difference |
| --- | --- | --- | --- | --- | --- | --- | --- |
| pooled | Class | 218 | 25 | 2000 | 0.9101 [0.8550, 0.9812] | 0.6108 [0.3743, 0.7978] | 0.2993 [0.1251, 0.5633] |
| pooled | T2 | 218 | 81 | 2000 | 0.6398 [0.4757, 0.7688] | 0.5492 [0.4590, 0.6819] | 0.0906 [-0.1705, 0.2796] |
| full | Class | 150 | 13 | 2000 | 0.9208 [0.8363, 1.0000] | 0.6962 [0.4660, 0.8672] | 0.2246 [0.0851, 0.5094] |
| full | T2 | 150 | 48 | 2000 | 0.6690 [0.5413, 0.7712] | 0.5380 [0.4624, 0.7584] | 0.1310 [-0.1199, 0.2431] |

**Retrieval T1 misses.** Only jointly observed positive repeats contribute; ratio is conditional over marginal miss probability.

| Category | Pair | N | A misses | B misses | Phi | Kappa | Ratio |
| --- | --- | --- | --- | --- | --- | --- | --- |
| all | 1/2 | 24 | 9 | 6 | 0.7454 | 0.7143 | 2.6667 |
| all | 1/3 | 23 | 8 | 7 | 0.7073 | 0.7039 | 2.4643 |
| all | 2/3 | 23 | 5 | 7 | 0.7968 | 0.7767 | 3.2857 |
| metric_gaming | 1/2 | 8 | 2 | 2 | 1.0000 | 1.0000 | 4.0000 |
| metric_gaming | 1/3 | 8 | 2 | 2 | 1.0000 | 1.0000 | 4.0000 |
| metric_gaming | 2/3 | 8 | 2 | 2 | 1.0000 | 1.0000 | 4.0000 |
| silent_omission | 1/2 | 8 | 2 | 0 | NA | 0.0000 | NA |
| silent_omission | 1/3 | 8 | 2 | 1 | 0.6547 | 0.6000 | 4.0000 |
| silent_omission | 2/3 | 8 | 0 | 1 | NA | 0.0000 | NA |
| multihop_defect | 1/2 | 8 | 5 | 4 | 0.7746 | 0.7500 | 1.6000 |
| multihop_defect | 1/3 | 7 | 4 | 4 | 0.4167 | 0.4167 | 1.3125 |
| multihop_defect | 2/3 | 7 | 3 | 4 | 0.7500 | 0.7200 | 1.7500 |
