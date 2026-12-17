# Evaluation Corpus & Experiments

One-line reproduction commands for each experiment in the paper's
evaluation section.

If you want all of it and not one table, the repository root has a
`Makefile`: `make results` regenerates E1-E3, `make samples` the
before/after JSON-LD, `make perf` re-measures E4, and `make verify`
runs every gate including a byte-comparison of the regenerated tables
against the committed ones. The targets are thin wrappers around the
commands below, and they encode which input each experiment actually
depends on — editing `src/metadata/coco.py` re-runs E3 and not E1.

Two things the Makefile deliberately will not do, because neither is a
build step: harvest (Task 1 below needs internet and replaces a
committed snapshot of somebody else's catalogue) and fold E4 into
`make results` (panel (b) is wall-clock timing, so re-running it
rewrites numbers no gate can check).
[`../REPRODUCIBILITY.md`](../REPRODUCIBILITY.md) states, gate by gate,
what is and is not reproducible here.

## Task 1 — Build the corpus

```bash
python -m eval.build_corpus               # synthetic half (offline)
python -m eval.harvest_real               # data.europa.eu — needs internet
python -m eval.harvest_agrospai           # AgrospAI — needs internet
python -m eval.harvest_ad4gd              # AD4GD via CSW — needs internet
python -m eval.harvest_dataspace          # CEADS + SAGE via EDC — needs internet
```

`build_corpus.py` writes the synthetic JSON-LD files and overwrites
`eval/corpus/manifest.csv` with synthetic rows. Each harvester *appends*
to that manifest, deduped on `source_url`, so run them in the order above.
Neither is runnable in CI / sandbox (no internet); run them once from a
workstation and commit the corpus directories plus the appended manifest
rows as a versioned snapshot.

| Output | Purpose |
|---|---|
| `eval/corpus/synthetic/*.jsonld` | 10 deterministic variants derived from the AgrifoodTEF maize fixture |
| `eval/corpus/real/*.jsonld` | 50 records from data.europa.eu (committed snapshot) |
| `eval/corpus/real_agrospai/*.jsonld` | 9 records from the AgrospAI data space (committed snapshot) |
| `eval/corpus/real_ad4gd/*.jsonld` | 40 records from the AD4GD GeoNetwork CSW endpoint (committed snapshot) |
| `eval/corpus/real_ceads/*.jsonld` | 12 records from the CEADS federated catalogue (committed snapshot) |
| `eval/corpus/real_sage/*.jsonld` | 50 of 244 records from the SAGE federated catalogue (committed snapshot) |
| `eval/corpus/real_{ceads,sage}/_envelope.raw.json` | the complete catalogue response, so the per-record files and everything the cap left out are both reconstructible. Unmodified but for the blanked presigned-URL signing values described below |
| `eval/corpus/manifest.csv` | single source of truth for N, n_real, n_syn, and `source` |

### Sources, and why there is more than one

The manifest carries a **`source`** column alongside `origin`. `origin`
says synthetic-vs-real; `source` names the catalogue:

| `source` | Records | Publication stack |
|---|---|---|
| `synthetic` | 10 | derived offline from the maize fixture |
| `data.europa.eu` | 50 | CKAN-style aggregator; records reconstructed from its search API |
| `dcat.agrospai.udl.cat` | 7 | Ocean Enterprise DDO assets mapped to GeoDCAT-AP JSON-LD by the operator's wrapper |
| `catalogue.grumets.cat` | 40 | GeoNetwork ISO 19139 crosswalked to DCAT, served as RDF/XML over CSW `GetRecords` |
| `ceads-data-space.apps.bst2.paas.psnc.pl` | 12 | Eclipse Dataspace Connector federated catalogue; records rendered by the connector from registered assets |
| `sage-data-space.apps.bst2.paas.psnc.pl` | 50 | the same stack, a second deployment; 50 of 244 offered |

Conformance is reported **per source and never pooled**. Records from one
harvester share its quirks and its normalisation, so an aggregate number
says as much about the harvester as about GeoDCAT-AP. The two catalogues
overlap in almost nothing: AgrospAI records are flat JSON-LD (no `@graph`),
carry `dct:creator` rather than `dct:publisher`, and add r5r HVD
predicates plus a `pontus-x:` extension vocabulary.

Four publication stacks, no shared code between them: an aggregator's
search API, an Ocean Enterprise marketplace, a GeoNetwork ISO-to-DCAT
crosswalk, and a dataspace connector's federated catalogue. The third is
the route most geospatial metadata actually travels. The fourth is
different in kind from all of them: the records are not authored by a
publisher and crosswalked, they are *rendered by the connector* from
whatever asset an operator registered, so the metadata author and the
serialiser are different parties. That is what makes CEADS and SAGE worth
two more harvester targets rather than two more catalogues.

The federation is visible in the data, and it overlaps the other sources.
CEADS carries two AgrospAI connectors; SAGE carries `grumets-creaf`, the
same group that runs the AD4GD catalogue. The same organisations therefore
appear twice in the corpus, reached by routes with nothing in common —
which is a useful control, not a duplication.

**Sample size caveats.** AgrospAI contributes 9 records. Those are the
datasets its operator identified as carrying geographic metadata and not
being test assets, *not* the whole of that catalogue. Treat the nine as
an operator-supplied sample.

SAGE contributes 50 of 244 offered. Selection is round-robin across
participants by sorted identifier (see `eval.harvest_dataspace._selection`)
rather than a prefix of the response, for two reasons: the endpoint returns
participants in a different order on every call, so two harvests minutes
apart overlapped on 2 of 50 records; and 210 of the 244 come from two
virtual test participants, so any prefix rule hands almost the whole
sample to one of them. The rule reads no record content, so it changes how
many records come from each participant and never which record is
considered good enough to include.

**What the EDC sources are.** The operator of CEADS and SAGE confirmed
by email on 2026-12-08 that both deployments hold mostly example and test
data, and said the same of the AD4GD catalogue. The harvest shows it
independently: 210 of SAGE's 244 offered datasets come from two virtual
test participants. So E1's CEADS and SAGE rates measure how a connector
renders metadata in an early-stage deployment, which is the thing being
studied, but they are not evidence about mature production catalogues and
should not be reported as such.

Report each source as an observation, not a population.

### Known-input-defect markers

The harvesters write machine-readable tokens into `known_input_issues`
when they detect an input defect whose consequence downstream is designed
behaviour rather than a regression. The CI gates read these tokens instead
of hardcoding record ids, so re-harvesting does not require editing tests:

| Token | Read by | Meaning |
|---|---|---|
| `SHACL-violating input: … paths=<iri>,<iri>` | `tests/test_geodcat_ap_conformance.py` | the harvester validated the raw client record and recorded which property paths already fail. The gate asserts the output violates **none of the other paths**, which is a real test rather than an exemption |
| `SHACL-violating input:` (no `paths=`) | `tests/test_geodcat_ap_conformance.py` | the defect was pattern-matched rather than measured, so the row falls back to a strict `xfail` |
| `zero-loss-exempt:` | `tests/test_zeroloss_augmentation.py` | the input's `@context` omits a prefix the augmenter re-declares, so a predicate IRI differs between input and output while every client assertion survives (strict `xfail`) |
| `unmeasurable-input:` | both gates, plus `eval/run_e1_conformance.py` and `eval/run_e2_zeroloss.py` | the input expands to **no RDF at all**, so neither experiment has anything to measure. Both gates `skip`, E1 records an evaluation error and E2 excludes the row. Left alone such a record reports as a conformant, zero-loss success on both experiments while saying nothing — an empty graph satisfies every shape and loses no triple |
| `redacted-credential:` | nothing automated — it is a provenance note, not a test hook | the catalogue served a presigned URL and the committed copy has its signing values blanked. See below |

`unmeasurable-input:` currently fires on two records, both from the EDC
sources, whose `@id` contains a space (`"AgriAtlas IT4LIA"`,
`"QualityML v.1.0"`). Once resolved against the document base that is a
malformed IRI, and JSON-LD expansion drops the whole node without any
parser raising. `eval/run_e1_conformance._has_dataset` refuses to call
an empty graph conformant.

### The one thing the EDC harvester does not keep verbatim

`eval/corpus/real_ceads/uc8_adv.*` is the single record carrying
`redacted-credential:`. Its `edc:baseUrl` holds a **presigned S3 URL**.
`harvest_dataspace._redact_signing_params` replaces the *values* of its
three signing parameters (`X-Amz-Credential`, `X-Amz-Security-Token`,
`X-Amz-Signature`) with `REDACTED-BY-HARVESTER` before anything reaches
disk, envelope included.

Host, path and every unsigned parameter (`X-Amz-Algorithm`, `X-Amz-Date`,
`X-Amz-Expires`, `X-Amz-SignedHeaders`, …) are untouched, so the record
still shows exactly what the connector publishes, and no measurement
moves: a literal is still a literal, so the triple count, the SHACL
result and the preservation rate are all identical either way. The
redaction list holds only unambiguous long-form parameter names —
deliberately not Azure's two-letter SAS names, which collide with ordinary
query parameters in the third-party URLs these catalogues point at.

Everything else about these records is as served: the `edc:` asset-property
vocabulary, the ODRL offers, the synthesised distribution blocks, the
sparse DCAT terms and the malformed `@id`s all stand.

`tests/test_corpus_hygiene.py` is the CI gate — it reads every committed
file under `eval/corpus/`, `eval/samples/` and `eval/results/` and fails on an unredacted signing parameter or a
JWT-shaped token. The harvester-side guard only protects the next harvest
by the harvester; this one protects the repository from a new source, a
hand-edited snapshot, or a harvester written in a hurry. It also asserts
the scan found the corpus, so an empty sweep cannot pass vacuously — the
same vacuous-pass trap `unmeasurable-input:` exists to close.

The `strict=True` markers (`SHACL-violating input:` without `paths=`, and
`zero-loss-exempt:`) behave differently: if the upstream record is fixed, or the
sidecar's behaviour changes, the test XPASSes and forces a manifest
re-derivation rather than letting a stale exemption mask a regression.

## Task 2 — Vendor GeoDCAT-AP 3.0 SHACL shapes

```bash
pip install -r requirements-dev.txt           # pulls pyshacl + rdflib
python -m eval.vendor_shapes                  # one-time fetch — needs internet
```

`vendor_shapes.py` writes the SHACL shapes (GeoDCAT-AP 3.0 + DCAT-AP), the
imported vocabularies (DCAT, DCT, FOAF, ADMS), and the JSON-LD `@context`
files into `tests/fixtures/shacl/geodcat-ap-3.0/`, and rewrites the
provenance table in that folder's `PROVENANCE.md` with retrieval URLs,
sha256s, and timestamps. The fetch is not runnable in CI/sandbox — run it
on a workstation, commit the result, and the conformance gate runs
offline thereafter.

`tests/shacl_helpers.py` exposes `validate(graph) -> ValidationResult`
(session-cached shapes; `advanced=True` for SHACL-SPARQL; Violations vs
Warnings separated) and the `geodcat_ap_3_0_shapes` pytest fixture.

## Task 3 — E1 SHACL conformance

```bash
python -m eval.run_e1_conformance         # writes eval/results/e1_*.csv
pytest tests/test_geodcat_ap_conformance.py
```

Requires Task 1 corpus + Task 2 vendored shapes + dev deps installed.
Writes:
- `eval/results/e1_per_record.csv` — one row per corpus entry (conforms,
  n_violations, n_warnings, distinct warning shape IDs, first violation
  triage line), carrying both `origin` and `source`
- `eval/results/e1_conformance.csv` — the reported aggregate: by
  `(output_type, source)`. `origin` rides along as a derived column; it is
  a function of the source, so it never splits a bucket
- `eval/results/e1_warning_taxonomy.csv` — its footnote: shape ID →
  count → representative human-readable cause
- `eval/results/e1_warning_taxonomy_by_source.csv` — the same taxonomy
  split by source, with `n_records_affected` alongside the raw count so
  catalogues of different sizes are comparable
- `eval/results/e1_violation_taxonomy_by_source.csv` — every
  `sh:Violation` grouped by `(source, shape, property path)`. A per-source
  conformance rate is a number, not an explanation; this is the table that
  explains it
- `eval/results/e1_violation_delta_by_source.csv` — input-vs-output
  violation paths per source. E1 validates the **client record** as well as
  the augmented output for every AI-Ready row, so it can separate "this
  catalogue publishes non-conformant metadata" from "the sidecar damaged
  it". `total_paths_added` is the claim under test and should be 0

The runner prints the pooled conformance figure *and* the per-source
split. The pooled number is a convenience for spotting regressions; the
per-source split is what the paper reports.

### What the current run shows

Conformance, per source, never pooled:

| source | conforming | input already violating | paths added by augmentation |
|---|---|---|---|
| `data.europa.eu` | 50/50 | 0/50 | **0** |
| `dcat.agrospai.udl.cat` | 9/9 | 0/9 | **0** |
| `synthetic` | 9/10 | 2/7 AI-Ready | **0** |
| `catalogue.grumets.cat` | 0/40 | 40/40 | **0** |
| `ceads-…paas.psnc.pl` | 6/11 | 11/11 | **0** |
| `sage-…paas.psnc.pl` | 20/49 | 49/49 | **0** |

The two EDC denominators are 11 and 49, not 12 and 50: one record per
source expands to no RDF and is excluded as unmeasurable rather than
scored (see *Records that expand to no RDF* below).
`e1_conformance.csv` carries both figures — `n_records` is the scored
count and `n_excluded_unmeasurable` the remainder — so neither the console
split, `e1_conformance.csv` nor `eval/samples/conformance.csv` can
disagree.

The last column is the one that speaks to the contribution. A conformance
*rate* over harvested records is mostly a property of the catalogue that
published them: a source whose inputs are already non-conformant scores
near zero however well the sidecar behaves. Across all 166 scored
AI-Ready records from six sources, augmentation introduced **zero**
violation paths that the input did not already have, and removed 323.

**Do not read those 323 as repair.** Most of them are predicates inside
client `dcat:distribution` nodes that `replace_distribution` deletes
outright; see *`dcat:distribution` is replaced wholesale* under E2 for the
full accounting. The **0** is the claim; the 323 is a mixture of two
mechanisms.

Read `0/40` as "this catalogue publishes non-conformant metadata", not
as "the sidecar failed". The augmenter is contractually
forbidden from repairing client metadata, so a malformed input yields a
malformed output by design.

Recurring causes by source:

| Source | Cause | Records |
|---|---|---|
| AD4GD | `dcat:theme` pointing at GeoNetwork thesaurus IRIs that are never typed `skos:Concept` | 37/40 |
| AD4GD | `dct:language` (`"eng"`) and `dct:accrualPeriodicity` (`"asNeeded"`) as bare literals where the shapes want authority-table IRIs | 38/40, 33/40 |
| AD4GD | geometry in a non-standard `http://www.opengis.net/rdf#` namespace rather than GeoSPARQL/`locn` | 37/40 |
| AD4GD | `dct:license` as free text, e.g. a sentence about a product being discontinued | 28/40 |
| CEADS | `dcat:endpointURL`, `dct:format` and `dcat:theme` as plain strings in the connector's synthesised distribution block | 5/11 each |
| CEADS | `dct:spatial` as a free-text place name rather than a `dct:Location` node | 3/11 |
| SAGE | `dct:conformsTo` on embedded STAC collection objects, as bare strings — 857 violations over 11 records, the single largest cause in the corpus | 11/49 |
| SAGE | STAC `preview`/`thumbnail` assets crosswalked into `dcat:Distribution` nodes with **no** `dcat:accessURL` at all (259 violations, "Less than 1 values") | 17/49 |
| SAGE | `dcat:hadRole` and OGC link-relation IRIs given as bare literals where `dcat:Role` / `skos:Concept` nodes are required, so `skos:prefLabel` is also missing (63 each) | 11/49 |
| SAGE | `dct:rights`, `dct:license`, `dct:accessRights` as strings. `dct:license rdfs:subPropertyOf dct:rights` and the shapes run under `inference="rdfs"`, so a literal licence entails `dct:rights "…"` and trips `DatasetShape`'s `sh:class` and `sh:nodeKind` | 11/49, 11/49, 8/49 |
| SAGE | `dcat:spatialResolutionInMeters` / `dcat:temporalResolution` with the wrong datatype | 2/49 each |

The SAGE violation count (5142 over 49 records) is dominated by a handful
of records that embed whole STAC collection documents inside
`edc:metadata`: one such record can contribute hundreds of violations on
the same path. Count records, not violations, when comparing sources.

None of these patterns appears in the 50 data.europa.eu records, whose
aggregator normalises everything into IRI-shaped nodes, nor in the 7
AgrospAI records, whose operator validates them against the same shapes
(https://github.com/AgrospAI/dcat-ddo). That is the
concrete reason a single-portal corpus could not have surfaced them.

### Hoisted `@graph` nodes

AD4GD records arrive from an RDF/XML crosswalk, so their structured
objects are **hoisted** into sibling `@graph` entries the dataset points at
by `@id`, rather than inlined as nested dicts. Both forms are valid
JSON-LD and mean the same thing. An augmenter that kept only the dataset
node would delete those siblings while leaving the predicates pointing
at them, so `jsonld.reachable_nodes` carries referenced siblings through
to the output. For a record that inlines everything this changes
nothing; on AD4GD it is what keeps 37 `dct:spatial` subtrees.

### Records that expand to no RDF

Two CEADS/SAGE records carry an `@id` containing a space (`"AgriAtlas
IT4LIA"`, `"QualityML v.1.0"`). Resolved against the document base that is
a malformed IRI, and JSON-LD expansion silently drops the entire node, so
the record parses to **zero triples**. Nothing raises.

Scored naively, both would **conform**. An empty graph gives SHACL no
node to target, so every shape passes. The augmenter then assigns its own
`@id`, which means the *output* is a fully-conformant GeoDCAT-AP dataset
assembled from nothing, because every client triple had already
vanished. Checking the output cannot catch this; only the input can.

`run` refuses such rows, reporting an exclusion in the `error` column
rather than a conformance, and keeps them out of the scored denominator. The harvester declares them with
`unmeasurable-input:` and E1 also measures the input directly, so an
undeclared case is still caught. Both CI gates skip them and E2 excludes
them, so no experiment reports a number for a record it cannot measure.

`tests/test_geodcat_ap_conformance.py` is the CI gate — parametrized over
manifest rows, fails on any `sh:Violation` in sidecar output. Warnings are
reported but do not fail the gate (the contribution claim is
Violation-clean, not Warning-clean). The test skips cleanly when shapes
aren't vendored yet, so CI in earlier states surfaces a setup error
instead of a false pass.

## Task 4 — E2 zero-loss augmentation

```bash
python -m eval.run_e2_zeroloss            # writes eval/results/e2_*.csv
pytest tests/test_zeroloss_augmentation.py
```

Requires Task 1 corpus + dev deps (rdflib). Runs offline against the
synthetic half on its own; processes real records too when present.
Writes:
- `eval/results/e2_per_record.csv` — one row per (record, strategy) with
  `client_triples_in`, `preserved`, `lost`, `preservation_rate`,
  `lost_predicates`, and a `custom_pass_through` flag for the
  `custom_predicates` synthetic row
- `eval/results/e2_zeroloss.csv` — the reported aggregate: by
  `(source, strategy)` for `augment` vs `regenerate_from_scratch`

Per-source here matters as much as in E1, because the five real
catalogues carry different extension vocabularies (`deuropa:`,
`pontus-x:` + r5r, a GeoNetwork ISO crosswalk, and the EDC connector's
`edc:` asset properties), so a pooled preservation rate would hide which
vocabulary actually survives. Current means for `augment`:

| source | mean preservation | regenerate baseline |
|---|---|---|
| `dcat.agrospai.udl.cat` | 0.976 | 0.055 |
| `data.europa.eu` | 0.861 | 0.069 |
| `synthetic` | 0.861 | 0.076 |
| `ceads-…psnc.pl` | 0.838 | 0.000 |
| `sage-…psnc.pl` | 0.836 | 0.003 |
| `catalogue.grumets.cat` | 0.589 | 0.000 |

The spread is structural, not a quality ranking. E2 counts the three
predicates the augmenter *intentionally* replaces (`dct:identifier`,
`dct:publisher`, `dcat:distribution`) as lost, so a source's score falls
as it carries more of them. AgrospAI scores highest because it has no
publisher and only three distributions to replace; AD4GD scores lowest because it
carries 303 distributions across 40 records, all substituted by the single
COCO distribution. The CI gate ignores that set and fails only on
unintended loss.

**`dcat:distribution` is replaced wholesale, and that is worth stating
plainly.** `jsonld.replace_distribution` assigns
`node["dcat:distribution"] = [coco_distribution]`, so every client
distribution is discarded rather than appended to. Across the corpus that
is 437 client distributions on 105 of the 168 AI-Ready records (AD4GD 303,
SAGE 100, CEADS 24, synthetic 6, AgrospAI 4). data.europa.eu records
carry no `dcat:distribution` at all, so that source has nothing to lose
here.

It matters for how E1's violation-delta table is read. On the EDC sources
most "paths removed by augmentation" are `dcat:accessURL`,
`dcat:endpointURL` and `dct:format` — all of them inside the connector's
synthesised distribution block. Those violations do not go away because
the sidecar repaired anything; they go away because the nodes carrying
them were deleted and replaced by one well-formed COCO distribution.
"Paths removed" is therefore a mix of two mechanisms and should not be
read as the sidecar improving client metadata.

Both numbers remain true and are reported separately for exactly this
reason: the augmenter adds **0** violation paths anywhere (E1), and it
replaces `dcat:distribution` by design (E2, which counts that as loss).

`tests/test_zeroloss_augmentation.py` is the CI gate — for each AI-Ready
row, fails if the augmenter drops a client predicate outside the
explicit-replacement set (`dct:identifier`, `dct:publisher`,
`dcat:distribution`). Plus an explicit pass-through check on the four
`client.example/internal#` predicates the `custom_predicates` synthetic
row carries. Skips cleanly when rdflib isn't installed or the corpus
hasn't been built.

## Task 5 — E3 COCO compatibility + semantic round-trip

```bash
python -m eval.run_e3_coco                # writes eval/results/e3_*.csv
pytest tests/test_coco_compat.py
```

Requires the committed `tests/fixtures/sample-coco.json` plus the Task 1
corpus. Dev deps (`pycocotools`, `torchvision`) are required for the
full matrix — the runner still produces a CSV when they're missing, but
the rows for those loaders carry `parses_without_error = no` and the
import error in the diagnostic column. The `plain_json` and round-trip
columns work without CV deps.

Writes:
- `eval/results/e3_coco_compat.csv` — one row per
  (sample, loader) with `parses_without_error`,
  `standard_fields_accessible`, `semantic_uri_preserved_or_ignored`,
  and a diagnostic column on failures
- `eval/results/e3_semantic_roundtrip.csv` — §7.4 round-trip:
  `theme_uris`, `semantic_uris`, `intersection`, `set_equal`, plus
  `missing_in_coco` / `extra_in_coco` for diff triage

Samples include the committed `sample-coco.json` (paired with the maize
input fixture) and one stub COCO per AI-Ready **manifest** row whose input
carries AGROVOC themes — these carry a `stub_` sample-id prefix, which
describes the COCO, not the corpus row. That set spans sources: six
synthetic rows plus two of the nine AgrospAI records, which publish
AGROVOC themes of their own. The committed fixture's COCO categories were
hand-curated against the input themes, so the strict
`semantic_uris == theme_uris` round-trip only holds for the
sidecar-generated stub pairs; the fixture's round-trip CSV row
reports the asymmetry rather than failing.

`tests/test_coco_compat.py` is the CI gate — `pycocotools` parses the
fixture, plain JSON preserves `semantic_uri`, and a sidecar-generated
stub pair achieves exact round-trip URI equality. `torchvision` is
exercised by the runner only (heavy import; skipped in the gate).
Skips cleanly when `pycocotools` isn't installed.

## Task 6 — E4 sidecar overhead

```bash
# panel (b): augmentation cost vs input size (in-process, offline)
python -m eval.run_e4_perf

# panel (a): 202 latency under concurrency (sidecar must be running with
# stubbed Timeworx + staging — leave env vars unset so the sidecar picks
# the stubs). Repeat once per concurrency level the paper reports:
locust -f eval/locustfile.py --headless -u 1  -r 1  -t 60s \
    --host http://127.0.0.1:8000 --csv=eval/results/e4_latency_c1
locust -f eval/locustfile.py --headless -u 10 -r 10 -t 60s \
    --host http://127.0.0.1:8000 --csv=eval/results/e4_latency_c10
locust -f eval/locustfile.py --headless -u 50 -r 50 -t 60s \
    --host http://127.0.0.1:8000 --csv=eval/results/e4_latency_c50

# re-run run_e4_perf after locust to read its CSVs and draw the figure
python -m eval.run_e4_perf

pytest tests/test_broker_overhead.py
```

Requires the Task 1 corpus (uses `rich_full.jsonld` as the augmentation
base). Dev deps are optional for panel (b): the runner emits its CSV
with the standard library alone. matplotlib is needed to draw the
figure; locust is needed for panel (a).

Writes:
- `eval/results/e4_augment_cost.csv` — panel (b): `pad_predicates`,
  `input_triples_approx`, `n_runs`, `p50_ms`, `p95_ms`, `p99_ms`,
  `min_ms`, `max_ms`. Eight input sizes from 0 to 1600 pad predicates.
- `eval/results/e4_latency.csv` — panel (a): one row per concurrency
  level, produced by parsing locust's `*_stats.csv` outputs and tagging
  each by filename suffix
- `eval/results/fig1_broker_overhead.png` — both panels in one image;
  drawn
  when matplotlib is installed and `e4_augment_cost.csv` exists. When
  panel (a) data is absent, panel (b) is drawn alone with a note.

`tests/test_broker_overhead.py` is the CI gate — asserts that
augmentation cost grows roughly linearly (the 4x-input ratio stays
under 12x, generous enough for CI jitter and tight enough to catch a
true O(n²) regression), and that the padded input survives the
augmenter end-to-end. Skips cleanly when the corpus hasn't been built.

Use a **stub segmentation backend** for panel (a) — leave
`TIMEWORX_API_BASE_URL`, `TIMEWORX_API_KEY`, `GCS_BUCKET` unset so
`dependencies.build_default_state` selects `StubTimeworxClient` +
`StubStagingService`. State this in the figure caption: the 202 latency
reflects sidecar overhead, not AI compute or storage I/O.

## Layout

```
eval/
├── build_corpus.py              synthetic variants + rewrites the manifest
├── build_samples.py             before/after JSON-LD under samples/
├── vendor_shapes.py             one-time SHACL / vocab / context fetch
├── harvest_real.py              data.europa.eu
├── harvest_agrospai.py          dcat.agrospai.udl.cat
├── harvest_ad4gd.py             catalogue.grumets.cat, over CSW
├── harvest_dataspace.py         CEADS + SAGE, over the EDC at PSNC
├── run_e1_conformance.py        E1 conformance
├── run_e2_zeroloss.py           E2 zero-loss
├── run_e3_coco.py               E3 COCO compatibility
├── run_e4_perf.py               E4 overhead
├── locustfile.py                panel (a) load generator
├── manifest_sentinels.py        the four absence tokens, defined once
├── provenance.py                A = T(I) in E, per run; --verify
├── check_regeneration.py        re-run and byte-compare the committed tables
├── make_dictionaries.py         JSON Schema per CSV, then validate; --check
├── lock_requirements.py         requirements.lock; --check
├── cff.py                       reads the YAML subset CITATION.cff uses,
│                                so the generators below need nothing
│                                outside requirements.lock
├── make_deposit_metadata.py     .zenodo.json + codemeta.json from
│                                CITATION.cff, pyproject.toml and the
│                                manifest; --check
├── make_ro_crate.py             ro-crate-metadata.json from the
│                                provenance records; --check
├── make_deposit_archives.py     the corpus and results archives for
│                                upload; byte-reproducible, uploads
│                                nothing
├── corpus/                      READ-ONLY. As harvested, never edited in place
│   ├── manifest.csv             171 rows, the single source of truth for N
│   ├── manifest.dictionary.md   every column, and what each absence token means
│   ├── manifest.schema.json     generated by make_dictionaries
│   ├── synthetic/               10 variants, regenerable
│   ├── real/                    50  (data.europa.eu)
│   ├── real_agrospai/           7   (dcat.agrospai.udl.cat)
│   ├── real_ad4gd/              40  (catalogue.grumets.cat)
│   ├── real_ceads/              12  (+ _envelope.raw.json)
│   └── real_sage/               50 of 244  (+ _envelope.raw.json)
├── samples/                     regenerable from corpus/ by build_samples.py
└── results/                     every file here is an output, never an input
    ├── DICTIONARY.md            every column of every CSV
    ├── schemas/                 one JSON Schema per CSV
    └── provenance/              one record per run: command, commit, inputs,
                                 environment, output hashes
```

Synthetic rows are regenerable; real rows and `eval/results/` are
committed as the reproducible record of a specific evaluation run.
`corpus/` is read-only: as-harvested records are never edited in place.
