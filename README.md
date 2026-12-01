# RSI-R-3.0-Core — Boolean study (V22)

**Research archive · 1 December 2026 · diagnostic results only**

This repository documents a bounded experiment in symbolic program synthesis and the evaluation of second-order learning mechanisms. It is the closed Boolean width-3/4 study, not a demonstration of general recursive self-improvement (RSI).

Start with the [preprint](paper/preprint_rsi_r_3_0_core.md), [reproduction guide](REPRODUCIBILITY.md), and [scientific scope](SCIENTIFIC_SCOPE_AND_LIMITS.md). Historical laboratory reports and protocols are retained in Spanish to preserve their original meaning and evidence; the public-facing manuscript and guides are in English.

## Results in one table

| Configuration | Transfer solved /120 | Transfer U | Learning U |
|---|---:|---:|---:|
| A_capped | 84 | 10,704,179,613 | 1,001,859,813,577 |
| H_capped | 85 | 13,262,447,963 | 1,304,487,894,158 |
| F_bridge | 86 | 13,103,704,104 | 1,372,269,348,656 |
| F_escape | 85 | 10,028,741,528 | 1,435,986,290,186 |
| G2_meta | 86 | 9,317,733,685 | 1,435,793,395,981 |
| G2_frozen_meta | 86 | 9,283,055,484 | 1,422,336,552,443 |

* **Gate 1: GO.** F_escape resolves the diagnostic inversion of aggregate transfer cost at a higher learning cost.
* **Gate 2-Obj: not satisfied.** Abstention is operationally inexpensive; no positive net object-macro amortization in the three A.3 diagnostics.
* **Gate 2-Meta: NO-GO.** No acquired second-order mechanism in 20 active campaigns. All 526 complete real-assays tie in their final object policy and bridge outcome. External acquired-mechanism transplant: not evaluable, no eligible mechanism. The chain experiment was not opened.

The 40 G2 campaigns contain 800 scheduled transitions, including null transitions. The archived full validation contains 179/179 unit/diagnostic tests plus two exact historical replays and six passing cold audits. No new campaign was run during preparation of this release.

## Quick verification (no learning required)

Python 3 standard library; from repository root:

```sh
sha256sum -c SHA256SUMS_REPO.txt
python3 -B tools/verify_release.py
```

This verifies the files distributed in the light repository, the historical Phase C source/test and log identities, and the published aggregate/decision records. It does not rerun tests, cold audits, or learning. To check all raw archives and reconstruct all six arms, obtain the three data assets listed in [release/assets.json](release/assets.json) and follow [REPRODUCIBILITY.md](REPRODUCIBILITY.md).

## Structure

```
paper/                         manuscript, exact per-seed CSV and aggregates
rsi_r_2/                       typed symbolic implementation and historical tests
checkpoint_manager.py          SQLite transactional generation checkpoints
run_capped_population.py       capped diagnostic campaign runner
run_metered_population.py      archived metering runner
logs/V22_integration/           final G2 records, Phase C certificate, cold audits
logs/                          earlier experimental/engineering records
postprocessing_G2/              read-only campaign analysis (outputs to chosen paths)
diagnostics/                   validators, replay tests and diagnostic utilities
analysis_F*/                    Gate 1 aggregate and per-seed evidence
results*/                       individual summaries, calibration and reference fixtures
provenance/                     earlier code and autopsy evidence
release/                        data asset inventory and per-asset checksums
tools/                          publication-only verification, outside certified runtime
SHA256SUMS_REPO.txt              manifest of this exact light repository
SHA256SUMS_G2_V22_INTEGRATION.txt original final-laboratory manifest (requires raw assets)
```

All original V22 files are retained byte-for-byte; 82 primary campaign gzip files are provided separately (40 G2, 42 newly capped Gate 1). The third data asset is the original AH archive with its own code tree and 40 uncapped control campaigns. Of those, 38 are reused and two are superseded by capped H campaigns. Never overlay the old AH code on V22. In total 120 selected arm-by-seed results enter the paper; 122 raw primary archives are available including two superseded records. No pilot or confirmatory campaign is distributed.

The original historical manifests remain historical: verify them only against their associated versions. The current light manifest and per-asset manifests are the publication checksums. After restoring the two campaign assets, all 624 original V22 entries can be verified again.

## Publication metadata

Author: Feliciano Manzano Casas (independent researcher). Correspondence: felimanzano.research@gmail.com.

Repository: [https://github.com/felimanzano-research/RSI-R-3.0-Core](https://github.com/felimanzano-research/RSI-R-3.0-Core). Intended release tag: `v22-boolean-cycle`; [release page](https://github.com/felimanzano-research/RSI-R-3.0-Core/releases/tag/v22-boolean-cycle) (pending publication at assembly). The manuscript included here is V07 (publication metadata only; experimental cut V22). See [LICENSE](LICENSE), [LICENSING.md](LICENSING.md), [CITATION.cff](CITATION.cff) and [PUBLICATION_CHECKLIST.md](PUBLICATION_CHECKLIST.md). The archived symbolic runtime does not call an LLM; AI assistance in experimental engineering and drafting is disclosed in the manuscript for author verification. No DOI or publication commit SHA is claimed yet.
