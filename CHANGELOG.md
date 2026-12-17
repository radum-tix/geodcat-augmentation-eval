# Changelog

All notable changes to this repository. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versioning is
[semantic](https://semver.org/spec/v2.0.0.html), where a MAJOR bump
means **previously reported numbers are not comparable**.

Each released version is archived on Zenodo under concept DOI
[10.5281/zenodo.20598936](https://doi.org/10.5281/zenodo.20598936).
Cite the version DOI of the release that produced a number you report,
not the concept DOI.

The v1.x entries were reconstructed from git tags and per-release
diffs.

---

## [2.0.0] — 2026-12-17

**E1 numbers from v1.x are not comparable with this version.** v1.x
reported one pooled `ai_ready / real` row, 50/50, which was
data.europa.eu alone. This version reports five real sources
separately, with rates from 0.000 to 1.000, and excludes two records
that cannot be measured.

### Added
- Four real sources: **AgrospAI** (9 records), **AD4GD** (40),
  **CEADS** (12) and **SAGE** (50 of 244 offered). The corpus goes from
  60 records to **171**, and the manifest gains a `source` column.
- E1 validates the client input as well as the augmented output, and
  reports per source: `e1_violation_taxonomy_by_source.csv`,
  `e1_warning_taxonomy_by_source.csv` and
  `e1_violation_delta_by_source.csv`.
- A corpus-hygiene test: no committed file may carry a credential.
- Per-run provenance records under `eval/results/provenance/` (command,
  commit, environment, input and output hashes), checked by
  `python -m eval.provenance --verify`.
- A declared environment: `.python-version`, `pyproject.toml` and
  `requirements.lock`.
- `make verify`: six gates, one of which re-runs E1 to E3 and
  byte-compares the output with the committed tables
  (`eval/check_regeneration.py`). `.github/workflows/verify.yml` runs
  the same gates.
- A data dictionary for the manifest and every results CSV, with a JSON
  Schema for each table a runner in this repository writes.
- Deposit metadata generated from `CITATION.cff` and the manifest:
  `.zenodo.json`, `codemeta.json` and `ro-crate-metadata.json`.
  `make deposit` builds separate corpus and results archives.
- `DECISIONS.md`, `REPRODUCIBILITY.md`, `FAIR-ASSESSMENT.md`,
  `DEPOSIT.md` and this file.

### Changed
- **Conformance is reported per source and never pooled.**
- **E1 denominator.** Two records (one CEADS, one SAGE) expand to no
  RDF and are reported as excluded rather than scored;
  `e1_conformance.csv` gains `n_excluded_unmeasurable`.
- **Licensing is stated per artefact.** `Apache-2.0` for code,
  `CC-BY-4.0` for our own data contributions, `CC0-1.0` for the corpus
  manifest, and no licence asserted over the harvested records.
  v1.x said the whole corpus was CC-BY-4.0.
- `NOTICE` records the redistribution position per source and the
  maize worked example's `CC-BY-NC-4.0` upstream.
- `CITATION.cff` describes this version (171 records, six sources),
  credits Raul Palma, Daniel Parkhanovich and Mateusz Świercz as
  creators, and carries the paper's current title.
- Documentation refers to results by experiment (E1 to E4).
  `REPRODUCIBILITY.md` maps them to the paper's tables.

### Fixed
- `augment_ai_ready` dropped `@graph` nodes that the dataset referenced
  by `@id` rather than inlining. No v1.x number is affected, because
  every v1.x record inlines.
- E1's triage columns were not byte-stable between runs. No reported
  number changed.
- The v1.x metadata said "60 records" and "four CI gates", and gave
  the repository's former URL.

### Security
- One CEADS record (`uc8_adv`) was served with a presigned S3 URL in
  its `edc:baseUrl`. The harvester blanks the signing values before
  anything is written, so the committed record carries
  `REDACTED-BY-HARVESTER` in their place.

---

## [1.0.4] — 2026-06-22

### Added
- Before/after JSON-LD samples for the worked maize example and the
  full corpus under `eval/samples/`, with `PROVENANCE.md` explaining
  that samples are captured from the augmentation library rather than
  over HTTP (determinism, and no credential surface).
- `eval/samples/conformance.csv`, SHACL pass/fail per sample.
- `eval/build_samples.py`.

68 files changed.

---

## [1.0.3] — 2026-06-09

### Fixed
- A missing ORCID in `CITATION.cff`.

---

## [1.0.2] — 2026-06-09

### Changed
- E4 revised: `eval/run_e4_perf.py` reworked, with regenerated
  `e4_augment_cost.csv`, `e4_latency.csv`, and Figure 1 panels.
- `CITATION.cff` metadata expanded.

---

## [1.0.1] — 2026-06-08

### Added
- The Zenodo DOI backfilled into `CITATION.cff`, now that v1.0.0 had
  been archived and the DOI existed to record.

---

## [1.0.0] — 2026-06-08

First archived release: the corpus and evaluation framework backing
Section 7 of the paper.

### Added
- `src/metadata/`: the augmentation library — `augment_ai_ready`,
  `build_legacy_skeleton`, COCO `semantic_uri` injection, GeoDCAT-AP
  vocabulary and JSON-LD helpers.
- Corpus of 60 records: 50 harvested from data.europa.eu plus 10
  synthetic stress-test variants.
- Four experiment runners, E1 through E4.
- Vendored GeoDCAT-AP 3.0 SHACL shapes, pinned by SHA-256 with upstream
  URLs and retrieval timestamps.
- Pre-computed result tables backing the paper's tables and figure.

[2.0.0]: https://github.com/radum-tix/geodcat-augmentation-eval/releases/tag/v2.0.0
[1.0.4]: https://github.com/radum-tix/geodcat-augmentation-eval/releases/tag/v1.0.4
[1.0.3]: https://github.com/radum-tix/geodcat-augmentation-eval/releases/tag/v1.0.3
[1.0.2]: https://github.com/radum-tix/geodcat-augmentation-eval/releases/tag/v1.0.2
[1.0.1]: https://github.com/radum-tix/geodcat-augmentation-eval/releases/tag/v1.0.1
[1.0.0]: https://github.com/radum-tix/geodcat-augmentation-eval/releases/tag/v1.0.0
