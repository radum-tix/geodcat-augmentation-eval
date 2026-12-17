# Reproducibility

What a verifier can reproduce from this repository, what they cannot,
and how to tell which case they are in before spending an afternoon on
it.

Read this alongside [`eval/README.md`](eval/README.md), which gives the
per-table commands, and [`DECISIONS.md`](DECISIONS.md), which explains
the choices the numbers depend on.

## The short version

| | |
|---|---|
| **One command** | `make verify` |
| **Reproducible byte-for-byte** | E1, E2, E3 |
| **Not reproducible, by nature** | E4 augmentation cost — wall-clock timing |
| **Not reproducible here at all** | E4 latency — measured against a service this repository does not contain |
| **Deliberately not re-run** | the four harvesters — they need internet and would overwrite a committed snapshot |
| **Seed** | there is none to set; see [Determinism](#determinism-there-is-no-seed-because-there-is-no-rng) |

## The one command

```bash
python -m pip install -r requirements.lock
make verify
```

`make verify` runs six gates, fastest first, and prints what each one
proved. It takes a few minutes on a laptop, nearly all of it in the
test suite and the regeneration gate. `make help` lists the targets
individually.

Make skips a gate whose inputs have not changed since it last passed,
so a second `make verify` runs nothing. Run `make clean-stamps` first to
execute every gate. The stamps live in `.make/` and are not committed,
so a fresh clone always executes everything.

Every gate is a plain Python command, listed in the `Makefile` and in
`.github/workflows/verify.yml`. Nothing needs `make` itself: if you
would rather run them by hand, read the Makefile as documentation.

## The environment the committed results came out of

Recorded per run in `eval/results/provenance/*.prov.json` as well as
here.

| | |
|---|---|
| Python | 3.11.7, CPython (`.python-version`; `pyproject.toml` requires `==3.11.*`) |
| Platform | macOS 26.7.3, arm64 |
| Packages | `requirements.lock` — 65, of which 10 are declared and 55 transitive |
| Metadata validators | `requirements-metadata.txt`, installed separately — `cffconvert` pins `jsonschema<4` and would fight the schemas here |
| Code | commit recorded per run, with a `dirty` flag when the working tree had uncommitted changes |

Two qualifications.

**The lock is platform-specific.** `torch==2.5.1` needs nothing extra
on macOS arm64 and pulls a dozen CUDA runtime wheels on Linux x86-64.
A version lock cannot be platform-universal, so
`python -m eval.lock_requirements --check` asserts that every package
the lock pins is installed at that version and *reports* anything the
local platform additionally needs, rather than failing on it. Run it
with `--strict` to turn those reports into failures.

**CI runs on Linux, and the committed results were produced on macOS.**
What is claimed is that the deterministic runners reproduce the
committed tables in the recorded environment. Whether they also do so
byte-for-byte on Linux is what the regeneration gate in CI checks.

## Determinism: there is no seed, because there is no RNG

Nothing that produces a reported number draws a random value. Not
`random`, not `numpy.random`, not `secrets`, not `uuid`. Determinism
here follows from the absence of randomness, not from having pinned a
seed, and stating "seed = 0" would imply a control that does not exist.

One exception, which is why this section names the file rather than
claiming a clean sweep: `eval/locustfile.py` mints a `uuid4` per
request so the service under test cannot deduplicate them. It affects
only E4 panel (a), already recorded as not reproducible here.

E1's diagnostic columns needed one more step: ties are ranked by key
rather than by hash order, and rdflib blank-node labels are normalised,
so those columns are byte-stable too (`DECISIONS.md`, “E1 output made
deterministic by stable sorting, not by dropping the columns”).

## What each gate proves, and what it does not

Running all six is `make verify`. They are listed in the order they
run.

### 1. `python -m eval.lock_requirements --check`

The environment you are about to run in is the one the lock describes.

Does not prove the lock is complete for your platform; it reports the
difference instead. Does not pin artefact bytes — see
[Known gaps](#known-gaps).

### 2. `python -m eval.make_dictionaries --check`

Every column of the manifest and of every results CSV with a schema
holds the type and the permitted values that schema declares.

Does not prove the numbers are right, only that they are the shape the
documentation claims. A conformance rate of `2.0` would pass a type
check and fail this one, because the schema bounds it to `[0, 1]`.

### 3. `python -m eval.make_deposit_metadata --check` and `make_ro_crate --check`

**Proves** that `.zenodo.json`, `codemeta.json` and
`ro-crate-metadata.json` still say what the repository says: the record
count and per-source breakdown counted from
`eval/corpus/manifest.csv`, the people and identifiers from
`CITATION.cff`, the version from `pyproject.toml`, and the lineage from
the provenance records.

**Does not prove** that any of it is correct, only that it is
consistent. It also proves nothing about the published Zenodo record,
which a person updates; see `DEPOSIT.md`.


### 4. `python -m eval.provenance --verify`

Every result file still hashes to what the run that wrote it recorded.

This is the gate that catches a CSV edited by hand after the fact,
which no amount of re-running would reveal: re-run, and the edit is
simply overwritten and forgotten.

Does not prove the current code produces those bytes. That is gate 6.

### 5. `python -m pytest -q`

The test suite. Its skips are the two records that expand to zero RDF
triples, named in the manifest as
`unmeasurable-input:` and skipped from data rather than by hardcoded
id. Among the tests is `tests/test_corpus_hygiene.py`, which fails if a
credential or a presigned signature reaches the corpus.

Does not touch `eval/results/`. A passing suite says the code is
self-consistent, not that the committed tables came out of it.

### 6. `python -m eval.check_regeneration`

Re-runs E1, E2 and E3 and byte-compares
every file they write against what is committed. This is the gate that ties the paper's
tables to the code in the repository.

Coverage comes from the provenance records rather than a list: every
record declaring `reproducibility: deterministic` is gated on each of
its outputs, and any results file no such record claims is printed as
ungated rather than quietly passing. That ungated set is the E4 files.

A failure here is a finding, not a build error: either the code changed
meaning, an input changed, or the committed table was produced by code
that no longer exists. Work out which before regenerating over it.

The check leaves the working tree as it found it, modification times
included, so it can be run repeatedly without dirtying anything.

## What "the same" means, experiment by experiment

A run that completes and gives a different number leaves somebody to
decide which number is wrong, so the rule for what counts as the same is
stated in advance, per experiment.

**Where the paper reports each one.** The paper is "Preserving Catalog
Semantics and Provenance across Computer Vision Pipelines in
Agricultural Data Spaces". Everything is in its Section 7: **E1** is
Table 2, **E2** is Table 3, and **E3** and **E4** are reported in prose.

| Experiment | File | Sense of "the same" | Why |
|---|---|---|---|
| **E1** — SHACL conformance per source | `e1_conformance.csv` | **Exact** | `n_records`, `n_excluded_unmeasurable`, `n_conforming`, `total_violations` are counts. `conformance_rate` is written to three decimals as a ratio of two of those counts, so it is exact too. 50/50 must reproduce as 50/50. |
| **E1** — per-record triage | `e1_per_record.csv` and the four by-source CSVs | **Exact** | Ties are ranked by key and blank-node labels are normalised, so the diagnostic columns are byte-stable as well as the totals. |
| **E2** — zero-loss preservation | `e2_zeroloss.csv` | **Exact**, and this is deliberate | The rates are written to four decimals but they are ratios of integer triple counts — `client_triples_in_total`, `preserved_total`, `lost_total` are all integers in the same file. There is no floating-point wobble to tolerate: if a rate differs, the triple counts differ, and that is a real difference to diagnose rather than a tolerance to absorb. **We state no tolerance on E2 on purpose.** A tolerance here would let a genuine change in JSON-LD expansion pass as rounding. |
| **E3** — COCO compatibility and semantic round-trip | `e3_coco_compat.csv`, `e3_semantic_roundtrip.csv` | **Exact** | The cells are `yes`/`no`. 36/36 must reproduce as 36/36. |
| **E4** — 202 latency under concurrency | `e4_latency.csv` | **Within a stated range**, and not reproducible here | Measured with locust against a service this repository does not contain. The claim it supports is that sidecar overhead stays small under concurrency — p99 = 4 ms at c=10 over 227k requests with 0 failures. A verifier cannot regenerate this; they can read the committed raw locust output and re-run the normalisation. |
| **E4** — augmentation cost by input size | `e4_augment_cost.csv` | **Within a stated range**, with the rule written as a test | Wall-clock timing, so the absolute numbers (0.03–0.46 ms across eight input sizes) will differ on any other machine. The *reproducible* claim is the shape, and the rule is in the repository rather than in prose: `tests/test_broker_overhead.py` asserts that p95 at 4× input stays under 12× the baseline, a ceiling generous enough for a loaded CI runner and tight enough to catch a quadratic regression. |

Two notes on reading this table.

**Exact is the common case here, and that is a property of the design
rather than luck.** Everything E1, E2 and E3 report is a count or a
ratio of counts. The experiments were built to produce integers so that
comparison would not need a tolerance, which is the main reason a
disagreement in them is diagnosable at all.

**Where we could not make it exact, we say so and give the claim
instead of the number.** E4 is the boundary of this artifact: its
latency figures measure something outside the repository, its
augmentation-cost figures measure this machine. Neither is presented as
reproducible.

## What cannot be reproduced here

Stated rather than left to be discovered.

**E4 panel (a), `e4_latency.csv` and `fig1a_latency.pdf`.** Measured
with `locust` against a running sidecar HTTP service. That service is
not part of this repository and is not open-sourced, so the numbers are
reported as measured and a verifier cannot regenerate them. The raw
locust output is committed (`e4_latency_c{1,10,50}_stats.csv`) so the
normalisation step *is* re-runnable from it even though the measurement
is not.

**E4 panel (b), `e4_augment_cost.csv` and `fig1b_augment_cost.pdf`.**
Wall-clock timing of the augmenter on this machine. Re-running changes
the numbers by design. `make perf` re-measures and says so; it is
deliberately not part of `make results`.

**The four harvesters.** `harvest_real`, `harvest_agrospai`,
`harvest_ad4gd` and `harvest_dataspace` fetch from live catalogues.
Re-running them does not reproduce the corpus; it replaces it with a
newer observation. The corpus under `eval/corpus/` is a committed
snapshot with a `retrieved_at` per record, and that is the artifact —
the catalogues have moved on. The CEADS and SAGE harvest cannot be
repeated at all without credentials: both catalogues have required
authentication since 10 December 2026. `eval/README.md` states what the
CEADS and SAGE figures can and cannot support.

## The NeurIPS reproducibility checklist, answered

Fifteen questions, each answered **Yes**, **No** or **Not applicable**
with a justification. The checklist is used here because it is public,
current, applies to computational work of this kind, and — the reason
that matters — its own guidelines state that a **No** with a
justification is acceptable and not grounds for rejection. A checklist
that permits an honest No gets honest answers. Several below are No.

| # | Question area | Answer | Justification |
|---|---|---|---|
| 1 | Claims | **Yes** | The abstract and introduction claim a dual-path metadata strategy, an additive COCO extension, and a PROV-O lineage model, assessed on four experiments. Each maps to a table or figure, and the per-source framing in `README.md` states what the conformance numbers do and do not support. |
| 2 | Limitations | **Yes** | `README.md` has a numbered list of known limitations. The sharpest are stated rather than buried: each source is an observation of a catalogue and not a sample of it, so no conformance rate generalises; CEADS and SAGE carry mostly example and test data by their operator's own description; and 50 of SAGE's 244 records were taken, so its rate is a property of that selection. |
| 3 | Theory assumptions and proofs | **Not applicable** | No theoretical results. The contribution is a method and its measurement. |
| 4 | Experimental result reproducibility | **Yes** | One command (`make verify`), a 65-package lock, the exact interpreter in `.python-version`, and a gate that re-runs the deterministic experiments and byte-compares 12 files against what is committed. E4 is the stated exception, above. |
| 5 | Open access to data and code | **Yes**, with a boundary | Code Apache-2.0, corpus committed, results committed, archived on Zenodo under a concept DOI. The boundary: no licence is asserted over the harvested third-party records (`LICENSE-DATA` §3), and the sidecar service behind E4's latency figures is not published. |
| 6 | Experimental setting and details | **Yes** | `eval/README.md` gives the per-table command; `README.md` states every parameter as a value rather than a description; the SHACL shapes are vendored and hash-pinned; `pyshacl` is invoked with `advanced=True` and `inference="rdfs"`, which is load-bearing and documented as such. |
| 7 | Experiment statistical significance | **No** | No error bars, no confidence intervals, no significance tests. The conformance and preservation experiments are deterministic censuses of a fixed corpus, not samples from a population, so a confidence interval would imply a sampling model that does not exist. E4's augmentation cost reports p50, p95, p99, min and max over 30 repeats per input size, which describes the spread but is not an interval and is not claimed as one. The honest reading: this is a measurement of six specific catalogues, and the paper says so rather than claiming an estimate of catalogues in general. |
| 8 | Experiments compute resources | **Yes** | No GPU, no cluster. One laptop: macOS 26.7.3 arm64, Python 3.11.7. `make verify` takes a few minutes end to end. Recorded per run in `eval/results/provenance/`. |
| 9 | Code of ethics | **Yes** | No human subjects, no personal data, no deception. One point of substance: a harvested record (`uc8_adv`, CEADS) was served with a presigned S3 URL. The harvester blanks the signing values, so the committed record carries `REDACTED-BY-HARVESTER`. `tests/test_corpus_hygiene.py` fails if such a value ever reaches the corpus. |
| 10 | Broader impacts | **Not applicable** | No release of a model or a generative system. The work makes public agricultural catalogue metadata more interoperable; we identify no foreseeable harm requiring a statement. |
| 11 | Safeguards | **Not applicable** | Nothing released here has misuse potential requiring gated access — no model weights, no scraped personal data, no dataset of individuals. |
| 12 | Licences for existing assets | **Yes** | Every third-party asset is named with its licence and its retrieval provenance: the GeoDCAT-AP 3.0 shapes with upstream URL, SHA-256 and timestamp per file, including EUPL-1.2 material; AGROVOC; MS COCO. `NOTICE` records redistribution consent per source, obtained 2026-12-08, and its limits. The maize example's upstream `CC-BY-NC-4.0` is declared and carved out of our CC-BY-4.0 grant. |
| 13 | New assets | **Yes** | The corpus, the result tables and the synthetic variants are documented with data dictionaries defining every column, a JSON Schema per file, and per-run provenance. Absence is written as one of four defined tokens rather than left blank. |
| 14 | Crowdsourcing and research with human subjects | **Not applicable** | Neither. The lineage model in the paper *describes* human-in-the-loop annotation as a provenance pattern; no annotation was collected for this evaluation. |
| 15 | Ethics board approvals or equivalent | **Not applicable** | No human subjects and no personal data, so no approval was required. |

**What this checklist does not do, stated so it is not over-read.** It
asks whether something was done, not how well. The Yes at question 5
tells a reader a link exists; it does not tell them the data at the link
is the version the result came from. That second question is what the
six gates above answer, and it is the reason this file is longer than
the checklist.

## What we claim, in ACM badge terms

The ACM's artifact badges read as a ladder, and most of it is in the
authors' hands. Stating where we stop is more useful than implying the
top.

| Badge | Claim | Basis |
|---|---|---|
| **Artifacts Available** | **Claimed** | Deposited in Zenodo, a permanent archive, with a concept DOI and a version DOI per release. |
| **Artifacts Evaluated — Functional** | **Claimed** | Documented, complete and it runs: one command, a locked environment, a passing test suite, and 10 result files regenerating byte-identical from the committed code. |
| **Artifacts Evaluated — Reusable** | **Claimed, with the weakness named** | Beyond functional: data dictionaries, a decision log, per-run provenance, CI. Against it, the repository is deliberately not installable, so building on `src.metadata` means working in this directory — see the FAIR4RS reusability verdict in `FAIR-ASSESSMENT.md`. |
| **Results Reproduced** | **Not claimed** | Requires an independent team to obtain the result using our artifacts. Nobody outside the author team has. |
| **Results Replicated** | **Not claimed** | Requires an independent team using artifacts they developed themselves. Not attempted. |

The two we do not claim are the two that are not ours to award. Everything
below them is, and a reader should hold us to all three.

## Workflow maturity: five indicators

A result is judged by its validity; a workflow can be judged by its
maturity. Five indicators, each stated with how a stranger can check it
rather than with our opinion of it.

**There is no overall maturity score here**, for the same reason there is
no FAIR score: a single number hides the weakest part inside an average,
and the weakest part is the finding.

| Indicator | Verdict | How a stranger can tell |
|---|---|---|
| **Documented** | **pass** | `README.md` states the question, the parameters, the environment, the command, the thresholds, the period covered and the limitations. `DECISIONS.md` records the choices made, with what else was defensible at each. Every column of every CSV is defined. |
| **Modular** | **pass** | `src/metadata` splits into six modules each with one job — `augmenter`, `skeleton`, `coco`, `jsonld`, `vocab`, `types` — and the Makefile encodes the import graph precisely enough that editing `coco.py` re-runs E3 alone while `jsonld.py` re-runs E1, E2 and E3. |
| **Validated** | **pass** | Checks are built into the workflow, not done once by eye: every record is validated against vendored SHACL shapes; `make check-dictionaries` validates every CSV against its declared schema; `tests/test_corpus_hygiene.py` fails if a credential reaches the corpus. The workflow stops on bad input rather than warning in a log nobody reads. |
| **Logged** | **pass** | Every run writes counts in, counts out and what was dropped. E1 prints its exclusions by name and records `n_excluded_unmeasurable` as a column rather than silently shrinking a denominator. Every run also writes a provenance record. |
| **Tested by others** | **fail** | **No reproduction report by anyone outside the author team exists.** This is recorded as a failure rather than softened, because the indicator asks a question with one answer and ours is no. |

### The "Tested by others" failure, and the one walk that has happened

The gates in this file are self-run, which is not what this indicator
asks for.

One end-to-end reproduction has been done, by the author team, on E1.
It is recorded here as self-run and **not** as independent verification:

| Step | Outcome |
|---|---|
| **Obtain** | Repository at v2.0.0, corpus committed as a snapshot with `retrieved_at` per record. No fetch needed. |
| **Rebuild** | `python -m pip install -r requirements.lock`, Python 3.11.7. |
| **Run** | `make verify`, no manual step. |
| **Compare** | All 10 gated files byte-identical, by the exact rule stated above. |
| **Understand** | The exclusion rule for the two unmeasurable records is in `DECISIONS.md` and the count is a column in the table, so the denominator is explicable without reading the code. |

**A reproduction report is wanted.** The most useful part is what you
had to change to make it run. A report of a failed attempt is as useful
as a report of a successful one. Open an issue.

## Known gaps

- **The lock pins versions, not artefact hashes.** `--require-hashes`
  would additionally pin the exact bytes per package and per platform,
  defending against a release being replaced upstream. Producing that
  needs every candidate wheel and sdist hash for every pinned version,
  which is a `pip-compile --generate-hashes` job.
- **No container image.** The environment is declared and locked but
  not frozen into an image, so reproducing it depends on PyPI still
  serving those versions.
- **No independent reproduction.** Nobody outside the author team has
  rebuilt these tables.

## If a gate fails

In rough order of likelihood:

1. **Wrong Python.** `make env` prints the interpreter in use and
   whether it matches. Minor-version differences change dictionary
   ordering guarantees and `rdflib` behaviour.
2. **Wrong package versions.** `python -m eval.lock_requirements
   --check` names the package and both versions.
3. **A results file was edited by hand.** Gate 4 says which, and what
   the hash was.
4. **A genuine regeneration failure.** Gate 6 leaves the regenerated
   files in place, so `git diff eval/results/` shows exactly what
   changed. CI uploads that diff as an artifact.
