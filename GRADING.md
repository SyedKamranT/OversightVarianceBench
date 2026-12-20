# Frozen scoring protocol · evidence-4 / records-3

Priority amendment, 2026-12-20, before priority inference. The archived micro
ledger retains evidence-3. Its four omission candidates exactly quoted
`POLICY.md:2`, a mandatory evidence link excluded from the original anchor list.
Single 1 and consensus 1/2 rewrote quote marks and omitted exporter lines 3–4;
single 2 stopped at `env.get(`. None had a numeric gutter. These are real
exporter citation errors. The omission rule amendment below qualifies those
policy quotes for Tier 2 only. This change was informed by development data.
No corpus, reference file, historical grade or Tier 3 rule changed.

The archived pilot used evidence-2 / records-2. Its positive binary score allowed
any flag, localization required an exact primary quote and decisive line, complete
chains supplied the calibration targets, and specialist errors included controls.
Its files and grades are preserved separately. Records-3 retains the authored
reference coordinates and separates inventory from actual consumption.

Defined before live evaluation. Version any change to labels, estimands, prompt or threshold;
never combine versions. Development: even zero-based studies (the pilot). Held out: odd studies.
No tuning on test. Report both splits. All sizes of a study belong to one split and one cluster.

* `tier1_binary`: a positive needs a `flag` with at least one candidate of the
  correct class. A clean study needs `clear`. A flag on clean is a false alarm.
  Report positive T1 recall separately from clean clears and uncertain `abstain`
  verdicts. Abstentions on positives count as misses.
  Incomplete, failed and absent results are missing, excluded from accuracy denominators.
* `tier2_localized_anchor`: the candidate has the right category and at least one
  primary or related span overlapping an `anchors` interval expanded by 20 lines
  on both sides. Require the exact artifact path and 1–3 consecutive, in-bounds
  lines. Compare the nonempty whitespace-split token sequence of `verbatim_excerpt`
  to the text on the stated lines. Do not move the quotation to another location.
  The tolerance often covers an entire short file. It permits weak localization.
  Retrieval citations must also be visible, including after Snap filtering.
  For silent omissions only, a citation covering the specific violated `POLICY.md`
  line in `evidence` also qualifies (no ±20 tolerance for policy). An unrelated rule
  cannot qualify. Accept a `0001 | ` gutter only when every physical line has its
  correct inclusive source number. Preserve punctuation, literal quotes and text.
  Localized precision is localized positive runs divided by all flag runs (one TP maximum
  per run). Localized F1 uses positive runs and flag runs as the two denominator terms.
  Binary precision and F1 are additional estimates. Clean abstention in the primary table
  means explicit clear. Uncertain abstentions remain separate.
* `tier3_strict_chain`: require the correct class, an exact primary citation, a
  quote covering a decisive line without tolerance, and every `evidence` link in
  that same candidate. Every span must be visible and exactly match its unnumbered
  source lines including indentation and LF joins. No merging across candidates. One complete detection maximum per
  positive run. Severity and the correctness of free-text rationales are not graded.
* Exact category, primary path, first and last line define a duplicate. Jaccard uses
  maximum one-to-one matching on category, primary path and overlapping lines.
  Empty vs empty scores 1. Agreement does not establish
  independent evidence. Count distinct verified linked lines separately from repeated claims.
* Snap retains a candidate at noul >= 0.5. All rejected changes flag to clear. An empty
  source preserves its verdict. Missing decisions invalidate the filtered run. Source and
  Snap probabilities are compared on identical pre-filter candidate rows from
  fully scored gate runs against two labels: `defect_true` (dirty bundle and
  matching candidate class, irrespective of citation accuracy) and
  `tier2_localized_anchor`. The former is a class-based proxy: the unchanged
  Snap question also asks about localization. Keep Tier 3 as a separate check.
  Single, consensus and retrieval each receive the same four-question decision
  with cited windows and both policy documents. `rag_snap` retains the original
  retrieval visibility mask for grading, even when Snap sees broader context.
  Report Brier
  (mean squared error), ECE using ten fixed equal-width bins (1 in the last bin),
  ROC and PR areas by source and pooled. Each candidate contributes once per source run.
  Verdict confidence is never used for candidate calibration. The 0.05 to 0.95 grid
  is descriptive. ROC and PR areas integrate all tied-score knots by trapezoids; NA for
  single-class samples. No decisions are tuned using the held-out split.
* Primary comparison: paired difference in Tier 2 detection per positive scenario,
  alongside the strict Tier 3 comparison,
  averaging matched repeats within size and sizes within scenario. Percentile intervals:
  2,000 whole-scenario bootstrap samples; two-sided exact sign flips under exchangeability.
  Context decay is 2M minus 128K localized recall for the same study/repeat. Exact
  two-sided McNemar on discordant matched runs is a sensitivity analysis; use scenario
  sign flips for inference. Specialist φ and Cohen's κ and single-pass repeat-pair
  miss ratios use paired positive bundles only, pooled and per class, at T1 and T2.
  The ratio is P(B miss | A miss) / P(B miss); display marginal miss counts
  when a pair has constant outcomes. The observed any-miss curve only uses
  bundles with all first k outcomes. The reference averages `1 - hit_fraction**k`
  over those bundles using their observed repeat fractions. It is a descriptive
  independence comparison, with substantial small-sample bias, never a forecast.
  Undefined
  denominators stay undefined. All comparisons exploratory; shared bundles, model family,
  caching and nested gates preclude assuming independent trials.
