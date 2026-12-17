# Data dictionary — `eval/results/`

Every file here is an **output**. None is ever an input to anything.
The E1, E2 and E3 files are deterministic functions of their inputs:
re-running on unchanged inputs reproduces them byte-for-byte. The E4
files are timing measurements and are not. The inputs are under
`eval/corpus/`.

Machine-readable schemas: `eval/results/schemas/<name>.schema.json`
(JSON Schema 2020-12, one per CSV, describing a single row).

Shared conventions across every file:

- `source` is the manifest's `source` column and is the only
  aggregation key. **Nothing here is pooled across sources.**
- `origin` is `real` or `synthetic`, and is coarser than `source`.
- An empty string in a free-text column means "nothing to report", not
  "not measured". Columns where absence has a specific meaning say so
  below.
- Rates are decimal fractions, not percentages. Column headers state
  the decimal places the file is written with; the underlying values
  are not rounded before aggregation.
- Durations are milliseconds, named `*_ms`.
- `yes` / `no` columns are lowercase strings, not booleans, because
  these files are read by spreadsheet tools as often as by code.

---

## E1 — GeoDCAT-AP 3.0 / SHACL conformance

### `e1_conformance.csv` — E1's reported aggregate (7 rows)

One row per (`output_type`, `source`). This is the file the paper's E1
conformance table is read from.

| Column | Type | Values | Meaning |
|---|---|---|---|
| `output_type` | enum | `ai_ready`, `legacy` | Which augmentation path produced the validated output. |
| `source` | enum | 6 values | Catalogue host, or `synthetic`. |
| `origin` | enum | `real`, `synthetic` | One source has one origin. If that ever stops holding the cell carries both, `\|`-joined, rather than silently reporting whichever was seen first. |
| `n_records` | integer | ≥ 0 | The **scored** count: records in this bucket *after* unmeasurable ones are removed. The bucket's total is `n_records + n_excluded_unmeasurable`. Both figures are present so either is recoverable. |
| `n_excluded_unmeasurable` | integer | ≥ 0 | Of `n_records`, how many expand to no RDF and are therefore excluded from both numerator and denominator. Currently 1 for CEADS and 1 for SAGE, 0 elsewhere. |
| `n_conforming` | integer | ≥ 0 | Records whose **output** validates clean. |
| `conformance_rate` | decimal, 3 dp | 0.000–1.000 | `n_conforming / n_records`, and since `n_records` is already the scored count, unmeasurable records are in neither numerator nor denominator. Leaving them in the denominator would lower a source's rate for records the experiment could not assess; leaving them in the numerator would be worse, because an empty graph satisfies every shape. Written as `0.000` when `n_records` is 0. |
| `n_records_with_warnings` | integer | ≥ 0 | Currently 0 everywhere. |
| `total_violations` | integer | ≥ 0 | Sum of violation results across the bucket. Counts findings, not records: one record can contribute many. |
| `total_warnings` | integer | ≥ 0 | Currently 0 everywhere. |
| `n_distinct_warning_shapes` | integer | ≥ 0 | Currently 0 everywhere. |

### `e1_per_record.csv` — per-record detail (171 rows)

One row per manifest record. Join to the manifest on `id`.

| Column | Type | Values | Meaning |
|---|---|---|---|
| `id` | string | 171 distinct | Manifest `id`. |
| `output_type`, `origin`, `source`, `richness_tier` | enum | as manifest | Copied from the manifest for standalone analysis. |
| `conforms` | enum | `yes`, `no` | Whether the **output** validates clean. |
| `n_violations` | integer | ≥ 0 | Violation results on the output. |
| `n_warnings` | integer | ≥ 0 | Currently 0 everywhere. |
| `n_input_violation_paths` | integer or empty | ≥ 0, or `""` | Distinct property paths the **input** already violated. **Empty means the input was not validated**, which is the case for every `legacy` row: a legacy record has no client graph to validate. Not the same as 0, which means the input was validated and was clean. |
| `n_paths_added_by_augmenter` | integer or empty | `0`, or `""` | Paths present on the output but not the input. The central E1 claim is that this is 0 for every scored record. Empty where the input was not validated. |
| `n_paths_removed_by_augmenter` | integer or empty | ≥ 0, or `""` | Paths on the input but not the output. **Not a repair figure** — see the warning under `e1_violation_delta_by_source.csv`. |
| `distinct_warning_shapes` | string | empty | `;`-separated shape ids. Currently empty everywhere. |
| `first_violation` | string | 76 distinct | One violation, for triage: `<shape id> @ <focus node>: <message>`, message truncated to 160 characters. **Chosen deterministically** by sorting all of the record's violations, not by taking whichever the validator emitted first; blank-node focus nodes are normalised to `_:blank` because rdflib mints those labels fresh on every parse. Diagnostic only; nothing is reported from it. |
| `error` | string | empty, or the exclusion sentence | Non-empty only on the 2 unmeasurable records, where it states why the row was excluded. An empty value means the record was processed normally. |

### `e1_violation_delta_by_source.csv` — the contribution claim (6 rows)

The file that actually speaks to the contribution. A conformance
*rate* over harvested records is largely a property of the publishing
catalogue; the delta is what the augmenter is responsible for.

| Column | Type | Values | Meaning |
|---|---|---|---|
| `source` | enum | 6 values | |
| `n_records_checked` | integer | ≥ 0 | Rows where both input and output were validated. Excludes `legacy` rows and errored rows. |
| `n_records_input_already_violating` | integer | ≥ 0 | Of those, how many arrived non-conformant. |
| `n_records_augmenter_added_a_path` | integer | `0` | **The claim under test.** 0 for every source. |
| `total_paths_added` | integer | `0` | Sum of added path occurrences. 0 for every source. |
| `total_paths_removed` | integer | ≥ 0 | Sum of removed path occurrences. **Do not read this as repair.** It mixes genuine improvement with client distributions that `replace_distribution` deletes by design. `eval/README.md` carries the full warning; the figure should not be quoted without it. |
| `paths_added` | string | empty | `"<IRI> (<n>); …"`, ordered by descending count then IRI. Empty everywhere, consistent with `total_paths_added = 0`. |
| `paths_removed` | string | see file | Same format. Ordering is by descending count, ties broken alphabetically, so the file is byte-stable across runs. |

### `e1_violation_taxonomy_by_source.csv` — which shapes fail (116 rows)

| Column | Type | Values | Meaning |
|---|---|---|---|
| `source` | enum | 5 values (data.europa.eu absent: it has no violations) | |
| `shape_id` | string | 88 distinct | The SHACL shape that reported the violation, as its node IRI. |
| `path` | string | 20 distinct | The property path the violation is on. |
| `count` | integer | ≥ 1 | Violation results for this (source, shape, path). |
| `n_records_affected` | integer | ≥ 1 | Distinct records contributing to `count`. Always ≤ `count`. |
| `representative_message` | string | 20 distinct | One validator message for this group, truncated to 240 characters. Chosen as the most frequent, ties broken alphabetically. Illustrative, not exhaustive. |

Rows are ordered by `(source, -count, shape_id, path)`.

### `e1_warning_taxonomy.csv`, `e1_warning_taxonomy_by_source.csv`

**Both are intentionally empty — header row only.** The corpus
produces zero SHACL warnings, so these files have no rows to carry.
They are written anyway, rather than skipped, so that "no warnings"
is a recorded observation rather than a missing file that a reader has
to interpret. An empty file here is the expected state.

## E2 — Zero-loss augmentation

### `e2_zeroloss.csv` — E2's reported aggregate (12 rows)

One row per (`source`, `strategy`): 6 sources x 2 strategies.

| Column | Type | Values | Meaning |
|---|---|---|---|
| `source`, `origin` | enum | as manifest | |
| `strategy` | enum | `augment`, `regenerate_from_scratch` | `augment` is the contribution. `regenerate_from_scratch` is the baseline: rebuild the record from the fields a naive generator would know, discarding what it does not model. The comparison is the point of the experiment. |
| `n_records` | integer | ≥ 0 | Records in the bucket. |
| `client_triples_in_total` | integer | ≥ 0 | Client triples presented across the bucket. |
| `preserved_total` | integer | ≥ 0 | Client triples surviving in the output. |
| `lost_total` | integer | ≥ 0 | Client triples absent from the output, **including intentional replacements**, which are counted as lost rather than excused. |
| `mean_preservation_rate` | decimal, 4 dp | 0.0000–1.0000 | Mean of the per-record rates — not `preserved_total / client_triples_in_total`. Records are weighted equally regardless of size, so a large record cannot dominate. |
| `min_preservation_rate`, `max_preservation_rate` | decimal, 4 dp | 0.0000–1.0000 | Range across the bucket. Report these with the mean: the spread is wide in several sources. |

### `e2_per_record.csv` — per-record detail (332 rows)

166 records x 2 strategies. The 5 records absent relative to E1's 171
are the `legacy` rows plus the 2 unmeasurable ones, which have no
client graph to preserve.

| Column | Type | Meaning |
|---|---|---|
| `id`, `origin`, `source`, `richness_tier` | string | As manifest. |
| `strategy` | enum | As above. |
| `client_triples_in` | integer | Client triples presented for this record. |
| `preserved`, `lost` | integer | `preserved + lost == client_triples_in`. |
| `preservation_rate` | decimal, 4 dp | `preserved / client_triples_in`. |
| `lost_predicates` | string | `;`-separated predicate IRIs that did not survive. Empty means nothing was lost. |
| `custom_pass_through` | enum | `yes`, `no (<n> missing: …)`, `n/a` | Whether client-private predicates survived. `n/a` where the record carries none — distinct from `yes`, which asserts a positive check passed. |
| `error` | string | Empty everywhere. Non-empty would mean the record errored during augmentation. |

---

## E3 — COCO toolchain compatibility

### `e3_coco_compat.csv` — E3's reported matrix (36 rows)

9 samples x 4 loaders.

| Column | Type | Values | Meaning |
|---|---|---|---|
| `sample_id` | string | 9 distinct | The COCO sample. `fixture_maize` is the worked example; `stub_*` are generated per corpus record. |
| `loader` | enum | `plain_json`, `pycocotools_COCO`, `pycocotools_COCOeval`, `torchvision_CocoDetection` | The unmodified third-party loader used. Nothing is patched or monkeypatched. |
| `parses_without_error` | enum | `yes` | Loader accepted the file. |
| `standard_fields_accessible` | enum | `yes` | Standard COCO fields readable after load. |
| `semantic_uri_preserved_or_ignored` | enum | `yes` | The additive `semantic_uri` extension either survived or was ignored — never caused a failure. This is the compatibility claim: the extension is additive. |
| `diagnostic` | string | empty | Failure detail. Empty for all 36 rows. |

### `e3_semantic_roundtrip.csv` — URI round-trip (9 rows)

| Column | Type | Meaning |
|---|---|---|
| `sample_id` | string | As above. |
| `theme_uris` | integer | AGROVOC theme URIs on the JSON-LD side. |
| `semantic_uris` | integer | `semantic_uri` values on the COCO side. |
| `intersection` | integer | URIs present on both sides. |
| `set_equal` | enum | `yes` / `no` — whether the two sets match exactly. 8 of 9 are `yes`. |
| `missing_in_coco` | string | Theme URIs absent from the COCO file. Empty everywhere. |
| `extra_in_coco` | string | `semantic_uri` values with no matching theme. Non-empty on the one `no` row, which carries AGROVOC `c_12332` on the COCO side only. |

---

## E4 — Sidecar overhead

### `e4_augment_cost.csv` — E4 augmentation cost (8 rows)

Fully reproducible from this repository.

| Column | Type | Meaning |
|---|---|---|
| `pad_predicates` | integer | Synthetic predicates added to the input to vary its size. |
| `input_triples_approx` | integer | Resulting approximate triple count. |
| `n_runs` | integer | Repeats per size. 30 for every row. |
| `p50_ms`, `p95_ms`, `p99_ms`, `min_ms`, `max_ms` | decimal | Wall-clock augmentation time in milliseconds over `n_runs`. |

### `e4_latency.csv` — E4 end-to-end latency (3 rows)

**Not reproducible from this repository alone.** These numbers were
measured against a running HTTP service, and that service is
deliberately not published here. The figures are reported as measured;
a verifier cannot regenerate them without the sidecar.

| Column | Type | Meaning |
|---|---|---|
| `concurrency` | enum | `c1`, `c10`, `c50` — concurrent clients. |
| `n_requests` | integer | Requests issued. |
| `p50_ms`, `p95_ms`, `p99_ms` | decimal | Response-time percentiles. |
| `failures` | integer | 0 at every concurrency. |

### `e4_latency_c{1,10,50}_*.csv` — raw load-generator output

`_stats.csv`, `_stats_history.csv`, `_failures.csv`,
`_exceptions.csv`. These are **written by Locust, not by us**, and
retain Locust's own column names and conventions (`Type`, `Name`,
`Request Count`, `50%`, `95%`, …), including the percentile columns as
literal `%` headers. They are committed as raw evidence behind
`e4_latency.csv` and are not reformatted, so that the summary can be
checked against the generator's own output.

`_failures.csv` and `_exceptions.csv` are **empty for every
concurrency** — header row only. That is the result: no failures and
no exceptions. As with the E1 warning files, they are kept rather than
deleted so that the absence is recorded.

---

## Figures

| File | Source | Notes |
|---|---|---|
| `fig1a_latency.pdf` | `e4_latency.csv` | Panel (a). Not regenerable here; see above. |
| `fig1b_augment_cost.pdf` | `e4_augment_cost.csv` | Panel (b). Regenerable. |
| `fig1_broker_overhead.png` | both | Combined raster version. |

## Provenance: what produced each file here

`eval/results/provenance/<runner>.prov.json` records, for every run:
the command, the UTC timestamp, the git commit and whether the working
tree was dirty, the resolved environment (Python, platform, and the
versions of the packages that decide the output), the input hashes, and
the SHA-256 of every file the run wrote.

That is `A = T(I)` in `E`: the artefact, the transform, the inputs and
the environment. Without all four, a number in these CSVs is an
assertion rather than a result.

| Record | Covers | Reproducibility |
|---|---|---|
| `e1_conformance.prov.json` | the 6 E1 CSVs | `deterministic` |
| `e2_zeroloss.prov.json` | the 2 E2 CSVs | `deterministic` |
| `e3_coco.prov.json` | the 2 E3 CSVs | `deterministic` |
| `e4_perf.prov.json` | E4 CSVs and the figures. Written by `make perf`; none is committed, because the committed E4 files predate these records | `stochastic-timing` |

**One record per runner, not per file.** A run is the thing that
actually happened: one invocation, one set of inputs, one environment,
several outputs. A record per output file would repeat the same commit,
environment and input hashes once per file and let them drift apart.
Each record lists every file it wrote **with that file's own SHA-256**,
so any single file stays individually traceable.

**`input_set`** is one hash over the corpus *data* under
`eval/corpus/` — the records, the manifest and the raw catalogue
envelopes — path and content folded together in sorted order. The
manifest's own hash is not sufficient: the manifest lists record
*paths*, so editing a record's content leaves the manifest hash
untouched while changing every result derived from it.

Documentation under `eval/corpus/` is excluded: `manifest.dictionary.md`
and `manifest.schema.json` describe the inputs and are not read by any
runner, so editing them does not change the digest.

**The `reproducibility` field says what re-running can be expected to
reproduce**, which is not the same for every runner:

- `deterministic` — unchanged inputs give byte-identical outputs. Gate
  on the hashes.
- `stochastic-timing` — the values are wall-clock measurements. They
  move between runs and between machines by design, so their hashes
  must **not** be gated on. This is E4 panel (b).
- `not-reproducible-here` — needs something this repository does not
  contain. E4 panel (a) was measured against a running HTTP service
  that is deliberately not published here, so a verifier cannot
  regenerate it and it is reported as measured.

Check the chain with:

```bash
python -m eval.provenance --verify
```

This re-hashes every recorded file and compares. It catches a results
file edited by hand after the run, which re-running would never reveal.
It does **not** re-run anything, so it cannot tell you whether the code
still produces those bytes — that is the regeneration check, and it is
a separate thing.

One caveat worth stating plainly: these records change on every run,
because `generated_at` changes and sometimes the commit does. A
byte-comparison of provenance files between runs is therefore
meaningless and must not be used as a gate. What is stable is the
`outputs` hash list.

**The regeneration check** is the other half, and it asks the question
`--verify` cannot:

```bash
python -m eval.check_regeneration
```

It re-runs the deterministic runners and byte-compares every file they
write against what is committed, so it catches code that has changed
meaning and no longer produces the committed tables. Coverage is read
off the records above rather than a list kept in the gate: every record
declaring `deterministic` is gated on each of its outputs, and any file
in this directory that no such record claims is printed as ungated,
which is the E4 files. The check restores modification times and the
provenance records on the way out, so a run that finds nothing wrong
leaves the tree untouched.

## Licence

These files are our measurements, licensed `CC-BY-4.0`
(`LICENSE-DATA` §1). The `e4_latency_c*` files are Locust's output
format carrying our measurements; the format is Locust's, the numbers
are ours. Free-text columns quote validator messages which may in turn
quote harvested record content; those quotations are incidental and
do not change the licence position in `LICENSE-DATA` §3.
