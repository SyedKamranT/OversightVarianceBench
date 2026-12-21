# OversightVarianceBench

[![CI](https://github.com/SyedKamranT/OversightVarianceBench/actions/workflows/ci.yml/badge.svg)](https://github.com/SyedKamranT/OversightVarianceBench/actions/workflows/ci.yml) · [Paper (PDF)](paper/main.pdf) · [LaTeX source](paper/main.tex) · [Alignment Forum post](paper/alignment_forum_post.md) · [SPAR statement](paper/spar_statement.md)

**Can a long-context reviewer identify a defect and cite the lines that establish it?** We audited eight synthetic research records at four context sizes, with three repeats per record. At 2M tokens, a single full-context review identified the correct defect class in 17 of 18 positive runs but localized a supporting citation in only 9. Three specialist reviews followed by a consensus judge localized 13 of 18. No candidate reproduced the complete evidence chain under the strict rule.

[Results](paper_artifacts/RESULTS.md) · [Forensic diagnostics and examples](paper_artifacts/DIAGNOSTICS.md) · [Figures](paper_artifacts/figures/) · [LaTeX tables](paper_artifacts/tables/) · [Scoring protocol](GRADING.md)

The forum draft targets the planned `submission-2026-12` tag. In the Alignment Forum editor, you can upload the four PNGs from `submission.zip` directly in place of the linked images.

## Findings from the live priority matrix

Tier 2 requires the correct class and at least one localized citation. Entries are hits / observed positive runs. The last column counts false alarms / observed clean runs across all sizes. Failed or unavailable outcomes are excluded.

| Strategy | 128K | 512K | 1M | 2M | Clean false alarms |
|---|---:|---:|---:|---:|---:|
| Retrieval | 12/18 | 5/17 | 6/18 | 12/18 | 7/24 |
| Single | 16/18 | 10/18 | 12/16 | 9/18 | 1/24 |
| Consensus | 16/18 | 12/16 | 13/15 | 13/18 | 2/23 |

![Localized recall and clean false alarms for all six strategies](paper_artifacts/figures/fig1_context_decay.png)

- **Retrieval:** At 512K the 24K excerpt contained the shard loader but omitted the configuration separating training and validation. Retrieval flagged 5/6 controls. At 2M both files were absent and it flagged 0/6. The complete planted chain was visible in only 1/6 positive bundles at each size above 128K.
- **Consensus:** The observed advantage over Single depends on the study. Across 66 matched positive pairs the scenario-weighted Tier 2 difference was +11.1 percentage points (95% scenario bootstrap interval −7.6 to +28.5; exact sign-flip p = 0.375). Two or more specialists matched the judge's class and primary coordinates for 35/73 candidates. Requiring verbatim text in every specialist span reduced this to 0/73.
- **Snap:** At the fixed 0.5 threshold, `subq-snap-1.3` retained 216/218 candidates, including every clean false alarm. The two rejected Retrieval candidates had correct classes and failed localization. The three filtered strategies therefore match the table above on both measures.

## Candidate calibration

Source is `subq-savant-1.4`'s candidate probability. Live requests ran on 2026-12-19 UTC. The [model documentation](https://docs.subq.ai/using-the-api/models/) listed Savant 1.4 as **preview** on 2026-12-21. Both scorers are evaluated on the same pre-filter candidates. The 218-candidate pool includes Retrieval. The full-context subset comprises Single and Consensus only.

| Target | Pool | Source ROC-AUC | Snap ROC-AUC | Source ECE | Snap ECE |
|---|---|---:|---:|---:|---:|
| Correct class on a positive bundle | All 218 | 0.9101 | 0.6108 | 0.0648 | 0.1174 |
| Correct class on a positive bundle | Full 150 | 0.9208 | 0.6962 | 0.0671 | 0.0809 |
| Tier 2 localized citation | All 218 | 0.6398 | 0.5492 | 0.2671 | 0.3452 |
| Tier 2 localized citation | Full 150 | 0.6690 | 0.5380 | 0.2465 | 0.3018 |

![Reliability curves, ten-bin calibration and the descriptive cost frontier](paper_artifacts/figures/fig4_calibration_pareto.png)

## Offline reproduction

Run from the repository root. Use Python 3.12 with the [tested dependencies](requirements-reproduction.txt) installed, for example `python -m pip install --no-index --find-links /path/to/wheels -r requirements-reproduction.txt`. The tokenizer requires a local `cl100k_base` vocabulary. Set `TIKTOKEN_CACHE_DIR` to the directory containing the cached file named `9b5ad71b2ce5302211f9c61530b329a4922fc6a4`, or use tiktoken's existing default cache. The expected file SHA-256 is `223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7`. A missing or invalid cache stops the build before any download.

**One command** (PowerShell, Bash or cmd):

```sh
python -c "import subprocess as s, sys; s.check_call([sys.executable,'-m','pytest','-q']); s.check_call([sys.executable,'scripts/build_paper_artifacts.py'])"
```

For an artifact-only rebuild, run `python scripts/build_paper_artifacts.py`. The script verifies the [live ledger](results/records-3-priority/raw_runs.jsonl) checksum, reads local records if present, and otherwise regenerates them in memory against [32 frozen hashes](src/ovb/records-3.sha256.json). It writes only the publication outputs and [ground truth index](data/ground_truth.json). No provider credential is needed. Tests use local fixtures and simulated transports. The release includes the 2,860,938-byte ledger directly; no separate release download is needed.

| Check | Command |
|---|---|
| Forensic appendix and failure table | `python scripts/run_diagnostics.py` |
| Booktabs fragments, including local compilation | `python scripts/check_tables.py` |
| Table structure only | `python scripts/check_tables.py --static-only` |
| Independent replay, expected exit 1 | `python scripts/verify_ledger.py --ledger results/records-3-priority/raw_runs.jsonl` |

Tables use `booktabs` and `graphicx`. Include a fragment with `\input{paper_artifacts/tables/main_results.tex}` inside a full-width table. The compiler check uses local `pdflatex` or `tectonic --only-cached`. PDF metadata omits build times. For byte comparisons use the same fonts, platform and package versions.

## Provenance and limits

The `records-3` priority run used `runner-4` and `evidence-4`. Six positive studies cover metric gaming, silent omissions and multihop defects. Two studies are clean controls. Development and held-out variants are reported separately in [the full results](paper_artifacts/RESULTS.md). The omission policy anchor was added after development inspection and before priority inference. A 20-line tolerance can cover a short file. Tier 3 requires every exact quote and link in a single candidate; with no positive labels its ROC and PR areas are undefined.

The [frozen report](results/records-3-priority/RESULTS.md) records **558/576 strategy outcomes**. Nine errors and one output truncation left eight missing at 512K and ten at 1M. Repeats share studies, gated strategies reuse source calls, and the judge sees specialist outputs. These results are exploratory. The cost frontier uses unequal observed coverage and estimated post-promotion prices.

**The [strict verification](results/records-3-priority/verification.json) remains failed.** At 128K eight Savant reservations totaled 524,288 output tokens in 59.998626 seconds against a 500,000-per-minute limit. Admission and logging used separate clock reads. Provider-side rates are unknown. The exception, timestamps and [original metrics](results/records-3-priority/metrics.json) are preserved. Replay independently reproduces the available grades and returns nonzero for this exception.
