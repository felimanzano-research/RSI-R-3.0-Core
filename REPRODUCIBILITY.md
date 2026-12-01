# Reproducibility and audit guide

## 1. Scope and environment

The release separates archival verification, record-level analysis, cold audit and fresh learning. A hash proves byte identity, not scientific validity. A cold audit is not necessarily a full trajectory replay. All new population executions, if explicitly chosen by a replicator, must use only diagnostic seeds 60332–60351. No pilot or confirmatory data is supplied. The paper's historical records are frozen; do not overwrite them with fresh runs.

The archived Phase C certificate records Python **3.13.5**, Linux-oriented paths and standard-library-only runtime modules. Use Python 3.13.5 for the strict certificate identity check, with assertions enabled (`python3 -B`, not `-O`), and SQLite support from the standard library. The U tariff is `F0-events-v3`, weights `(576, 373, 635)`; see `U_ABSTRACT_MANIFEST.json` and `results/calibration_v4/calibration.json`. Physical timing is not part of logical equality. No GPU or LLM service is required. Other Python versions can inspect archives, but the launcher requires a newly generated Phase C certificate for its own interpreter version and exact source/test identities. Cross-platform equivalence is not asserted beyond recorded checks.

## 2. Verify the light repository

```sh
sha256sum -c SHA256SUMS_REPO.txt
python3 -B tools/verify_release.py
```

The light manifest intentionally does not include moved primary `campaign.json.gz` files. It contains original evidence, every campaign summary present in V22, and newly generated publication documents. The verifier checks the 31 source paths, 90 test/script paths and ten successful log digests bound by the archived certificate, along with the table and gate invariants. It reads no hidden labels to select policies and runs no campaign. It checks hashes for the certificate rather than asserting that a local Python interpreter was used in the original runs.

## 3. Restore raw campaign assets (for full verification)

Download/copy the three supplied ZIPs, use the SHA-256 values in `release/assets.json` or `SHA256SUMS_V22_RELEASE_ASSETS.txt` (the latter distributed alongside the downloads), and check them **before** extraction. The intended download page is [v22-boolean-cycle](https://github.com/felimanzano-research/RSI-R-3.0-Core/releases/tag/v22-boolean-cycle); confirm that the Release has been published before relying on this link.

From the repository root, with the three assets in a separate directory `../assets`:

```sh
# Restore only missing primary campaign files and matching copies of summaries.
# If unzip prompts because an identical summary or manifest is already present,
# retain the repository copy (-n).
unzip -n ../assets/RSI_R_3_0_Core_G2_campaigns_data.zip -d .
unzip -n ../assets/RSI_R_3_0_Core_Gate1_campaigns_data.zip -d .
sha256sum -c release/SHA256SUMS_G2_campaigns.txt
sha256sum -c release/SHA256SUMS_Gate1_campaigns.txt
sha256sum -c SHA256SUMS_G2_V22_INTEGRATION.txt

# The third archive contains the previous AH source tree. Do not overlay it.
mkdir -p ../AH_archive
unzip -n ../assets/RSI_R_3_0_Core_Fase_1_AH_20x20_COMPLETO.zip -d ../AH_archive
(cd ../AH_archive && sha256sum -c SHA256SUMS.txt)
python3 -B tools/verify_release.py --full --ah-root ../AH_archive
```

The original V22 manifest has 624 entries, and the standalone AH manifest has 344. These were checked at assembly. The latter preserves 20 uncapped A and 20 uncapped H campaigns; only the 38 selected by `results_F_capped/reused_controls.json` enter the capped comparison. H/60342 and H/60349 come instead from `results_F_capped/H_capped`. Reuse hashes, metering digests, and learning costs are verified; the original AH source tree is supplied for provenance. A complete fresh historical AH replay may require earlier Phase 0 baseline files not included in this closure; see `README_AH.md` in that archive. The already-metered AH archives needed to reconstruct the paper are supplied.

`tools/verify_release.py --full` checks both asset manifests, the 624 original V22 paths, the 344 AH paths, every selected campaign's compressed SHA, and the six-arm aggregates rebuilt from summaries. It does not parse every transition or repeat semantic audits. The companion CSV has 120 selected records; the 122 primary raw files include two superseded historical H runs. Auxiliary test fixtures are not counted as primary campaigns.

## 4. Rebuild the G2 population analyses from raw records

Use a separate output directory. The supplied scripts are the original postprocessors, with no alterations in this release. The final-analysis script waits for missing campaigns, so first complete the raw restoration and verification.

```sh
mkdir -p scratch_analysis
python3 -B postprocessing_G2/status_G2_meta.py
python3 -B postprocessing_G2/run_final_analysis.py --workers 2 --out scratch_analysis/population.json
python3 -B postprocessing_G2/analyze_inner_outcomes.py --out scratch_analysis/inner_outcomes.json
python3 -B postprocessing_G2/analyze_access_G2.py --out scratch_analysis/access.json
python3 -B postprocessing_G2/analyze_assay_sensitivity.py --out scratch_analysis/sensitivity.json
python3 -B postprocessing_G2/summarize_G2_meta.py --out scratch_analysis/gate_partial.json
```

Compare the substantive fields with `logs/V22_integration/population_full.json`, `inner_outcomes.json`, `access_full.json`, and `sensitivity_full.json`. The population aggregation is not the final cold-audit verdict; `gate2_meta_final.json` is the authoritative archived final decision, and the `gate` member of `population_full.json` is the pre-audit state. `gate2_meta_partial.json` is not present in the frozen archive; `population_partial.json` and `sensitivity_partial.json` are retained as intermediate records. All final analysis sources have hashes in `logs/V22_integration/postprocessing_final_sources.json`.

The bank support diagnosis is in `logs/V22_integration/transplant_bank_support.json`; the associated archival script is `logs/V22_integration/check_transplant_disjointness.py`. The `postprocessing_G2/transplant_G2_meta.py` entry point returns `NO_ACQUIRED_MECHANISM` when there is no eligible acquisition; a refusal is not an observed causal zero. The A.2 surrogate transplant diagnostics are distinct from the final unexecuted acquired-mechanism transplant.

## 5. Repeat cold audit (not learning)

After raw restoration, audit all six originally selected campaigns. The exact archived invocation interface is:

```sh
mkdir -p scratch_audit
for arm in G2_meta G2_frozen_meta; do
  for seed in 60332 60341 60351; do
    python3 -B diagnostics/audit_capped.py \
      "results_G2_meta/$arm/$seed/campaign.json.gz" \
      > "scratch_audit/cold_${arm}_${seed}.json" \
      2> "scratch_audit/cold_${arm}_${seed}.err" || exit 1
  done
done
```

Expected archival totals: six passes, 1,631,784 semantic checks, 2,855 cost identities, zero hard commit failures. Compare substantive audit fields with the six `cold_*.json` records and `*.exit` files. Running the audit may take substantial CPU time. The assembly checked archival records and hashes, not a fresh run of these audits. Gate 1 cold-audit evidence is preserved in `logs/escape_population/` and `analysis_F_escape/gate1_verdict.json` (three passes).

## 6. Repeat Phase C in a disposable copy

Phase C intentionally writes logs and a new certificate; historical tests can also overwrite diagnostic evidence paths. Copy the fully restored repository to a scratch directory first, preserving the release tree. Use Python 3.13.5 if possible:

```sh
python3 -B diagnostics/validate_G2_phaseC.py
```

This runs the exact ten commands sequentially, fails closed, and binds the certificate to the source/test hashes and Python version. The archived suite is 122+8+11+5+10+7+7+9=179 tests, followed by two exact historical first-generation checks. See `logs/V22_integration/phaseC/status.json` and `phaseC_pass.json`; the latter hashes the ordered logs. Expected digests for the two historical replays:

| Variant | U | Logical and semantic digest |
|---|---:|---|
| F_bridge | 6,257,793,564 | `3d5ed07acf13a15e9f29939fc93cf664f95b846723d312f6943704827789a970` |
| F_escape | 6,257,793,605 | `e5800bcb925781ace2824c2717e7dc2914e4e4cbd879bf457694025386686c0c` |

Do not compare physical timing hashes of newly produced logs against the original historical certificate. The preserved published certificate verifies the original logs only. All the source and test paths covered by the certificate remain unchanged in this release; publication scripts are located outside the certified diagnostic and runtime trees.

## 7. Optional fresh population reproduction

This is not required for manuscript verification and was not performed during release preparation. Only in a scratch copy after successful Phase C and with a **new output directory**:

```sh
python3 -u -B run_capped_population.py \
  --out scratch_G2_reproduction --variants G2_meta G2_frozen_meta \
  --seeds $(seq 60332 60351) --allow-partial-development --workers 4
```

Use the explicit `--population scratch_G2_reproduction` argument on the G2 postprocessors. For short execution slices, use `--max-generations-per-job 4` with the same configuration, seed subsets and output directory. Reinvoke until all requested campaigns are complete; the runner uses SQLite generation checkpoints and does not add U for persistence. The launcher checks the Phase C certificate before population. Do not bypass the certificate or reinterpret failed tests as acceptable. No raw-data release should contain campaigns generated from reserved seeds.

## 8. Provenance and path hygiene

The source, logs, patches and reports were kept byte-exact. Some archival traceback and patch headers refer to generic `/mnt/data/...` work directories. `provenance/F_escape/autopsia_bridge.py` is an archival laboratory script with absolute path literals; it needs local root/output adaptation to rerun, not silent edits to the certified or archived original. The original autopsy JSON and its verification fixture are already included. The main G2 pipeline and the new verification script use repository-relative paths. Do not run archival scripts indiscriminately: some create files, run costly diagnostics or expect an earlier source tree. New publication files and their own manifest are the only additions; no experimental record has been sanitized or edited. Privacy/rights review of the final public upload remains the author's responsibility.

### Release assembly readback

The restored release was tested in a separate directory: both primary-data manifests, all 624 original V22 entries, all 344 AH entries, the 120 selected summary records, and the 38 historical reuse links passed. The original `analyze_inner_outcomes.py` was executed on the restored campaign data and its JSON result exactly matched the archived `inner_outcomes.json`; the regenerated result is in `release/inner_outcomes_reaggregated.json`. A complete rerun of the access analysis exceeded the execution-call window; its original file and hash are preserved and checked, not represented as a new independent analysis. The sensitivity analysis was not rerun. No fresh learning, Phase C execution or cold audit was performed during release assembly. See `release/assembly_verification.json`.
