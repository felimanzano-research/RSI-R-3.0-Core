# Publication checklist — V22 Boolean study

Repository created and publicly visible with Apache-2.0: https://github.com/felimanzano-research/RSI-R-3.0-Core. Intended release: `v22-boolean-cycle`. Manuscript V07 includes confirmed author and affiliation and the repository URL. No release or commit identifier for the research archive is claimed yet.

## Completed by package assembly

- Original V22 manifest (624 entries) and AH manifest (344 entries) verified.
- Required reports, closed protocols, final JSONs, partial evidence where present, logs, six cold audits, certificate, source and test trees, postprocessors, available patches and historical manifests preserved.
- Exact six-arm per-seed table generated from 120 selected summaries, checking the archived aggregate values; 38 historical reuse links verified.
- Data split into G2 (40 raw campaigns), Gate 1 capped (42 raw campaigns), and original AH (40 raw campaigns, including two superseded H records); each has a checksum manifest. No pilot or confirmatory campaign is included.
- New light-repository manifest and verification utility added, without modifying original runtime/test bytes. No new learning run, fresh full regression or cold audit during assembly.

## Before uploading the public package

- [x] Author, correspondence and independent researcher status entered in the manuscript.
- [x] Repository name and URL entered; Apache-2.0 software license included.
- [ ] Confirm licensing of manuscript, scientific documentation and data (CC BY 4.0 proposed), rights to publish all archived materials, privacy, funding and competing interests; see LICENSING.md.
- [ ] Review original historical paths and notes. Generic laboratory paths are retained for integrity. No independent review of all privacy/rights issues is asserted.
- [ ] Select the manuscript license at arXiv submission and complete editorial checks.
- [ ] Clone the existing repository; copy the **contents** of the light tree into the clone, including dotfiles. Keep `.git` intact. The supplied `.gitattributes` prevents Git from normalizing archived bytes. Do not include raw ZIP assets in the source commit.
- [ ] Verify `python -B tools/verify_release.py` (or `python3 -B` on Linux), commit and push to `main`. If editing public metadata, regenerate ONLY the publication manifest with `python -B tools/build_repo_manifest.py`, then verify again.
- [ ] Create Release `v22-boolean-cycle` from the verified commit. Attach the three data ZIPs and `SHA256SUMS_V22_RELEASE_ASSETS.txt`. Copy release notes from RELEASE_NOTES.md. Confirm hashes of the uploaded assets, and verify that the tag resolves to the intended commit. Record the commit SHA externally for citation; do not make a circular self-referential commit hash in the tagged file.
- [ ] Confirm availability of the repository, tagged release and data links before submitting the paper; update submission metadata if necessary. Optional Zenodo DOI only after real deposit.

No new campaigns, fresh full regression or cold audit were run for this metadata update.
