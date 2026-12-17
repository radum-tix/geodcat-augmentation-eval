# Data dictionary — `eval/corpus/manifest.csv`

The manifest is the corpus index. Every experiment runner iterates it,
and nothing else decides which records are in scope. 171 rows, one per
record, header row included in the file.

Machine-readable form: `eval/corpus/manifest.schema.json`
(JSON Schema 2020-12, describing one row as an object).

**There are no empty cells.** Absence is written down instead, using a
closed vocabulary of four tokens defined in
`eval/manifest_sentinels.py`:

| Token | Means |
|---|---|
| `not applicable` | The field cannot apply to this row. A generated record has no retrieval URL and no retrieval time. |
| `none observed` | We looked and found nothing. No input defects were detected at harvest. |
| `none stated` | The source provided no value, as distinct from us not looking. Reserved; not currently used in the manifest. |
| `not found` | We looked for a value we expected and it was absent. Reserved; not currently used in the manifest. |

An empty cell is ambiguous between "does not apply", "the source said
nothing" and "nobody checked". A reader cannot tell which, and neither
can a script, so the distinction is written rather than left to be
inferred. **An empty cell anywhere in this file is now a defect, not a
value.**

Because `source_url` is the dedupe key in every harvester, the
sentinels must never be mistaken for a URL already fetched. The
harvesters test it with `manifest_sentinels.present()`, which treats
both the empty string and any sentinel as "no value here".

| Column | Type | Permitted values | Meaning |
|---|---|---|---|
| `id` | string | 171 distinct, non-empty, unique | Stable record identifier, used as the join key by every results CSV. Prefixed by source for real records (`ad4gd_`, `agrospai_`, `ceads_`, `sage_`) or the UUID as served for data.europa.eu; synthetic records use their scenario name (`minimal`, `rich_full`, `legacy_raw_01`, …). |
| `path` | string | 171 distinct, repo-relative POSIX path | The record file this row describes, relative to the repository root. Always points inside `eval/corpus/`. |
| `origin` | enum | `real`, `synthetic` | Whether the record was harvested from a live catalogue or generated here. Coarse: use `source` for anything per-catalogue. |
| `source` | enum | `catalogue.grumets.cat`, `ceads-data-space.apps.bst2.paas.psnc.pl`, `data.europa.eu`, `dcat.agrospai.udl.cat`, `sage-data-space.apps.bst2.paas.psnc.pl`, `synthetic` | The catalogue host the record came from, or `synthetic`. **This is the aggregation key for every reported conformance figure.** Results are never pooled across these values. |
| `richness_tier` | enum | `minimal`, `partial`, `rich` | How much metadata the input carries, assigned at harvest. Used to read conformance against input quality rather than as a quality filter — no record is excluded for its tier. |
| `expected_path` | enum | `ai_ready`, `legacy` | Which augmentation path the record exercises. `ai_ready` records are augmented in place by `augment_ai_ready`; `legacy` records get a generated skeleton from `build_legacy_skeleton`. Determines which output the runners validate. |
| `known_input_issues` | string | free text, `;`-separated clauses; `none observed` on 51 rows | Defects observed in the input **at harvest time**, recorded so that gates key off data rather than hard-coded record ids. Empty means no defect was observed. Carries four machine-read markers; see below. Note that `eval/run_e1_conformance.py` does **not** read the paths list — it re-validates each input itself and derives the paths live. The declared list is consumed by the pytest gate. |
| `source_url` | string | URL, repo-relative path, or `not applicable` on 3 rows | Where the record came from. A URL for harvested records; for the 7 synthetic `ai_ready` rows, the repo-relative path of the maize fixture they derive from; `not applicable` for the three `legacy_raw_*` rows, which were invented and have no source. Also the **dedupe key** for re-runs. |
| `retrieved_at` | string | ISO 8601 with UTC offset, or `not applicable` on 10 rows | When the record was retrieved. `not applicable` on all 10 synthetic rows: they were generated, never retrieved. |

## Machine-read markers inside `known_input_issues`

The column is prose, but four prefixes are parsed by code. Changing or
removing one changes what the gates do, so they are part of the data
contract rather than commentary.

| Marker | Rows | Read by | Effect |
|---|---|---|---|
| `SHACL-violating input:`, optionally followed by `paths=<comma-separated IRIs>` | 100, all with `paths=` | `tests/test_geodcat_ap_conformance.py` | Declares that the **input** already violated GeoDCAT-AP 3.0. With `paths=`, the gate asserts the augmenter added no path outside that set — the precise claim. Without it, the harvester recorded the defect but did not enumerate paths, and the gate falls back to `xfail(strict=True)` for the whole row. The 6 AgrospAI rows are in the second group, because `eval/harvest_agrospai.py` does not emit a paths list. Absent and empty are deliberately different: absent means "this harvester did not check"; an empty set would claim the input is clean, which no marker should ever assert. |
| `unmeasurable-input:` | 2 | `eval/run_e1_conformance.py`, `eval/run_e2_zeroloss.py`, `eval/build_samples.py` | The input expands to no RDF, so there is no `dcat:Dataset` node to validate. The row is excluded from both numerator and denominator and counted in `n_excluded_unmeasurable`. It is **not** scored as a failure. |
| `zero-loss-exempt:` | 0 | `tests/test_zeroloss_augmentation.py` | A declared, intentional loss in E2. Used where the augmenter replaces a client assertion by design; the loss is still counted and reported, just not treated as a gate failure. |
| `redacted-credential:` | 1 | `eval/harvest_dataspace.py` | The harvester blanked live signing parameters in this record before writing it to disk. The committed value is `REDACTED-BY-HARVESTER`. See `NOTICE` and `DECISIONS.md`, “Credentials redacted in place rather than the record dropped”. |

Unmarked clauses are descriptive — missing `dct:description`,
`dct:abstract` used in its place, malformed IRIs with unencoded spaces,
connector-synthesised `dcat:` properties, bare asset identifiers as
`@id`, and so on. They are read by humans, not by code.

## Invariants

These hold on the committed file and are worth re-checking after any
harvest:

0. No cell in the file is empty.
1. `id` is unique and non-empty across all 171 rows.
2. `path` exists on disk, is unique, and is under `eval/corpus/`.
3. `origin == "synthetic"` if and only if `source == "synthetic"`
   (10 rows).
4. `retrieved_at` reads `not applicable` exactly on the 10 synthetic
   rows, and is never empty.
5. `source_url` reads `not applicable` exactly on the 3 `legacy_raw_*`
   rows, and is never empty.
6. Row counts per source: 50 `data.europa.eu`, 50 SAGE, 40 AD4GD,
   12 CEADS, 9 AgrospAI, 10 synthetic.
7. Every one of the 100 rows carrying `SHACL-violating input:` also
   carries `paths=`, so each gets the path-scoped assertion.

## Provenance and licence

The manifest is ours: we wrote every cell. It is dedicated to the
public domain under `CC0-1.0` so it can be harvested and republished
without conditions — see `LICENSE-DATA` §2. The **records it indexes**
are a different matter; `LICENSE-DATA` §3 and `NOTICE` give the
per-source position.
