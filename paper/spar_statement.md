# When can a monitor’s evidence justify action?

**Syed Kamran Tadgar · SPAR Spring 2027 research statement**

I want to study the point at which a model’s suspicion becomes evidence that a human can safely act on. Consider a release reviewer who flags a training pipeline for reading validation data. The reviewer has found a loader that reads every shard under a prefix. The configuration puts training and validation in separate directories. A second reviewer who sees the same loader and the same policy can confidently repeat the accusation. What should the second reviewer have been able to inspect, and how would we know whether giving it that access helped?

This question connects two systems I built. [OversightVarianceBench](../README.md) measures the gap between detecting a defect and supplying a checkable account of it. [RepoXray](https://github.com/SyedKamranT/RepoXray) gives me tools for testing parts of that account against real code. At SPAR, I want to use both to test whether an oversight system can reject unsupported accusations while preserving genuine findings.

## What the benchmark changed my mind about

I expected finding the right defect in a large workspace to be the main bottleneck. I now think a useful evaluation has to budget separately for discovering a problem, locating evidence and establishing that the evidence entails the claim.

I collected 558/576 strategy outcomes across 128K, 512K, 1M and 2M tokens. The exploratory design used six positive studies and two clean controls within one model family. A single full-context review identified the correct class in 17/18 positive runs at 2M, yet localized a supporting citation in 9/18, down from 16/18 at 128K. A judge with metrics, protocol and consistency reviews localized 13/18 at 2M. No observed outcome supplied every required link verbatim. That strict rule penalizes transcription errors, so I cannot infer that every underlying diagnosis was wrong.

The specialist results suggest a way to choose reviewers. Pooled localization errors had near-zero correlation. On `metric_gaming`, every specialist pair shared misses (φ = 0.20–0.27). On multihop defects, the pairs involving Consistency had negative correlations. Meanwhile, 99.27% of reported Savant input tokens were cached after warm-up. Consensus cost about 26% more than Single on this workload. Cheap additional reviews are useful only to the extent that they catch errors an existing reviewer would miss.

The loader example is from a clean 512K record. The configuration was absent from both the retrieval excerpt and the verifier’s input. Snap 1.3 retained that alarm at 0.999311. Overall, it retained 216/218 candidates and eliminated no clean false alarms. On class correctness, source probabilities achieved ROC-AUC 0.9101 versus 0.6108 for Snap, including Retrieval. Changing who evaluates a claim can leave the evidence selection problem intact.

## What I can build on

RepoXray combines deterministic abstract syntax tree (AST) import graphs, citation verification, compilation of executable Semgrep YAML rules and patch applicability checks on real open-source repositories. These components let me distinguish several questions a model can conflate. Does the cited symbol exist at this revision? Can the relevant module import it? Does the proposed rule find the alleged pattern? Can the patch be applied? A positive answer to all of them can still leave runtime behavior unresolved. That boundary gives me a concrete place to introduce an execution oracle or escalate to a person.

## Three alternative 10–12 week sprints

### A. Cross-family monitor decorrelation

**Does changing model family reduce joint misses on metric gaming?** I would compare same-family specialist pairs with cross-family pairs on the same held-out records, fixing role instructions, evidence access and the review budget. I would rotate families across roles to separate family effects from the advantage of a particular prompt.

The primary outcome would be the fraction of a baseline reviewer’s missed defects that its partner localizes. I would also report joint miss rates, marginal recall, clean accusations and within-class φ. A weaker partner can reduce a correlation without rescuing many cases. I would count the proposal as successful only if the mixed pair recovers more missed defects at comparable cost and clean-alarm rates. The deliverable would be a matched evaluation with a public breakdown of unresolved cases.

### B. Planted oversight failures in real repositories

**Does the detection gap survive when the workspace has a real history and an executable oracle?** I would pin open-source ML or agent repositories with reproducible tests, then introduce small changes such as a reporting path that silently excludes failed runs. Each change would have a clean counterpart with similar surface cues. A withheld test would have to distinguish the pair before either entered the evaluation.

I would hold out entire repositories, keep oracle code out of reviewer inputs and screen diffs for giveaway markers. The key comparison would be the fraction of correctly classified failures for which the monitor identifies the responsible code and predicts the failing behavior. I would release paired revisions, reproducible tests and a record of excluded cases, including flaky tests. This would expose where the synthetic benchmark makes localization artificially easy or hard.

### C. Full-context and symbolic verification gates

**Can independent access to counterevidence reduce false alarms without losing localized recall?** This is my preferred sprint. I would freeze candidate generation and compare excerpt-only review, full-context review, deterministic checks and a hybrid. The hybrid would resolve each citation against a pinned revision and follow relevant imports and configuration references. A context-aware reviewer would receive the resulting evidence and search for a concrete way the accusation could be false.

I would evaluate the gates on the same proposed findings, including clean decoys. I would measure false alarms removed against genuine localized findings lost, separately reporting abstentions, tool failures, latency and cost. An ablation withholding configuration access would test the mechanism suggested by the loader case. If a gate merely declines difficult cases, the abstention and human-review burden should make that visible.

## Accountability and mentorship

The [audit](../paper_artifacts/DIAGNOSTICS.md) records 18 missing outcomes at 512K and 1M. Absent paths were Single 0/339, Consensus 0/336 and Retrieval 1/238. The [strict check](../results/records-3-priority/verification.json) still fails: 128K ledger timestamps show 524,288 reserved output tokens in 59.998626 seconds against 500,000 per minute. Provider-side rates are unknown.

I would bring the implementation and replay infrastructure. I would particularly value a mentor’s help choosing a defensible human-review budget, specifying what evidence would falsify the proposed mechanism, and deciding when a static check justifies clearing a claim. I want the sprint to end with a result that changes how a reviewer allocates attention, even if the hybrid fails.
