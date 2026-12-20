# When can a monitor’s evidence justify action?

**Syed Kamran Tadgar · SPAR Spring 2027 research statement**

[OversightVarianceBench](https://github.com/SyedKamranT/OversightVarianceBench/blob/submission-2026-12/README.md) · [Paper (PDF)](https://raw.githubusercontent.com/SyedKamranT/OversightVarianceBench/submission-2026-12/paper/main.pdf) · [RepoXray](https://github.com/SyedKamranT/RepoXray)

## Proposal: Full-context and symbolic verification gates (10–12 weeks)

Can a verifier prevent false alarms by looking for evidence that would clear a suspect finding? In a release review, a monitor warned that a loader collecting every cached shard under a prefix could mix validation data into training. The configuration put those datasets in separate directories. Neither the monitor nor its verifier saw that configuration, per offline replay.

I observed this in OversightVarianceBench, an exploratory study I built around synthetic ML workspaces. I used Subquadratic's `subq-savant-1.4`, a 4M-token reasoning model (early access), in three ways. **Retrieval** gives it a ranked excerpt, **Single** gives it the whole workspace, and **Consensus** gives a judge the workspace and three specialist reviews covering metrics, protocol and consistency. Each pipeline also has a gated copy: `subq-snap-1.3`, a probabilistic decision model, scores each proposed finding using cited excerpts and policy documents.

At 512K tokens, Retrieval flagged 5/6 clean runs: two controls with three repeats each. Snap kept the loader accusation with a score of 0.999. Across sizes, Retrieval raised 7/24 clean alarms. Single and Consensus together raised only 3/47, leaving little room to measure improvement with the existing decoys. A useful test needs more independent controls where a compelling local clue has a benign explanation elsewhere.

### What I would build and measure

**Weeks 1–2:** On the existing 512K controls I would cross loader visibility with configuration visibility in a 2×2 counterfactual. I would freeze the grading script before scoring. Does restoring the configuration clear the accusation when the loader remains visible?

**Weeks 3–5:** I would extend RepoXray’s AST graph to trace configuration references and resolve citations to source lines. For the loader, the gate would follow overrides and compare selected files with the validation manifest. A full-context reviewer would look for counterevidence. Unresolved overrides would go to a human.

**Weeks 6–9:** I would build and run **10–15 development pairs** and **30–40 independent held-out pairs** through Retrieval (primary) and the full-context pipelines separately. I would target 40 held-out pairs and fix the count before scoring. Each synthetic defect has a clean counterpart and a hidden executable test. I would harden benign decoys on development families alone, freeze them before held-out runs and seal the outputs.

The independent unit is the scenario family, with one pair per scenario family and no shared repository across families. I would split and bootstrap by family. Real repositories are a stretch goal outside the pilot.

**Weeks 10–12:** On development families I would select the source-confidence threshold with the fewest clean alarms at matched gate recall, then freeze thresholds. The gate is a pure filter on that baseline: it can only remove accusations, so alarms and recall cannot increase. I would evaluate held-out outputs, report the measured baseline alarm rate, repeat with configuration withheld and release the artifact and casebook.

**Recall loss** is the share of all positive pairs where filtering removes a baseline localization. One loss costs 2.5–3.3 pp. At 30 and 40 pairs, the exact one-sided 95% Clopper–Pearson upper bounds are 9.50% and 7.22% for zero losses, 14.86% and 11.32% for one, respectively.

**Decision rule:** Observed recall loss above 15 percentage points means failure regardless of alarm counts. If that test passes but there are fewer than 10 baseline clean alarms, only the false-alarm criterion is underpowered and the outcome is inconclusive. Otherwise, a relative reduction below 25% means failure. Success requires at least 50% fewer clean alarms (one-sided exact McNemar p < 0.05), observed loss at most 5 percentage points and an upper bound at most 15 percentage points. All other outcomes are inconclusive. I would report intervals and claim no win in inconclusive cases.

Removing five alarms with none added gives p = 0.03125; removing four gives 0.0625. I would reserve strict 5 pp non-inferiority for a 100+ pair follow-up.

### Why this test

The benchmark contains two positive studies per failure class and two clean controls. I observed 279/288 ungated base runs (9 unique missing runs), or 558/576 outcomes including gated copies. At 2M tokens, Single classified 17/18 positive runs correctly but localized evidence in only 9/18. No candidate supplied the complete verbatim chain. Truncation, punctuation changes and malformed line separators accounted for 230/411 text mismatches. Paired link-recall intervals favor Consensus over both alternatives and Single over Retrieval.

Snap retained 216/218 candidates. The source monitor’s pooled class ROC-AUC of 0.91 rested on only 25 negatives. Its advantage over Snap had a 95% study-bootstrap interval of 0.1251 to 0.5633, but the corresponding localization interval included zero. I want to give simple confidence thresholding a fair chance before recommending a more expensive gate.

*Audit note: [Absent paths](https://github.com/SyedKamranT/OversightVarianceBench/blob/submission-2026-12/paper_artifacts/DIAGNOSTICS.md): Single 0/339, Consensus 0/336, Retrieval 1/238. The [128K reservation check](https://github.com/SyedKamranT/OversightVarianceBench/blob/submission-2026-12/results/records-3-priority/verification.json) failed: 524,288 tokens in about 60.0 s against 500,000 per minute.*

### Engineering starting point

In [RepoXray at 15ec5d4](https://github.com/SyedKamranT/RepoXray/commit/15ec5d4caa8768cc12c24bf282f4edf7348e891d), I built static import graphs and checked flagged claims in real repositories spanning 128K–1.73M packed tokens. I verified 40/41 consensus citations, matched 10/10 executable Semgrep rules to their cited ranges and confirmed that 18/18 proposed patches passed `git apply --check`. These are pass rates on flagged claims. Measuring specificity on clean counterparts is new work for SPAR. RepoXray does not yet trace configuration references; implementing that capability is the principal engineering task for the loader case.

I would value a mentor’s help deciding when static evidence warrants clearing an accusation and setting a realistic human-review budget. I would release the paired fixtures, replay code and a casebook of decisions where an extra check changed what a reviewer should do.

## Fallback 1 — Cross-family monitor decorrelation

The specialist results motivate a hypothesis about reviewer selection. On `metric_gaming`, localization errors had φ = 0.20–0.27 across 23–24 pairs from two studies, statistically inconclusive and consistent with shared item difficulty. I would measure how often a partner recovers a missed finding on 30+ independent defects at 128K–512K, where several model families can read the same input. I would rotate roles and report both matched-call and matched-dollar comparisons: same-family reviewers can share cached prefixes, while cross-family pairs pay for uncached input.

## Fallback 2 — Planted oversight failures in real repositories

I would build 25–30 pinned ML or agent repository pairs with matched clean revisions and held-out executable test oracles. I would screen for giveaway markers, hold out entire repositories and score graded link recall alongside clean alarms. The release would include failing and passing traces so another researcher could check whether each planted defect changes behavior.
