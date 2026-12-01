---
title: "Evaluating Second-Order Improvement in Resource-Bounded Boolean Program Synthesis: An Auditable Experimental Study"
version: V07
author: "Feliciano Manzano Casas"
affiliation: "Independent researcher (no institutional affiliation)"
email: "felimanzano.research@gmail.com"
date: 2026-12-01
lang: en
---

# Evaluating Second-Order Improvement in Resource-Bounded Boolean Program Synthesis: An Auditable Experimental Study

## RSI-R-3.0-Core

**Author:** Feliciano Manzano Casas  
**Affiliation:** Independent researcher (no institutional affiliation)  
**Correspondence:** [felimanzano.research@gmail.com](mailto:felimanzano.research@gmail.com)  
**Status:** technical preprint draft; diagnostic experiments, not peer-reviewed or independently replicated.  
**Experimental cut:** V22, 1 December 2026. **Manuscript revision:** V07. Suggested subject area: artificial intelligence / symbolic program synthesis.

### Abstract

We investigate whether a typed, resource-metered Boolean-program synthesis system can acquire mechanisms that improve its own learning process. The system has mutable object-level search policies and meta-level components but retains a fixed verifier, accounting tariff and admission protocol. The study comprises six arms of 20 diagnostic seeds each, with 20 scheduled generations per seed and 38 verified historical controls reused.

The Pareto-guarded width-4 validation bridge did not eliminate the transfer-cost penalty observed under width-3 selection. A bounded alternative evaluation route with three-bank ranking reduced aggregate transfer cost by 6.31% relative to the ancestral baseline (85/120 versus 84/120 exact matches), at a 43.33% increase in cumulative learning cost. In separate object-memory diagnostics on three seeds, empirical abstention limited recurring execution overhead to below 0.11%, but discovery and admission costs produced negative net savings in all three.

In the final 40-campaign comparison, both the meta-enabled and meta-frozen arms solved 86/120 transfer tasks. No second-order mechanism was acquired. All 526 completed paired inner assays returned identical final object abstract syntax trees and bridge outcomes; 412 evaluated no object candidate in either branch, and all 1,064 started branches reached the 20-expansion inner search cap. The planned external mechanism transplants were therefore not evaluable.

These exploratory results document a specific failure to elicit and discriminate second-order improvements under the tested protocol, rather than a general limit on recursive self-improvement. Neither end-to-end computational efficiency nor metacognitive improvement is established. Code, protocols, logs and campaign archives are prepared for release to support independent verification.

**Keywords:** program synthesis; symbolic meta-learning; bounded recursive self-improvement; resource accounting; counterfactual evaluation; negative results; library learning.

## 1. Research question and scope

Improving the policy used to solve tasks is not the same as improving the mechanism that discovers better policies. Higher task accuracy or lower inference cost on a target bank is therefore insufficient to establish recursive self-improvement (RSI). We study whether a compact, deterministic symbolic system can acquire an executable mechanism that improves subsequent learning under a fixed logical resource budget, and whether its effect can be separated from the accompanying solver.

We distinguish three levels operationally:

* **Object-level adaptation:** modifying how the solver searches for circuits on tasks.
* **Second-order acquisition:** modifying an executable mechanism (`hindsight`, `meta_queue`, `library`, or certified `mabs_k` abstractions) that shapes candidate generation, filtering, or selection.
* **Recursive improvement:** a chain of second-order transitions ($M_0 \to M_1 \to M_2 \to M_3$) whose causal benefits are established on subsequent experience.

Meta-level syntax alone does not imply second-order productivity, and a better solver is not automatically a better learning mechanism. The planned $M_0 \to M_1 \to M_2 \to M_3$ chain is future work, not a result claimed here.

The Boolean synthesis substrate (`width=3` to `width=4`, catalogue depth up to 3) trades raw expressivity for deterministic accounting, semantic verification, and reproducible failure inspection. No runtime language model is part of the evaluated system. All experimental engineering and protocol design were human-directed with AI assistance (**GPT-6.2**, **Gemini Carbon**, and **Gemini Neon**); external design choices and AI-assisted edits are not autonomous discoveries of the studied system.

### 1.1 Empirical contributions

1. **Scale-dependent search selection:** a measurement of how local width-3 selection can coincide with higher width-4 transfer cost, and how a bundled intervention (`F_escape`) meets the prespecified transfer criteria without banning syntax families.
2. **Cost decomposition of object abstractions:** an empirical separation of discovery, empirical validation guard, and execution overhead showing why safe abstention does not imply net savings in short horizons.
3. **Diagnostics of second-order evaluation:** a 40-campaign comparison of meta-enabled and meta-frozen variants, documenting zero promotions, saturation of the inner expansion cap, limited object-candidate evaluation, and outer joint-filter rejections.
4. **Reproducibility resources:** preservation of positive, negative and non-evaluable outcomes, with checksum manifests, cold audits and reserved confirmatory seeds.

## 2. System, formal rules, and experimental setup

### 2.1 Typed policies, mechanisms, and abstractions

Each policy has six symbolic components: object-level `queue`, `hole`, and `prune`, and meta-level `library`, `hindsight`, and `meta_queue`. Policies and libraries are executable typed representations supported by a search archive, program corpus, semantic equivalence and reachability checks, and QF_LIA reasoning. Budgets, admission contracts, verifier semantics, and the accounting tariff are fixed by the protocol rather than freely rewritten by the learner.

Object-level abstractions are denoted `abs_k` and meta-level abstractions `mabs_k`. In the `G2_meta` population, global object-macro acquisition is disabled (`use_stitch = False`), while `G2_meta` enables `meta_stitch_mode = 'mabs_real_v1'` with `preserve_policy_occurrences = True` and `meta_mutation_depth = 2` (bounded within `meta_limit = 24`), whereas `G2_frozen_meta` enforces `freeze_meta = True` and `meta_stitch_mode = 'off'`. Contextual-memory diagnostics (`A.3`) are reported separately and are not active in the final `G2` population.

### 2.2 Tasks, budgets, and information isolation

Tasks come from a modular Boolean circuit family (`width=3` for development and near validation; `width=4` for bridge and transfer; catalogue depth $\le 3$). The learner observes only the permitted observational view; full hidden-table correctness (`solved`) is evaluated on held-out (6 tasks/seed) and transfer (6 tasks/seed) banks at generation 20—giving denominators of 120 per arm—without being used as a promotion signal. Held and transfer costs measure evaluating those final diagnostic banks, not cumulative learning expenditure.

**Worked example.** The first development task regenerated by `banks(60332, 0, 6, 3)` in `rsi_r_2/task_families.py` (ID `c1268e9a7033ba4a`, hybrid contract) has the following labels in binary input order $(x_0,x_1,x_2)=000,001,\ldots,111$: the visible sequence is `(0, 0, 1, ?, 0, 1, ?, 1)`; the two unobserved rows are `011` and `110`. The learner receives the observation mask and visible labels, not the full target. The catalogue contains the reference circuit $f=(\neg x_0\land x_2)\oplus(x_2\lor x_1)$ and the alternative $g=\neg(x_0\oplus x_2)\land(x_2\lor x_1)$. Both match all six observed labels, but on the hidden row `110`, $f=1$ and $g=0$. Only $f$ matches the complete target. This illustrates why observation-consistent solutions and exact hidden-table matches are different outcomes; it does not assert that a historical search actually selected either circuit. The ancestral object policy (`queue = cost`, `hole = 0`, `prune = 0`) orders partial typed ASTs by the cost feature, breaks hole-score ties by index and does not request heuristic deferral. Evolved policies can change those decisions using observable features such as matched rows, remaining holes and refutations. A positive `prune` score defers a candidate unless a certified refutation already warrants removal. Thus object-policy adaptation changes the bounded search process, not the task labels or the verifier.

For `G2_meta`, each generation `(seed, gen)` provisions inner banks using salt `g2_meta_inner_v1:{seed}:{gen}` (2 dev and 2 val tasks at $w=3$, plus 2 bridge tasks at $w=4$), enforcing disjunction from that generation's outer banks and mutual disjunction among the three inner banks. Bank provisioners isolate hidden truth tables from the learner; isolation and hidden-label invariance are verified by regression tests.

Logical work is metered by the frozen tariff `F0-events-v3`:

$$
U = 576\,N_{\mathrm{vm}} + 373\,N_{\mathrm{obs}} + 635\,N_{\mathrm{lia}}
$$

where $N_{\mathrm{vm}}$, $N_{\mathrm{obs}}$, and $N_{\mathrm{lia}}$ count VM steps, observational operations, and QF_LIA operations (`obj_exp` and `meta_exp` are logged as diagnostic counters with zero direct weight in $U$). Wall-clock time and memory are external telemetry only. Each population arm caps expenditure at 6.5 billion U per generation and 72.0 billion U per campaign, reserving $\min(250{,}000{,}000,\lfloor L_{\mathrm{eff}}/10\rfloor)$ U for transactional closure on the parent ledger. Incomplete evaluations cannot promote candidates, and once a campaign is exhausted, subsequent scheduled transitions may record unchanged state at zero learning cost. SQLite generation checkpoints preserve deterministic logical state and reject cross-variant resumption when `G2` configuration fields differ.

**Calibration and interpretation of U.** The coefficients are empirical weights, not complexity-theoretic constants. The final calibration (`diagnostics/calibrate_group.py`, `results/calibration_v4/calibration.json`) fitted positive event weights to process CPU nanoseconds using relative-error least squares without an intercept, constraining the mean predicted-to-measured ratio for each workload family to $1\pm0.18$ before integer rounding. The fit used 102 workload measurements from six diagnostic seeds (`60344–60349`); a subsequent validation used 34 measurements from two other diagnostic seeds (`60350–60351`) after sealing the candidate weights. The five workload families were VM, observer, QF_LIA, bank and generation. On that validation set, the median and 90th-percentile absolute relative errors were 18.97% and 23.14%, and the maximum family bias was 22.44%, within the protocol's technical thresholds of 20%, 35% and 25%, respectively. The mean generation prediction was only 82.75% of measured CPU cost. These measurements include repeated workloads; they are not independent population trials. Calibration was iterative and hardware-specific (AMD EPYC 9V74, Python 3.13.5; see `INFORME_F0.md` and `U_FROZEN_MANIFEST.json`). U is therefore a frozen, deterministic effort proxy in CPU-nanosecond-equivalent units, not a measured runtime or a guarantee of comparable physical speed on other workloads or hardware. In particular, a 5% change in U is not necessarily a 5% change in CPU time.

### 2.3 Real second-order assay (`real_v1`) and causal transplant design

In `G2_meta`, `real_v1` replaces synthetic second-order fixtures with a paired internal counterfactual assay using inner banks (2+2 at $w=3$ and 2 bridge tasks at $w=4$), `task_budget = 150`, `bridge_budget = 350`, `anytime_refine_budget = 40`, `mutation_depth = 2`, `meta_budget = 20`, `meta_limit = 24`, `max_evals = 2`, and a cap of 20 inner meta expansions per branch. Sub-ledgers charge realized work to the parent ledger under caps of 190 million U for the shared initial reference (or fallback within that same 190 million U cap if sharing conditions fail), 300 million U per branch for object learning, and 205 million U per branch for bridge evaluation, bounded by a combined assay ceiling of 1.2 billion U.

To prevent wasted spend, `real_v1` skips with zero assay cost when incumbent `dev` coverage is zero (`real_v1:skipped_zero_dev_coverage`) or when a `meta_only` candidate alters only `library` with object acquisition disabled (`real_v1:inactive_library_slot`). A candidate ($\mathrm{cand}$) is admissible against ($\mathrm{ref}$) only if the assay completes with positive bridge consistency in both branches and zero truncation, and satisfies the following rule (where $C$ counts observation-consistent solutions, not exact hidden-table matches):

$$
C_{\mathrm{bridge}}(\mathrm{cand}) \ge C_{\mathrm{bridge}}(\mathrm{ref}) \quad \text{and} \quad \Big(\big(U_{\mathrm{bridge}}(\mathrm{cand}) < U_{\mathrm{bridge}}(\mathrm{ref})\big) \;\lor\; \big(C_{\mathrm{bridge}}(\mathrm{cand}) > C_{\mathrm{bridge}}(\mathrm{ref}) \land U_{\mathrm{bridge}}(\mathrm{cand}) \le U_{\mathrm{bridge}}(\mathrm{ref})\big)\Big).
$$

Accepted `meta_only` candidates under `real_v1` are ranked by `(-C_bridge, delta_U_bridge, U_bridge, policy_nodes, eval_index)`, while object and `joint` candidates retain the `F_escape` three-bank ranking (`joint` must also clear object gates).

For an eligible acquired mechanism ($M_1$), the planned external attribution test is a $2\times 2$ transplant matrix crossing object resolver (ancestral $A$ vs. evolved $E$) with mechanism ($A$ vs. $E$) at matched logical caps. The contrasts below denote componentwise comparisons of coverage and cost, not subtraction of an unspecified scalar utility:

* $\Delta_{\mathrm{anc}} = \mathrm{AE} - \mathrm{AA}$: causal effect of the acquired mechanism on the ancestral resolver.
* $\Delta_{\mathrm{evo}} = \mathrm{EE} - \mathrm{EA}$: causal effect of the acquired mechanism on the evolved resolver.

### 2.4 Arms, precommitted gates, and seed hygiene

All six population arms operate on diagnostic seeds `60332–60351` across 20 generations: `A_capped` (ancestral baseline), `H_capped` (stratified `slots_e1` frontier and batch selection), `F_bridge` (`H` + Pareto cost guard + width-4 bridge), `F_escape` (`F_bridge` + bounded escape route + three-bank ranking), `G2_meta` (`F_escape` + `real_v1` + `meta_mutation_depth = 2` + `mabs_real_v1`), and `G2_frozen_meta` (`F_escape` base with meta mutations and meta-library acquisition frozen). Of the 38 historical controls reused after verification, 20 are `A_capped` and 18 are `H_capped` (two `H` seeds, `60342` and `60349`, were rerun under caps and supersede their uncapped versions). Pilot (`65001–65005`) and confirmatory (`70001–70020`) seeds are excluded from this closure.

The following operational decision criteria were fixed before their respective population runs. The object-memory and meta-acquisition criteria were separated after the object-memory diagnostics and before the final G2 population; this is a documented change of research scope, not a retroactive pass of the original combined criterion. The transfer floor and ceiling are engineering acceptance thresholds, not a statistical non-inferiority test. Matched caps constrain available work; realized learning costs may differ between arms.

* **Gate 1 (`GO`):** $\ge 83/120$ transfer tasks solved, aggregate transfer U $\le 11{,}239{,}388{,}593$ (5% integer floor above `A_capped`), zero regressive compression promotions, zero hard commit failures, $< 5$ seeds with peak-to-final loss, and passing cold audits.
* **Gate 2-Obj:** positive net object-abstraction amortization (unsatisfied in `A.3`; separated from `Gate 2-Meta` by the `V22` amendment).
* **Gate 2-Meta (`GO`):** transfer floor/ceiling met, $\ge 3$ diagnostic seeds acquiring real second-order mechanisms under `real_v1`, $\ge 1$ completed causal transplant showing strict advantage at matched logical caps, zero commit failures or frozen-arm meta changes, and 6/6 passing cold audits (3 seeds per `G2` arm).

## 3. Scale-dependent selection and bounded alternative evaluation

While `H_capped` lowers held cost relative to `A_capped`, it raises aggregate transfer cost by +23.90% (13,262,447,963 U vs. 10,704,179,613 U). Adding the Pareto cost guard and width-4 bridge (`F_bridge`) leaves transfer cost +22.42% above `A_capped` (13,103,704,104 U). Across 77 bridge evaluations in `F_bridge`, 7 are rejected (including 6 of 54 involving `prune`), and all 70 passing candidates have non-higher bridge U, showing that the implemented selection package did not eliminate the transfer-cost penalty. The 77 comparisons are events, not necessarily distinct policies, and include only candidates that reached the bridge.

In a targeted autopsy of seeds `60339`, `60344`, `60348`, and `60351`, `hindsight` rejects 153 of 156 post-G3 events involving a relevant alternative `queue`, and all 48 instances of an examined `queue`–`prune` coadaptation for insufficient conflict resolution rather than premature ancestor deferral. Across 12 counterfactual replays (three boundaries per seed), aggregate candidate-vs.-incumbent U shifts by +5.82% on `dev` (1,414,106,297 vs. 1,336,381,312), +19.45% on `val` (1,519,911,747 vs. 1,272,451,563), and −38.83% on the bridge (4,610,991,138 vs. 7,537,853,265; approximately −25.64% combined across the three banks), with 10 of 12 satisfying the subsequent escape rule retrospectively. These four seeds and replay boundaries were selected for diagnosis; the 12 replays are correlated and are not an independent test of the intervention.

To test whether this barrier can be bypassed without banning syntax families, `F_escape` retains the historical hindsight verdict but reserves at most 1 of the 8 existing evaluation slots (without adding budget) for a deterministic canonical rotation of well-formed object-only candidates rejected solely for insufficient conflict resolution with zero premature ancestor deferrals. Escape admission allows local U increases on `dev` and `val` provided observational coverage, task identities, and solution parsimony are preserved, while requiring non-inferior bridge coverage, strictly lower bridge U, non-higher bridge expansions, and strictly lower combined three-bank U. Admitted ordinary and escape object candidates then compete under a common bridge-aware three-bank ranking.

**Table 1.** Final-generation totals across all six arms on seeds `60332–60351` (20 seeds per arm; `solved` denotes exact hidden-table matches on held/transfer banks; `Exhausted` counts `campaign_exhausted` transitions).

| Arm | Held solved /120 | Held U | Transfer solved /120 | Transfer U | Learning U | Exhausted |
|---|---:|---:|---:|---:|---:|---:|
| `A_capped` | 8 | 2,624,882,947 | 84 | 10,704,179,613 | 1,001,859,813,577 | 0 |
| `H_capped` | 7 | 2,203,890,015 | 85 | 13,262,447,963 | 1,304,487,894,158 | 12 |
| `F_bridge` | 7 | 2,177,467,560 | 86 | 13,103,704,104 | 1,372,269,348,656 | 6 |
| `F_escape` | 8 | 2,335,073,491 | 85 | 10,028,741,528 | 1,435,986,290,186 | 70 |
| `G2_meta` | 8 | 2,380,237,078 | 86 | 9,317,733,685 | 1,435,793,395,981 | 97 |
| `G2_frozen_meta` | 8 | 2,394,263,032 | 86 | 9,283,055,484 | 1,422,336,552,443 | 40 |

`F_escape` satisfies **Gate 1 (`GO`)**: 85/120 transfer tasks solved, transfer U 6.31% below `A_capped`, zero regressive compression promotions or commit failures, peak-to-final loss in only 3/20 seeds, and passing cold audits (927,217 semantic checks and 1,018 cost identities). Paired against `A_capped`, transfer cost is lower/equal/higher on 7/8/5 seeds (median ratio 1.0). Across 327 scheduled escape evaluations, 291 complete, 36 truncate, 31 are admitted, and 22 are selected across 16 seeds (12 raise local cost; 2 raise diagnostic transfer U; 3 lose diagnostic transfer coverage at that step). Direct escape candidate evaluations spend 313,959,597,022 U (299,383,752,819 U on attempts not directly yielding a selected escape promotion), lifting aggregate learning U +43.33% above `A_capped`.

**Cost of the improvement process.** Relative to `A_capped`, the observed transfer-bank saving is 675,438,085 U, whereas additional cumulative learning work is 434,126,476,609 U. The saving on the final evaluation bank therefore does not offset the additional training expense within the measured horizon. No claim is made about longer-horizon amortization: it would require a separately defined workload and evidence that the measured savings persist. Moreover, the escape route, altered admission and three-bank ranking were introduced together; their separate causal contributions are not identified by this comparison.

**Table 2.** Descriptive dispersion of paired final transfer-cost differences across the 20 diagnostic seeds (first arm minus second arm; millions of U). Quartiles are linearly interpolated empirical percentiles (inclusive method); counts indicate the number of seeds with lower, equal or higher cost. Negative differences favor the first arm in cost only, not necessarily in exact coverage.

| Paired comparison | Median | Q1–Q3 | Min–max | Lower / equal / higher |
|---|---:|---:|---:|---:|
| `F_bridge` − `A_capped` | 107.402 | 0.000 to 193.841 | -134.060 to 447.542 | 4 / 3 / 13 |
| `F_escape` − `A_capped` | 0.000 | -30.938 to 9.972 | -479.769 to 184.771 | 7 / 8 / 5 |
| `F_escape` − `F_bridge` | -97.650 | -286.074 to 0.000 | -447.542 to 1.639 | 11 / 8 / 1 |
| `G2_meta` − `F_escape` | 0.000 | -5.364 to 0.000 | -274.021 to 43.261 | 6 / 13 / 1 |
| `G2_meta` − `G2_frozen_meta` | 0.000 | 0.000 to 0.000 | -16.540 to 42.987 | 4 / 14 / 2 |

The aggregate `F_escape` saving relative to `A_capped` coexists with a zero median paired transfer-cost difference and substantial variation across seeds. Exact transfer coverage rises by one task on two seeds, falls by one on one seed and is unchanged on 17. Cumulative learning cost increases on every seed (median paired increase 21,353.540 million U; interquartile range 18,403.926–24,362.606 million U). For the final G2 comparison, the median and both quartiles of paired transfer-cost differences are zero; the median paired learning-cost difference is +0.163 million U (interquartile range −45.097 to +66.338 million U). These descriptions are computed from the archived `paper/per_seed.csv` using seed-matched differences; they are not confidence intervals, equivalence tests or estimates on an independent confirmatory population. In particular, comparisons sharing a baseline or a seed should not be treated as independent.

## 4. Contextual object memory and verification cost

In `A.3`, object-memory diagnostics separate retained library entries from directly visible productions (bounded to at most two macros) while preserving executable dependency closures, gating activation on positive empirical evidence and admission on validation U, with abstention allowed.

**Table 3.** `A.3` costs across six width-4 tasks per seed (6/6 observational consistency in all modes; $\mathrm{Net}\,U = U_{\mathrm{none}} - U_{\mathrm{contextual}} - D - G$, where $D$ is discovery cost and $G$ is empirical admission guard cost).

| Seed | No memory U | Global U | Contextual U | Overhead vs. none | $D$ (U) | $G$ (U) | Net U |
|---|---:|---:|---:|---:|---:|---:|---:|
| 60332 | 485,838,678 | 619,306,256 | 486,064,716 | +0.0465% | 28,275,915 | 325,092,967 | −353,594,920 |
| 60336 | 282,170,702 | 407,962,091 | 282,475,070 | +0.1079% | 29,047,205 | 304,481,187 | −333,832,760 |
| 60348 | 543,316,970 | 706,189,309 | 543,574,340 | +0.0474% | 31,167,202 | 272,318,079 | −303,742,651 |

Zero macros activate across the 18 evaluation tasks, keeping runtime overhead below 0.11% versus +27.47% to +44.58% for global exposure (27.47%, 44.58% and 29.98% on the three seeds, respectively). Yet the validation guard spends 901,892,233 U across the three seeds and even rejects a previously helpful unary macro on seed `60332` due to negative validation evidence. Abstention limits the measured recurring overhead but does not amortize acquisition cost at the tested six-task horizon (**Gate 2-Obj: unsatisfied**). The three-seed diagnostic cannot establish a general limit on the value of object abstractions.

## 5. Second-order evaluation with a frozen-mechanism control

### 5.1 Assay mechanics and pre-population checks

`real_v1` composes candidate and reference mechanisms without silently inlining `mabs_k` calls, sharing initial `dev`/`val` observations only when object components, invoked definitions, and activation context match. On evolved snapshot `F_escape/60332/G20`, the shared-reference diagnostic closes in 603,551,772 U (96,094,246 U shared reference, saving 96,080,818 U of duplicate initial evaluation vs. separate runs), while a directed `mabs_0` check closes in 616,301,945 U; both end in a bridge tie. On the ancestor snapshot, the shared reference can hit the 190 million U cap before inner search starts, motivating the zero-`dev`-coverage guard in production.

### 5.2 Population outcomes and micro-assay autopsy

Both `G2_meta` and `G2_frozen_meta` complete all 20 campaigns (400 transitions per arm) with zero commit failures and zero frozen-arm meta mutations. Both reach 86/120 transfer tasks solved, with aggregate transfer U of 9,317,733,685 U (`G2_meta`, −7.09% vs. `F_escape`) and 9,283,055,484 U (`G2_frozen_meta`, −0.37% relative to `G2_meta`). Paired across seeds, `G2_meta` minus `G2_frozen_meta` transfer cost is lower/equal/higher on 4/14/2 seeds (median difference 0 U) and coverage is higher/equal/lower on 1/18/1 seed. Active learning U exceeds frozen learning U by 13,456,843,538 U. The arms also differ in meta mutation depth, meta-library acquisition and evaluation work (Section 2.1). Consequently, this is a comparison of intervention packages, not an isolated ablation of any one component. Because no second-order mechanism is acquired, population differences cannot be attributed to an acquired mechanism. Equal aggregate coverage does not establish statistical equivalence.

**Table 4.** Real-assay (`real_v1`) outcomes across the `G2_meta` population (924 outer records; 229,787,387,544 U total assay work, or 16.00% of `G2_meta` learning U).

| Metric | Count / Value |
|---|---:|
| Skipped (`inactive_library_slot`) | 392 |
| Started paired assays | 532 |
| Complete, positive-coverage assays (`informative`) | 526 |
| Incomplete assays (bridge cap hit in both branches) | 6 |
| Strict bridge gains among complete assays | 0 |
| Identical final object AST and bridge result (complete) | 526 |
| Actual second-order promotions (`G2_meta`) | 0 |
| Started pairs with differing inner learning U (cand $<$ / $=$ / $>$ ref) | 329 (61 / 203 / 268) |

**Table 5.** Object candidates evaluated per branch across the 526 complete `real_v1` assays.

| Reference object evals | Candidate object evals | Complete pairs |
|---:|---:|---:|
| 0 | 0 | 412 (78.33%) |
| 0 | 1 | 6 |
| 1 | 0 | 2 |
| 1 | 1 | 106 |

Every one of the 1,064 started inner branches exhausts its 20-expansion meta-search cap without hitting learning-U denial, yet 78.33% of complete assays evaluate zero object candidates in either branch and none evaluates more than one. Across started pairs, candidate inner learning U exceeds reference inner learning U by 1,458,322,635 U in aggregate.

In outer search, all 1,431 `active_meta_only_syntax` filter events pass the filter, 532 reach real evaluation (spanning 7 distinct evaluated meta representations across the population), all 3,016 `joint_syntax` events are rejected by `hindsight`, and 875 `library_only_syntax` events include the 392 skipped assays. Meanwhile, `meta_stitch_mode = 'mabs_real_v1'` runs across 301 non-null `G2_meta` transitions, returning `no_candidate` in 233 and `u_budget:library_rollback` in 68, with **zero** `mabs_k` proposed or admitted.

### 5.3 Causal transplant status and bank-support constraint

Because **zero** seeds acquire an eligible second-order mechanism (0/20 vs. $\ge 3$ required), no $2\times 2$ transplant (`AA/EA/AE/EE`) is executed; the transplant criterion is **not evaluable** by construction, not measured as zero causal effect.

Additionally, a preflight check (`check_transplant_disjointness.py`) over the width-3, depth-3 modular catalogue (40 distinct truth tables at $w=3$; 160 at $w=4$) shows that all 20/20 seeds exhaust the 40 width-3 truth tables when requiring strong semantic disjunction from the entire 20-generation scheduled calendar (while width-4 bridge banks remain provisionable). Resolving this requires an explicit protocol amendment—not a silent weakening of disjunction—before any future strong-disjunction width-3 transplant.

## 6. Verification, decision criteria, and limitations

### 6.1 Regression, cold audits, and release checks

The archived Phase C certificate binds 31 source files, 90 test/script files, the 10-step verification sequence, and Python `3.13.5`, passing 179/179 tests plus bit-exact one-generation historical parity (`F_bridge`: 6,257,793,564 U; `F_escape`: 6,257,793,605 U) over an acyclic 27-module, 107-edge internal graph. Cold audits on preselected seeds `60332`, `60341`, and `60351` pass 6/6 across both `G2` arms (1,631,784 semantic checks and 2,855 cost identities). Release assembly verified checksum manifests, reconstructed six-arm aggregates from the 120 summaries, and matched the read-only inner-outcome reaggregation from raw archives; full access reanalysis was not completed within the packaging window, and archived access/sensitivity outputs were verified by hash.

**Table 6.** Summary of precommitted gate decisions.

| Gate / Criterion | Requirement | Observed | Verdict |
|---|---|---|---|
| `Gate 1` (`F_escape`) | $\ge 83/120$; U $\le 11{,}239{,}388{,}593$; audit pass | 85/120; 10,028,741,528 U; all checks pass | **GO** |
| `Gate 2-Obj` (`A.3`) | Positive net object-memory amortization | Negative net U in 3/3 seeds | **Not satisfied** |
| `Gate 2-Meta` (1. Transfer) | $\ge 83/120$; U $\le 11{,}239{,}388{,}593$ | 86/120; 9,317,733,685 U | **Pass** |
| `Gate 2-Meta` (2. Acquisition) | $\ge 3$ seeds with real `real_v1` promotions | 0/20 seeds | **Fail** |
| `Gate 2-Meta` (3. Transplant) | Completed causal transplant with strict gain | No eligible acquired mechanism | **Not evaluable** |
| `Gate 2-Meta` (4. Integrity) | 0 commit/freeze violations; 6/6 cold audits | 0 violations; 6/6 cold audits pass | **Pass** |

Overall verdict: **`Gate 2-Meta = NO-GO`.** The $M_0 \to M_3$ chain experiment is not opened.

### 6.2 Interpretation and limitations

The failure of `G2_meta` to acquire second-order mechanisms under this protocol points to a concrete sensitivity and search-access bottleneck: inner meta-search saturates at 20 expansions while leaving 78.33% of complete assays with zero object evaluations on either side, and `meta_stitch` yields zero admissions. However, this does **not** prove a general impossibility of RSI, a formal expressivity bound on the six-slot representation, or universal optimality of the frozen mechanism.

Key limitations include: (i) 20 diagnostic seeds reused across iterative design, without independent third-party replication yet; (ii) non-independent tasks, generations, and assay branches sharing snapshots or seeds; (iii) low held correctness (7–8/120) versus higher transfer correctness (84–86/120) reflecting distinct banks rather than general accuracy; (iv) fixed logical tariff $U$ as a proxy for effort rather than physical compute; (v) unexecuted external transplants due to zero acquisitions and width-3 support exhaustion; and (vi) human-directed engineering with AI assistance (**GPT-6.2**, **Gemini Carbon**, and **Gemini Neon**) outside the runtime loop. The targeted counterfactual replays, the population comparison and the inner assays all serve diagnostic purposes. No inferential p-values, formal equivalence bounds or confirmatory generalization claims are reported. The effective unit for population comparisons is the seed, rather than the individual task or inner assay. The archive and regression checks support reproducibility of the implementation, not independent replication or correctness of every scientific inference. In particular, cap saturation and identical endpoints are observed together; the present data do not establish that relaxing the inner expansion cap would yield successful acquisition. A fixed endpoint criterion also cannot recognize reduced learning cost when the final resolver is identical. Testing altered assay designs or richer domains is future work.

## 7. Related work

**Library learning and algorithm discovery.** DreamCoder [1] jointly learns program abstractions and a neural search policy through iterative program synthesis. Stitch [2] uses corpus-guided top-down synthesis to extract reusable library functions. AutoML-Zero [5] evolves learning algorithms expressed as programs constructed from elementary mathematical operations. These studies motivate learning representations and search procedures rather than merely selecting solutions from a fixed set. Our object-memory diagnostics address a narrower question: whether the measured cost of discovering, validating and activating an abstraction is recovered over a short execution horizon. They do not constitute a benchmark comparison with these systems.

**Self-modification and improvement of the improver.** Gödel machines [3] provide a theoretical framework for proof-guided self-rewrites, substantially broader than the mutable components and fixed admission logic studied here. Self-Taught Optimizer (STOP) [6] recursively optimizes a language-model-driven program that improves other programs while keeping the underlying language model fixed. It is a direct precedent for distinguishing a solver from an improver. The Darwin Gödel Machine [7] uses foundation-model-guided code modification and an archive of agents to improve coding performance through empirical evaluation. Hyperagents [8] explicitly make the task agent and its modification mechanism parts of an editable program, reporting empirical improvements to the mechanism across multiple domains. AlphaEvolve [4] uses LLM-guided evolutionary code search for scientific and algorithmic discovery; its optimization of target algorithms is related but is not the same experimental claim as demonstrating a causal improvement in the improver itself.

**Position of the present study.** The distinction between task performance and improvement of the learning mechanism is established in prior work, particularly STOP and Hyperagents. We do not claim conceptual priority, comparable domain breadth, or better performance. The contribution here is a small, deterministic symbolic testbed with explicit logical accounting and candidate-level traces, used to document where an attempted second-order evaluation failed. Its fixed verifier and constrained representation deliberately limit the scope of self-modification. The null result concerns this implementation and protocol; differences in domains, budgets, evaluation criteria and runtime models prevent direct quantitative comparison with the cited systems. This is a focused contextual review rather than a systematic survey.

## 8. Conclusion

In this resource-bounded Boolean synthesis study, changing the evaluation route and ranking improved aggregate transfer cost at a higher cumulative learning cost. Contextual abstention limited the recurring overhead of unused object abstractions but did not recover their discovery and validation costs over the measured horizon. The real second-order assay produced no acquired mechanism in 20 diagnostic seeds, leaving external causal attribution untested. The observed concentration of identical endpoints and limited inner exploration identifies a specific limitation of the tested evaluation protocol, not a bound on the possibility of recursive self-improvement. A subsequent experiment would need a more discriminating, budget-matched learning assay, disjoint experience for causal evaluation, and independent confirmatory seeds before claiming metacognitive improvement. The present contribution is an auditable account of these outcomes and their limitations.

## 9. Reproducibility, package layout, and disclosures

The prepared release package separates the light repository archive (`RSI_R_3_0_Core_GitHub_v22_PUBLICACION.zip`) from checksum-verified raw campaign archives (`G2`, `Gate 1` capped, and `AH`), excluding pilot and confirmatory seeds. Key reports (`INFORME_V22_G2_INTEGRACION.md`, `PROTOCOL_V22_FASE_B_CERRADO.md`, `PROTOCOL_V22_G2_META.md`, `INFORME_V22_DIAGNOSTICO.md`, `INFORME_G2_A3.md`, `INFORME_F_ESCAPE.md`, `INFORME_F_BRIDGE_COMPLETO.md`), logs under `logs/V22_integration/`, `paper/per_seed.csv`, `paper/aggregate.json`, `REPRODUCIBILITY.md`, and `SCIENTIFIC_SCOPE_AND_LIMITS.md` are included alongside their SHA-256 manifests. This manuscript revision is included in the prepared repository package; archived experimental files and their historical manifests are unchanged.

**Code and data availability.** The public repository has been created at [felimanzano-research/RSI-R-3.0-Core](https://github.com/felimanzano-research/RSI-R-3.0-Core). The intended archival release is [`v22-boolean-cycle`](https://github.com/felimanzano-research/RSI-R-3.0-Core/releases/tag/v22-boolean-cycle) (publication pending). The final submission should verify this tagged release and record the commit SHA. Raw campaign archives and their SHA-256 manifest are prepared for attachment to the same release.

**Open licensing.** The repository has been initialized with [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0). The proposed license for this manuscript, original scientific documentation and original research data is [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/), subject to the author's final approval and verification of release rights. Third-party material remains subject to its applicable license. The package includes the Apache-2.0 license and a scope notice; the proposed CC BY 4.0 grant is not effective until confirmed by the author. The manuscript license must also be selected during arXiv submission.

**AI-use disclosure (for author verification):** Experimental engineering, analysis workflows, and manuscript drafting were assisted by **GPT-6.2**, **Gemini Carbon**, and **Gemini Neon** under human direction. The evaluated runtime is strictly the symbolic `RSI-R-3.0-Core` codebase, with no runtime language model. All claims, authorship, funding, competing interests, and release rights must be verified by the human author(s) prior to submission; no AI system is an author.

### References

[1] Ellis, K., et al. (2021). *DreamCoder: Bootstrapping Inductive Program Synthesis with Wake-Sleep Library Learning*. PLDI, 835–850. [DOI:10.1145/3453483.3454080](https://doi.org/10.1145/3453483.3454080).

[2] Bowers, M., et al. (2023). *Top-Down Synthesis for Library Learning*. POPL. [arXiv:2211.16605](https://arxiv.org/abs/2211.16605); [DOI:10.1145/3571234](https://doi.org/10.1145/3571234).

[3] Schmidhuber, J. (2003; revised 2006). *Goedel Machines: Self-Referential Universal Problem Solvers Making Provably Optimal Self-Improvements*. [arXiv:cs/0309048](https://arxiv.org/abs/cs/0309048).

[4] Novikov, A., et al. (2025). *AlphaEvolve: A coding agent for scientific and algorithmic discovery*. [arXiv:2506.13131](https://arxiv.org/abs/2506.13131).

[5] Real, E., Liang, C., So, D. R., & Le, Q. V. (2020). *AutoML-Zero: Evolving Machine Learning Algorithms From Scratch*. Proceedings of the 37th International Conference on Machine Learning, PMLR 119, 8007–8019. [Proceedings](https://proceedings.mlr.press/v119/real20a.html); [arXiv:2003.03384](https://arxiv.org/abs/2003.03384).

[6] Zelikman, E., Lorch, E., Mackey, L., & Kalai, A. T. (2023; COLM 2024). *Self-Taught Optimizer (STOP): Recursively Self-Improving Code Generation*. [arXiv:2310.02304](https://arxiv.org/abs/2310.02304); [COLM proceedings](https://proceedings.colm.cc/paper_files/paper/2024/hash/52eb24c316c78cc144dfa54f1f4bb4ec-Abstract-Conference.html).

[7] Zhang, J., Hu, S., Lu, C., Lange, R., & Clune, J. (2025). *Darwin Gödel Machine: Open-Ended Evolution of Self-Improving Agents*. [arXiv:2505.22954](https://arxiv.org/abs/2505.22954).

[8] Zhang, J., Zhao, B., Yang, W., Foerster, J., Clune, J., Jiang, M., Devlin, S., & Shavrina, T. (2026). *Hyperagents*. [arXiv:2603.19461](https://arxiv.org/abs/2603.19461).