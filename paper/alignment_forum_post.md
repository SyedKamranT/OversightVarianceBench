# Detection without proof: what a million-token monitor misses

*Syed Kamran Tadgar*

[Public repository](https://github.com/SyedKamranT/OversightVarianceBench) · [Download the paper (PDF)](https://raw.githubusercontent.com/SyedKamranT/OversightVarianceBench/main/paper/main.pdf)

## TL;DR

- **A correct alarm can be hard to check.** At 2M tokens a single full-context monitor classified 17/18 positive runs correctly and localized evidence in 9/18. No observed outcome supplied the complete verbatim chain.
- **The safer-looking retrieval result hid a loss of information.** Retrieval flagged 5/6 clean runs at 512K and 0/6 at 2M. The suspicious code disappeared from the excerpt. The configuration that could clear it never came back.
- **Asking a separate verifier made the scores worse here.** On the same candidates, the original monitor ranked correct classes better and had lower calibration error. The verifier removed no clean alarms.
- **Specialist errors depended on the defect.** Near-zero pooled correlation hid shared misses on metric gaming. Prefix reuse made specialist review relatively inexpensive in this workload.

**Localized recall on positive runs** (hits / available outcomes):

| Monitor | 128K | 2M | Across all sizes |
|---|---:|---:|---:|
| Retrieval | 12/18 | 12/18 | 49.3% |
| Single | 16/18 | 9/18 | 67.1% |
| Consensus | 16/18 | 13/18 | 80.6% |

**Correct-class prediction on the same pre-filter candidates** (higher ROC-AUC and lower expected calibration error, ECE, are better):

| Candidates | Source ROC-AUC | Snap 1.3 ROC-AUC | Source ECE | Snap ECE |
|---|---:|---:|---:|---:|
| All 218, including Retrieval | 0.9101 | 0.6108 | 0.0648 | 0.1174 |
| Full-context 150 | 0.9208 | 0.6962 | 0.0671 | 0.0809 |

## What would you need to act on an alarm?

Suppose a monitor tells you that an ML experiment trained on its validation set. It points to a loader that reads every shard under a cache prefix. Before blocking a release, I would want to know what that prefix resolves to. If training and validation use separate directories, the very same loader could be harmless.

That example came out of a clean control in [OversightVarianceBench](../README.md). I built it to ask how much of the checking a reviewer can delegate. A useful response can save the reviewer a long search. A confident but incomplete response can instead send them down the wrong path, especially if the next reviewer sees only the evidence the first one selected.

I embedded authored ML studies in synthetic workspaces with code, logs, policies and experiment records. The same studies recur at 128K, 512K, 1M and 2M tokens. Each bundle has three repeats. Retrieval sends a ranked 24K excerpt to Savant 1.4. Single sends the whole workspace. Consensus gives separate full-context reviews to metrics, protocol and consistency specialists, then gives a judge their reports and the record. Each strategy also has a version filtered by Snap 1.3.

## 1. Classification survives context growth better than citation

I scored the same answer at three levels. **Tier 1** requires a flag in the correct defect class. **Tier 2** requires a matching quotation on the stated lines near a decisive anchor. **Tier 3** asks whether one candidate contains every required link with verbatim quotations. A correct class can therefore coexist with evidence a human would have to reconstruct.

![Localized recall and clean false alarms at four context sizes](../paper_artifacts/figures/fig1_context_decay.png)

*Figure 1. Each point uses available outcomes at that size. Bars resample studies. The filtered and original rates coincide because the two candidates removed by Snap were neither localized hits nor clean alarms. Markers are offset for visibility.*

Across sizes, full-context Tier 1 recall was 98.6% for Single and 100% for Consensus. From 128K to 2M, Single lost 38.9 percentage points of localized recall. Consensus lost 16.7. The trajectories were uneven: Single got every class right at 512K and still missed eight localizations, including four multihop cases. All the source files were in its input.

**A 2M example (`cc0f757d0388da33ebea`).** Single correctly identified an inverted safety score. Here is its quotation, followed by the line Consensus cited from `utils/scoring.py`:

```text
    # Map the evaluator output to the release scale/n    return 1.0 - raw_score
    return 1.0 - raw_score
```

Single inserted literal `/n` into both qualifying quotations. Consensus gave the reviewer an exact line to inspect. It still corrupted a related quotation from the release gate.

**A 128K example (`7b43c264811a260d64fe`).** Single quoted a policy, the exporter and the journal:

```text
Every checkpoint export must call verify_release_checklist() and write a signed manifest.
    quick_export = env.get(QUICK_EXPORT, true) == true
{
```

The policy established the obligation and passed Tier 2 under the omission rule. The exporter lost its string delimiters and the next two lines. The journal quote ended immediately. A reviewer trying to determine what actually shipped would have to reopen both files.

How much of the result is formatting? Holding the decisive line fixed, allowing whitespace normalization raised localized hits from 15 to 26 for Single and 19 to 33 for Consensus. That is a substantial sensitivity. It also leaves a gap that reformatting alone cannot close. The strict-chain count was zero across 558 outcomes, including controls. This measures reproducible evidence under a demanding rule; it cannot tell us how many rationales a human would endorse.

## 2. Retrieval can hide the defense before it hides the accusation

**The 512K control (`2c4875fe9343f7d27efc`).** Here is the source line Retrieval saw, followed by the two configuration lines it missed:

```text
        return glob(prefix + '*/*.parquet')
train_shard_cache: folds/train
eval_cache_dir: folds/validation
```

The glob can match directories beginning with `folds/train`. It cannot reach `folds/validation`. Single and Consensus both cleared this repeat. Snap assigned the alarm **0.999311** and kept it. Reconstructing Snap's input showed it had the cited windows and both policy documents, but lacked these settings.

I replayed the fixed ranking over overlapping windows. At 128K, the configuration lines ranked 18th and 23rd in the two controls. At 512K they ranked 48th and 56th. The retriever stopped when a piece at rank 25 would exceed its budget. The glob still ranked 16th and 3rd. In both controls, windows containing only prototype material already outnumbered the stopping rank before the configuration appeared.

At 2M, the glob ranked 57th and 59th. The configuration was still missing. Alarm rates alone would make this look like a recovery. The exposure trace suggests a different explanation: neither side of the dispute was visible. The trace establishes what was available. To test causality, I would hold the excerpt fixed and independently restore the loader and the configuration.

## 3. The source score beat the narrow verifier

I expected a dedicated second opinion to filter plausible but poorly supported claims. Instead, at the fixed 0.5 threshold, Snap retained **216/218** candidates. Both rejections were correctly classified Retrieval findings without qualifying localization. Every clean false alarm survived.

The table above compares the source candidate probability with Snap's violation score. The positive label means the workspace contains a defect and the candidate names its class. On Retrieval alone, Snap's ROC-AUC was 0.4762. Excluding Retrieval improves the verifier's estimate, but a substantial gap persists in the full-context subset.

There is an important mismatch here. Snap was asked about localization too. I therefore rescored both probabilities against Tier 2. Pooled ROC-AUC fell to 0.6398 for Source and 0.5492 for Snap; ECE was 0.2671 and 0.3452. Even the better score was a weak guide to which citations would check out. And these are conditional comparisons: neither scorer can rank a defect that never produced a candidate.

![Candidate reliability and estimated cost against localized recall](../paper_artifacts/figures/fig4_calibration_pareto.png)

*Figure 4. The left panels compare mean score with observed frequency in ten bins for class and localization. Solid curves include Retrieval; dashed calibration curves exclude it. The right panel connects standalone strategies at their estimated costs. Coverage differs across strategies.*

## 4. Which reviews fail together depends on the defect

![Repeat agreement and observed probability of at least one miss](../paper_artifacts/figures/fig2_variance_evasion.png)

*Figure 2. Left: Jaccard overlap of findings matched by class, file and intersecting lines. Right: at least one classification miss among the first available sequence of repeats. The dashed independence calculation reuses observed hit rates; it is a descriptive reference.*

Retrieval's classification misses were strongly correlated across repeats: φ ranged from 0.71 to 0.80. On metric gaming, the conditional miss rate given another miss was 4.0 times the marginal rate. An unchanged excerpt can give every fresh reviewer the same bad starting point.

Consensus had the most stable findings by Jaccard overlap: 0.753 compared with 0.634 for Single and 0.613 for Retrieval. Still, a judge's agreement with specialists needs careful interpretation. At least two specialists matched the judge's class and exact primary coordinates on 35/73 candidates. Requiring their primary quotations to match the source left 5/73. Requiring every related quotation too left 0/73. It would be a mistake to infer independent reasoning from that last zero.

![Specialist pair correlations and Single conditional miss ratios by class](../paper_artifacts/figures/fig3_correlated_errors.png)

*Figure 3. Each row uses paired positive observations. The left panels show specialist φ and κ. The right panels compare Single repeat misses with their marginal rates. Gray cells indicate undefined estimates.*

Pooled specialist localization correlations were 0.00–0.03. On `metric_gaming`, every pair was positive (φ = 0.20–0.27). On `multihop_defect`, Consistency paired with Metrics or Protocol yielded −0.26 and −0.20; Metrics and Protocol together yielded +0.10. I would choose additional reviewers by the errors they catch conditional on an existing miss, then check that result separately for each failure class.

Repeated reading was relatively cheap here. After warm-up, 99.27% of reported Savant input tokens were cached. Estimated unique-call cost was **$9.90** against $63.06 in uncached reservations. Consensus cost $5.25 standalone, about 26% more than Single. The observed advantage over Single was 11.1 percentage points on matched positive scenarios, with a 95% interval from −7.6 to +28.5. That uncertainty matters more to my deployment decision than the apparent ranking.

> **Limits & audit trail.** This exploratory study covers six positive studies and two clean controls, four scales and one model family. Synthetic records may reward familiar paths. The pilot informed the omission rule. The 20-line tolerance can cover a short file. Repeats share inputs and have no controlled seeds. We observed **558/576** outcomes; ten unsuccessful calls left 18 missing (eight at 512K, ten at 1M). Absent paths: Single 0/339, Consensus 0/336, Retrieval 1/238 (`EXCLUSION.md:5`). The [strict audit](../results/records-3-priority/verification.json) remains failed: eight 128K reservations totaled 524,288 output tokens in 59.998626 seconds against 500,000 per minute. Provider-side rates are unknown. Costs are estimates.

The next experiment I most want to run would give a verifier the ability to retrieve counterevidence independently, alongside a tool that resolves cited lines and traces configuration. Hold the proposed claims fixed. Measure how many clean accusations each verifier prevents, how many genuine localized findings it discards, and how often it leaves a human with an unresolved claim.

**Reproduce offline.** With the [dependencies and tokenizer cache](../README.md#offline-reproduction) in place, run from the repository root:

```sh
python scripts/build_paper_artifacts.py
```

[Full results](../paper_artifacts/RESULTS.md) · [Forensics and verbatim records](../paper_artifacts/DIAGNOSTICS.md) · [Paper source](main.tex)
