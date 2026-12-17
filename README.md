# geodcat-augmentation-eval

Reproducible evaluation framework and corpus for measuring SHACL
conformance, zero-loss metadata augmentation, COCO toolchain
compatibility, and sidecar overhead in a GeoDCAT-AP 3.0 Data Space
augmentation pipeline. Backs the evaluation section (Section 7) of the
accompanying paper, "Preserving Catalog Semantics and Provenance across
Computer Vision Pipelines in Agricultural Data Spaces".
[`REPRODUCIBILITY.md`](REPRODUCIBILITY.md) maps each experiment to the
table that reports it.

## What this measures

**The question.** When an AI processing service augments a client's
GeoDCAT-AP metadata, does it (E1) leave the record at least as
conformant as it found it, (E2) preserve the client's own triples,
(E3) stay readable by unmodified COCO tooling, and (E4) cost little
enough to sit in a request path?

Every parameter is a stated value, not a tuned one:

| Parameter | Value |
|---|---|
| SHACL shapes | GeoDCAT-AP **3.0.0**, vendored and pinned by SHA-256 (`tests/fixtures/shacl/geodcat-ap-3.0/PROVENANCE.md`) |
| Validator | `pyshacl` **0.29.1**, `advanced=True` (SHACL-SPARQL on), `inference="rdfs"` |
| Segmentation type | `SegmentationType.INSTANCE`, in every runner that augments |
| Records per source | capped at **50**; no quality filtering, the catalogue's own output is taken as returned |
| Conformance grain | per `source`, never pooled across sources |
| E4 concurrency | c = 1, 10, 50 |
| E4 cost sweep | 8 input sizes, `p95` of 10 repeats per size |
| Python | **3.11.7** |

`inference="rdfs"` is load-bearing rather than cosmetic: it is why a
bare-string licence entails `dct:rights` and so changes what counts as
a violation. Several harvester comments turn on it.

## What's in here

```
src/metadata/      Augmentation library — augment_ai_ready,
                   build_legacy_skeleton, COCO semantic_uri injection,
                   GeoDCAT-AP vocab + JSON-LD helpers
eval/              Experiment runners + corpus builder + locustfile
eval/corpus/       manifest.csv indexes everything; see
                   manifest.dictionary.md and manifest.schema.json.
                   171 records from six sources (10 synthetic, 50 from
                   data.europa.eu, 9 from the AgrospAI data space, 40 from
                   the AD4GD GeoNetwork CSW endpoint, 12 from the CEADS
                   and 50 from the SAGE dataspace-connector federated
                   catalogues); conformance is reported per source,
                   never pooled
eval/results/      Pre-computed E1-E4 outputs.
                   DICTIONARY.md defines every column of every CSV;
                   schemas/ holds the JSON Schema for each;
                   provenance/ records what produced each file —
                   commit, inputs, environment, output hashes
eval/samples/      Worked maize example + full-corpus before/after
                   JSON-LD samples captured from the augmentation
                   library (see "JSON-LD samples" below)
tests/             One gate per experiment, a corpus-hygiene gate (no
                   committed file may carry a credential), a
                   release-metadata gate (the version, the declared
                   Python and the licence statements must agree across
                   files), and unit tests for the augmentation library,
                   plus the SHACL helpers and the vendored GeoDCAT-AP
                   3.0 shapes under tests/fixtures/shacl/
Makefile           make verify / results / samples / perf — the
                   dependency graph, so changing one input re-runs only
                   what depends on it
.github/workflows/ verify.yml runs the same six gates on every push
requirements.lock  all 65 packages, the versions the committed results
                   were produced under
REPRODUCIBILITY.md what a verifier can and cannot reproduce here,
                   gate by gate, what "the same" means per table, the
                   NeurIPS checklist and the ACM badges we claim
FAIR-ASSESSMENT.md all fifteen FAIR sub-principles with evidence, then
                   FAIR4RS. No score
DECISIONS.md       the forks taken, what else was defensible, and what
                   difference each made
CHANGELOG.md       v1.0.0-v2.0.0, including why v1.x E1 numbers are not
                   comparable with these
DEPOSIT.md         what goes into the Zenodo record and the release
                   checklist
.zenodo.json       deposit metadata, generated from CITATION.cff,
codemeta.json      pyproject.toml and the corpus manifest — never typed
ro-crate-metadata.json
                   the provenance chain as RO-Crate 1.1 + PROV-O: which
                   code and inputs produced each table, in what
                   environment
```

**The deposit metadata is generated, not written.** The record count and
per-source breakdown in `.zenodo.json` are counted from
`eval/corpus/manifest.csv`, and `make check-deposit` fails when any of
the three generated files disagrees with its sources.

```bash
make deposit
```

builds the corpus and results archives that are attached to the GitHub
release, byte-reproducibly, and uploads nothing. `DEPOSIT.md` has the
release checklist.

**Data dictionaries.** Every column of the manifest and of every
results CSV is defined — type, permitted values, and what an empty cell
means — in `eval/corpus/manifest.dictionary.md` and
`eval/results/DICTIONARY.md`, with a JSON Schema per file beside them.
Regenerate and check both with:

```bash
python -m eval.make_dictionaries
```

That command re-derives the schemas and validates every CSV against
its declared contract. To check that the committed results are still
the bytes the recorded runs produced:

```bash
python -m eval.provenance --verify
```

The enumerations in the schemas are **declared, not inferred from the
data**, so a column that happens to be all-zero in this corpus does not
become a constraint on the next harvest.

**Layout rules.**

| Directory | Rule |
|---|---|
| `eval/corpus/` | Read-only. As-harvested records and their `.raw.json` payloads are never edited in place. |
| `eval/samples/` | Regenerable from the corpus by `python -m eval.build_samples`. Safe to delete. |
| `eval/results/` | Regenerable from the corpus by the runners. Every file here is an output, never an input. |

## TL;DR results

| Experiment | Result |
|---|---|
| **E1** — SHACL conformance (per source) | data.europa.eu **50/50**, AgrospAI **9/9**, synthetic **9/10**, CEADS **6/11**, SAGE **20/49**, AD4GD **0/40** (94/169 scored; 2 records excluded as unmeasurable). Every violation is inherited: across all 166 scored AI-Ready records augmentation introduced **0** violation paths the input did not already have. 0 warnings anywhere |
| **E2** — Zero-loss augmentation (per source) | mean preservation **97.6%** (AgrospAI), **86.1%** (data.europa.eu), **86.1%** (synthetic), **83.8%** (CEADS), **83.6%** (SAGE), **58.9%** (AD4GD) vs **0.0–7.6%** for the regenerate-from-scratch baseline |
| **E3** — COCO toolchain compatibility | **36/36** (sample, loader) pairs parse + expose standard fields; `semantic_uri` rides through every loader that retains category extras |
| **E4** — Sidecar overhead | p99 = 4 ms at c=10 (227k requests, 0 failures); augmentation cost linear, 0.03–0.46 ms across 8 input sizes |

## Environment

Python **3.11.7** — declared in [`.python-version`](.python-version)
exactly, and as `requires-python = "==3.11.*"` in
[`pyproject.toml`](pyproject.toml). No GPU, no network once the corpus
and shapes are committed, no database, no service to stand up except
for E4 panel (a).

Three files, in increasing specificity:

| File | What it declares |
|---|---|
| [`requirements.txt`](requirements.txt) | the one runtime dependency |
| [`requirements-dev.txt`](requirements-dev.txt) | the ten packages the experiments and gates need |
| [`requirements.lock`](requirements.lock) | all **65** — those ten plus the 55 they pull in — at the versions the committed results were produced under |

[`requirements-metadata.txt`](requirements-metadata.txt) is a fourth
list, and deliberately not installable alongside the others:
`cffconvert` pins `jsonschema<4`, which has no `Draft202012Validator`
— the draft the schemas here declare. The two metadata validators go
in their own throwaway environments, and no gate in `make verify`
needs either.

Install the lock, not the dev file, if you intend to compare numbers:

```bash
python -m pip install -r requirements.lock
```

`make env` prints which interpreter is in use and whether it matches.

**No randomness is used in anything that produces a reported number**,
so there is no seed to fix: determinism follows from the absence of
randomness rather than from seeding. The one exception is
`eval/locustfile.py`, which mints a `uuid4` per request so the service
under test cannot deduplicate them, and which affects only E4 panel (a)
— already recorded as not reproducible here.

Determinism is tested rather than asserted: `make verify` re-runs E1
to E3 and byte-compares their output with the committed tables.
[`REPRODUCIBILITY.md`](REPRODUCIBILITY.md) states, gate by gate, what a
verifier can and cannot reproduce here.

## Quick start

Everything, in one command:

```bash
python -m pip install -r requirements.lock
make verify
```

`make verify` runs six gates — the lock, the data dictionaries, the
deposit metadata, the provenance hashes, the test suite, and a
regeneration check that re-runs the deterministic experiments and
byte-compares their output against what is committed. It takes a few
minutes on a laptop and prints what each gate proved. `make help` lists the targets individually;
`.github/workflows/verify.yml` runs the same six on every push.

Make skips a gate whose inputs have not changed since it last passed,
so run `make clean-stamps` first if you want every gate actually
executed. A fresh clone has no stamps and so always runs all six.

Nothing below needs `make`. The targets are thin wrappers around these
commands, and the Makefile reads as documentation for them.

```bash
# rebuild the corpus + vendor shapes (needs internet)
python -m eval.build_corpus
python -m eval.harvest_real            # 50 records from data.europa.eu
python -m eval.harvest_agrospai        # 9 records from the AgrospAI data space
python -m eval.harvest_ad4gd           # 40 records from the AD4GD CSW endpoint
python -m eval.harvest_dataspace       # 12 CEADS + 50 SAGE records over EDC
python -m eval.vendor_shapes           # SHACL shapes + vocabs + contexts

# run all four experiments
python -m eval.run_e1_conformance      # → eval/results/e1_*.csv
python -m eval.run_e2_zeroloss         # → eval/results/e2_*.csv
python -m eval.run_e3_coco             # → eval/results/e3_*.csv
python -m eval.run_e4_perf             # → eval/results/e4_augment_cost.csv + fig1
# E4 panel (a) — 202 latency — needs a running HTTP service to measure;

# the four experiment gates plus unit tests
pytest tests/
```

The pre-computed `eval/results/` already contain the numbers that back
the paper's tables. Re-running E1, E2 and E3 regenerates them
byte-for-byte, which `make check-results` verifies; the synthetic
corpus is regenerable and the five real corpora are committed
snapshots. E4 is the exception and is not part of `make results`:
panel (b) is wall-clock timing that changes on every run, and panel (a)
is measured against a service this repository does not contain. Use
`make perf` when you mean to re-measure.

### Reading the per-source numbers

Every aggregate in E1 and E2 is keyed on the manifest's `source` column,
not on `origin`. Pooling the catalogues would report a single conformance
rate dominated by whichever harvester contributed most records.

A conformance **rate** over harvested records is mostly a property of the
catalogue that published them. Three of the five real sources publish
metadata that already fails GeoDCAT-AP 3.0 on at least some records, so
they score low however well the sidecar behaves, and the augmenter is
contractually forbidden from repairing client metadata. The number that
speaks to the contribution is the **delta**: E1 validates the client record
as well as the augmented output for every AI-Ready row, and reports how many
violation paths augmentation added. Across all 166 such records from six
sources that figure is **0**, while 323 paths were removed. See
`eval/results/e1_violation_delta_by_source.csv` — and read
`eval/README.md`'s warning on that last figure before quoting it, because it
mixes genuine repair with the client distributions `replace_distribution`
deletes outright.

The per-source counts are uneven by construction: 9 AgrospAI, 10
synthetic, 12 CEADS, 40 AD4GD, 50 SAGE (of 244 the federated catalogue
offered, capped at 50) and 50 data.europa.eu, for 171 records of which
169 are scorable. Treat each source as an observation rather than a
population: none of these is a random sample of its catalogue, and the
AgrospAI 9 are the datasets its operator identified as carrying
geographic metadata, not everything the catalogue exposes. See
`eval/README.md` for the full source table, the recurring per-source
defects, and the `known_input_issues` markers the gates read.

## Thresholds, and why these

Three of the four experiments have **no numeric threshold**, by design.
They assert structural properties, which either hold or do not:

| Gate | What must hold | Why not a cutoff |
|---|---|---|
| E1 | Augmentation adds **zero** violation paths the input did not already carry | The claim is categorical. One added path falsifies it, so a tolerance would only hide the failure. Inherited violations are not counted against the augmenter, because it is contractually forbidden from repairing client metadata. |
| E2 | No **unintended** triple loss. Intentional replacements (`replace_distribution`) are counted as lost and reported, not excused | Preservation percentages are descriptive outputs, not pass marks. The gate is the absence of unintended loss. |
| E3 | Every (sample, loader) pair parses and exposes the standard COCO fields | Compatibility is binary for a toolchain: it reads the file or it does not. |
| E4 | Augmenter `p95` at 4x input padding stays under **12x** the baseline | The one real cutoff. Chosen to pass linear (≈4x) and modestly super-linear growth while catching true O(n²) (≈16x), with headroom for GC jitter. See `tests/test_broker_overhead.py`. |

A row whose **input** is already non-conformant is marked `xfail` with
`strict=True` on purpose: if the upstream defect is ever fixed, the test
turns into an XPASS failure and the manifest has to be updated, rather
than letting a stale exemption mask a regression.

## Period covered

Each source is a single snapshot taken at one instant, not a time
series. Stated absolutely, in UTC:

| Source | Records | Retrieved |
|---|---|---|
| data.europa.eu | 50 | 2026-05-31, 22:45:02 to 22:50:05 |
| AgrospAI (`dcat.agrospai.udl.cat`) | 9 | 2026-12-13, 11:24:19 (seven) and 2026-12-14, 07:35:00 (two) |
| AD4GD (`catalogue.grumets.cat`) | 40 | 2026-09-12, 06:46:52 |
| CEADS (`ceads-data-space…psnc.pl`) | 12 | 2026-12-08, 10:17:18 |
| SAGE (`sage-data-space…psnc.pl`) | 50 | 2026-12-08, 10:17:27 |
| synthetic | 10 | not applicable: generated, never retrieved |

These catalogues change. Re-harvesting will not reproduce these
records, which is why the snapshots are committed rather than fetched at
run time.

## JSON-LD samples (worked maize example + full corpus)

The paper points readers here for the **complete input and augmented
JSON-LD graphs**. They live under `eval/samples/`:

```
eval/samples/
├── maize/                          # the paper's worked example
│   ├── input.jsonld                # AgrifoodTEF maize input
│   │                               # (DID did:op:2222da17…6a11fbe)
│   ├── augmented.jsonld            # augmenter output, with the
│   │                               # prov:wasDerivedFrom lineage block
│   └── coco.semantic.json          # COCO with AGROVOC c_12332 injected
│                                   # on the "maize plant" category
├── synthetic/
│   ├── <id>.augmented.jsonld       # AI-Ready synthetic rows
│   └── <id>.skeleton.jsonld        # Legacy synthetic rows
├── real/
│   └── <slug>.augmented.jsonld     # one per data.europa.eu record
├── real_agrospai/
│   └── <slug>.augmented.jsonld     # one per AgrospAI record
├── real_ad4gd/
│   └── <slug>.augmented.jsonld     # one per AD4GD record
├── real_ceads/
│   └── <slug>.augmented.jsonld     # one per CEADS record
├── real_sage/
│   └── <slug>.augmented.jsonld     # one per SAGE record
├── conformance.csv                 # SHACL pass/fail per sample, with
│                                   # a `source` column
└── PROVENANCE.md                   # how they were generated + caveats
```

Regenerate with:

```bash
python -m eval.build_samples
```

The script walks `eval/corpus/manifest.csv` and writes the deterministic
output of `augment_ai_ready` / `build_legacy_skeleton` /
`inject_semantic_uris` for every row, then validates each augmented
graph with `tests.shacl_helpers.validate` and records the result in
`eval/samples/conformance.csv` (94/169 scored records conformant,
matching E1's conformance table; two further records are written as
`unmeasurable` and excluded from both tallies — see `eval/README.md`). See `eval/samples/PROVENANCE.md` for the full provenance
note — these samples are captured from the sidecar's augmentation
library, not from a live HTTP response, since the sidecar binary is not
part of this artifact (see next section).

## What this repository does *not* contain

The full Data Space sidecar (FastAPI app, routers, GCS gateway, Timeworx
HTTP client, correlation store, dependency injection, auth seam,
deployment manifests) is intentionally not published. Only the
algorithmic contribution — the augmentation library — and the
evaluation framework around it are released. This keeps the
research artefact small and reusable without exposing the
productionisation plumbing.

## Known limitations

Read these before quoting any number from this repository.

1. **CEADS and SAGE hold mostly example and test data.** The operator
   of both deployments confirmed this by email on 2026-12-08, and the
   corpus corroborates it: 210 of the 244 datasets SAGE offered come
   from two virtual test participants. Their E1 and E2 rates measure
   how a connector renders metadata in an early-stage deployment. They
   are **not** evidence about mature production catalogues and must not
   be reported as such.
2. **No source is a random sample.** Each is one observation of one
   catalogue at one instant. The per-source counts are uneven by
   construction (9 to 50), so cross-source comparisons of rate are
   descriptive only.
3. **The AgrospAI 9 are not the catalogue.** They are the datasets
   the catalogue's operator identified as carrying geographic metadata
   and not being test assets, out of everything the catalogue holds.
4. **The 50-record cap is arbitrary.** It bounds harvest time and
   review effort. SAGE offered 244 and was capped; `DECISIONS.md`
   records how the 50 were chosen and why not the first 50.
5. **169 of 171 records are scorable.** Two CEADS/SAGE records are
   excluded as unmeasurable (no `dcat:Dataset` node survives parsing).
   They are reported as excluded rather than silently dropped or
   counted as failures.
6. **The "323 violation paths removed" figure is not a repair claim.**
   It mixes genuine improvement with client distributions that
   `replace_distribution` deletes outright. `eval/README.md` carries the
   warning; do not quote the figure without it.
7. **E4 panel (a) is not reproducible from this repository alone.** The
   202-latency measurement needs a running HTTP service, and the
   sidecar binary is deliberately not published here. The augmentation
   cost sweep in panel (b) is fully reproducible.
8. **The maize worked example is derived from a `CC-BY-NC-4.0` asset.**
   See `LICENSE-DATA` §5. The measurements do not depend on its
   literals, which was verified.
9. **No independent reproduction yet.** Nobody outside the author team
   has reproduced these results.

## Licensing

There is no single licence for this repository. Four kinds of material
sit here under three licences, and one kind is not ours to licence.

| Material | Licence | Where |
|---|---|---|
| Code (`src/`, `eval/*.py`, `tests/*.py`) | `Apache-2.0` | `LICENSE` |
| Our measurement outputs and synthetic material (`eval/results/`, `eval/corpus/synthetic/`, `eval/samples/synthetic/`) | `CC-BY-4.0` | `LICENSE-DATA` §1 |
| Descriptive metadata we authored (`eval/corpus/manifest.csv`) | `CC0-1.0` | `LICENSE-DATA` §2 |
| Harvested third-party records and our derivatives of them (`eval/corpus/real*/`, `eval/samples/real*/`) | **none asserted** | `LICENSE-DATA` §3, `NOTICE` |
| Vendored third-party material (`tests/fixtures/shacl/`) | upstream licence, incl. `EUPL-1.2` | `LICENSE-DATA` §4, `NOTICE` |

Two things are worth reading before you reuse any of it:

- **We assert no licence over the harvested records.** They were
  retrieved from public, unauthenticated endpoints and are reproduced so
  the measurements can be re-run against the same inputs. Most carry no
  licence we could rely on. `NOTICE` gives the per-source position,
  including who to contact for removal.
- **The maize worked example is derived from a real `CC-BY-NC-4.0`
  asset**, so parts of it are carved out of the `CC-BY-4.0` grant above
  and that carve-out reaches the ten synthetic records derived from it.
  `LICENSE-DATA` §5 says exactly which elements and why.

## Citation

Machine-readable metadata is in `CITATION.cff`; GitHub's "Cite this
repository" button reads it. The accompanying paper is the preferred
citation for research use. Cite the archived release alongside it when
reproducibility matters.

**Which DOI to cite.** `10.5281/zenodo.20598936` is the *concept* DOI
and always resolves to the latest version — cite it for the work in
general. If you report a specific number out of `eval/results/`, cite
the **version** DOI of the release that produced it instead, because a
later version may not reproduce that number. The v1.x releases and
v2.0.0 do not produce the same E1 table; see `CHANGELOG.md`.

Paste-able, for the work in general:

> Marin, R.-C., Gherghina-Pestrea, A., Soares, F. M., Jonquet, C.,
> García, R., Palma, R., Parkhanovich, D., Świercz, M., & Ciobanu, R.-I.
> (2026). *GeoDCAT-AP augmentation evaluation framework and corpus*
> (Version 2.0.0) [Software]. Zenodo.
> https://doi.org/10.5281/zenodo.20598936

```bibtex
@software{marin2026geodcat,
  author    = {Marin, Radu-Corneliu and Gherghina-Pestrea, Alexandru and
               Soares, Filipi Miranda and Jonquet, Cl{\'e}ment and
               Garc{\'i}a, Roberto and Palma, Raul and
               Parkhanovich, Daniel and {\'S}wiercz, Mateusz and
               Ciobanu, Radu-Ioan},
  title     = {{GeoDCAT-AP augmentation evaluation framework and corpus}},
  version   = {2.0.0},
  year      = {2026},
  publisher = {Zenodo},
  doi       = {10.5281/zenodo.20598936},
  url       = {https://github.com/radum-tix/geodcat-augmentation-eval}
}
```

## Reproducibility note for paper reviewers

Every cell of every experiment table in Section 7 of "Preserving
Catalog Semantics and Provenance across Computer Vision Pipelines in
Agricultural Data Spaces" is regenerable from a fresh clone of this
repository with `make verify`. Real corpus records and SHACL shapes are
committed as versioned snapshots so the experiments run offline after
the one-time harvest and `vendor_shapes` fetches.
[`REPRODUCIBILITY.md`](REPRODUCIBILITY.md) maps each experiment to the
table or paragraph that reports it.

One qualification, stated here rather than left for you to find: **E4 is
the exception.** Its latency measurement was taken with `locust` against
a sidecar HTTP service that is not part of this repository, so it is
reported as measured and cannot be regenerated — the raw locust output
is committed so the normalisation step can be. Its augmentation-cost
measurement is wall-clock timing and changes on every run by design. E1,
E2 and E3 reproduce byte-for-byte, and
[`REPRODUCIBILITY.md`](REPRODUCIBILITY.md) states gate by gate what that
does and does not establish.

Four further files carry what a README cannot:
[`CHANGELOG.md`](CHANGELOG.md) for what changed between released
versions and whether the numbers are comparable,
[`DECISIONS.md`](DECISIONS.md) for the forks taken and what was given
up at each, [`REPRODUCIBILITY.md`](REPRODUCIBILITY.md) for what is and
is not reproducible from this repository, and
[`FAIR-ASSESSMENT.md`](FAIR-ASSESSMENT.md) for this artifact assessed
against all fifteen FAIR sub-principles and against FAIR4RS.

Neither assessment reports a score.
