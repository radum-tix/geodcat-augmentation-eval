# Decision log

Each entry records **what we chose**, **what else was defensible**,
**why this one**, and **what difference it makes**. Where a decision is
visible in code, the file is named.

Entries are grouped by topic. Other files refer to an entry by its
heading, not its number.

---

## Evaluation

### 1. Conformance reported per source, never pooled

- **Chosen.** Every E1 and E2 aggregate is keyed on the manifest's
  `source` column.
- **Also defensible.** One headline rate over all real records.
- **Why this one.** A pooled rate is an average over whichever
  harvesters contributed most records. With 6, 12, 40, 50 and 50
  records it would describe our sampling, not the system.
- **Difference it makes.** v1.x reported `ai_ready / real` as 50/50,
  which was data.europa.eu alone. The per-source table shows rates from
  0.000 to 1.000, which is why v2.0.0 is a MAJOR version.

### 2. Record exclusion as a reported category, not a silent drop

- **Chosen.** A record whose input expands to no RDF is excluded from
  numerator and denominator and counted in `n_excluded_unmeasurable`,
  declared per row with an `unmeasurable-input:` marker.
  `eval/run_e1_conformance.py`.
- **Also defensible.** Count them as non-conformant.
- **Why this one.** They do not fail validation; they cannot be
  validated. An empty graph satisfies every shape, so scoring them
  either way reports a number for a record the experiment cannot assess.
- **Difference it makes.** E1 is reported over 169 of 171 records, with
  the 2 exclusions visible in the table.

### 3. SAGE's 50 chosen round-robin across participants, not as a prefix

- **Chosen.** Round-robin across participants by sorted identifier.
  `eval/harvest_dataspace.py`, `_selection`.
- **Also defensible.** Take the first 50 the catalogue returns.
- **Why this one.** The catalogue orders participants differently on
  every call (two fetches of 50 overlapped in 2 records), so a prefix is
  not reproducible. And 210 of the 244 offered datasets come from two
  virtual test participants, so a prefix would mostly be one of them.
- **Difference it makes.** The 50 are reproducible for a given
  catalogue state and spread across participants. The rule reads no
  record content. The cap itself is arbitrary and stated as a limitation.

### 4. Credentials redacted in place rather than the record dropped

- **Chosen.** Blank the signing values of the one presigned URL and
  keep the record, marked `redacted-credential:`.
  `eval/harvest_dataspace.py`, `_redact_signing_params`.
- **Also defensible.** Drop the record.
- **Why this one.** Dropping it would change the CEADS denominator for
  a reason unrelated to its metadata.
- **Difference it makes.** The committed record carries
  `REDACTED-BY-HARVESTER` where the signing values were. No measurement
  moves, because a literal is still a literal.

### 5. `@base` pinned to the catalogue endpoint at harvest time

- **Chosen.** Inject `@base` into the saved document's context.
  `eval/harvest_dataspace.py`.
- **Also defensible.** Save the document as served.
- **Why this one.** The connector emits bare asset identifiers as
  `@id`, which JSON-LD resolves against the document's URL. A saved file
  has lost that URL, so every IRI, and every result file, would depend
  on the local checkout path.
- **Difference it makes.** The IRIs are the ones the document had when
  served, and results do not depend on where the repository sits.

### 6. `prov:wasDerivedFrom` appended, not assigned

- **Chosen.** Add our lineage node and keep any the client already
  stated. `src/metadata/augmenter.py`.
- **Also defensible.** Assign ours, so the predicate has one value.
- **Why this one.** A client's own lineage statement is client
  metadata, and the augmenter must not overwrite client metadata.
- **Difference it makes.** Two SAGE records keep the only provenance
  they carried. Every other record is unaffected.

### 7. Samples captured from the library, not over HTTP

- **Chosen.** `eval/build_samples.py` calls the augmentation library
  directly. `eval/samples/PROVENANCE.md`.
- **Also defensible.** Capture HTTP responses from the running sidecar.
- **Why this one.** The sidecar service is not part of this artifact,
  so an HTTP capture could not be regenerated from it.
- **Difference it makes.** Samples regenerate identically from a clean
  clone. They say nothing about transport-level behaviour.

### 8. Absence written as a token, not left as an empty cell

- **Chosen.** Four tokens (`not applicable`, `none observed`,
  `none stated`, `not found`), defined in `eval/manifest_sentinels.py`.
  The manifest has no empty cells.
- **Also defensible.** Leave cells empty and document what empty means.
- **Why this one.** An empty cell cannot distinguish "does not apply"
  from "the source stated nothing" from "nobody looked".
- **Difference it makes.** The distinction travels with the file, and
  the manifest schema requires a value in every column.

### 9. E1 output made deterministic by stable sorting, not by dropping the columns

- **Chosen.** Sort ties by key and normalise blank-node labels in the
  per-record triage columns. `eval/run_e1_conformance.py`.
- **Also defensible.** Drop the diagnostic columns, which no reported
  number depends on.
- **Why this one.** Those columns are what make a failure diagnosable
  by someone who did not write the code.
- **Difference it makes.** The E1 files are byte-stable across runs,
  which is what makes the regeneration check possible.

---

## Licensing

### 10. One licence per artefact, with no licence asserted over harvested records

- **Chosen.** `Apache-2.0` for code, `CC-BY-4.0` for our own data
  contributions, `CC0-1.0` for the corpus manifest, and no licence
  asserted over harvested records. `LICENSE-DATA`.
- **Also defensible.** A blanket "the data is CC-BY-4.0", which is what
  v1.x said.
- **Why this one.** We cannot license what we do not own. Most
  harvested records state no licence, and republishing them under
  CC-BY-4.0 would assert a grant on their publishers' behalf.
- **Difference it makes.** A reuser gets an accurate answer per file.
  `NOTICE` gives the position per source.

### 11. The maize worked example carved out rather than de-identified

- **Chosen.** Keep the example and carve its upstream-derived elements
  out of the CC-BY-4.0 grant. The upstream asset is CC-BY-NC-4.0;
  `NOTICE` and `LICENSE-DATA` section 5 say so.
- **Also defensible.** Replace the upstream-derived literals with
  synthetic ones. E1 to E3 were re-run on de-identified copies and every
  figure came out identical, so that option costs nothing numerically.
- **Why this one.** The example's value in the paper is that it is a
  real asset from the data space under study.
- **Difference it makes.** A commercial reuser must respect the
  carve-out. The upstream asset is currently published as
  `did:ope:88a9d7f8554e4cd2f051c178b5406a1ffc52694d831e2378b52c62274aee1f8a`
  (it was `did:op:2222da17…` when the fixture was derived) and stated
  CC-BY-NC-4.0 when checked on 2026-12-13.

---

## Reproducibility and release

### 12. Provenance recorded per run, not per output file

- **Chosen.** One record per runner under `eval/results/provenance/`,
  listing every file the run wrote with its SHA-256, plus the command,
  commit, environment and input hashes. `eval/provenance.py`.
- **Also defensible.** One record per results file.
- **Why this one.** A run is the unit that happened. Per-file records
  would repeat the same commit and environment many times over.
- **Difference it makes.** `python -m eval.provenance --verify` detects
  a results file edited after its run.

### 13. CI gates on regeneration, not only on a passing test suite

- **Chosen.** `make verify` and `.github/workflows/verify.yml` re-run
  the deterministic experiments and byte-compare what they write with
  what is committed. `eval/check_regeneration.py`.
- **Also defensible.** Run `pytest` and stop.
- **Why this one.** A passing test suite says the code is consistent.
  It does not say the committed tables came out of that code.
- **Difference it makes.** Which files are gated is read from the
  provenance records, and the files no gate covers (E4) are listed on
  every run.

### 14. A version lock, platform-specific, with platform differences reported rather than enforced

- **Chosen.** `requirements.lock` pins the full dependency closure as
  resolved on the machine that produced the committed results.
  `lock_requirements --check` fails on a missing or different pinned
  version and reports anything extra the local platform needs.
- **Also defensible.** `pip freeze`, hash-pinning, or one lock per
  platform.
- **Why this one.** An exact cross-platform lock is not obtainable:
  `torch` needs nothing further on macOS arm64 and pulls CUDA wheels on
  Linux.
- **Difference it makes.** The lock is one machine's closure and says
  so. Package hashes are not pinned; `REPRODUCIBILITY.md` lists that as
  a known gap.

### 15. `make perf` is deliberately not part of `make results`

- **Chosen.** `make results` runs the deterministic experiments. E4
  has its own target.
- **Also defensible.** One target that rebuilds everything the paper
  reports.
- **Why this one.** E4 is wall-clock timing. Folding it in would
  rewrite numbers no gate can check, for someone who only meant to
  confirm the paper.
- **Difference it makes.** `make verify` changes no committed number.

### 16. The E4 files get no lineage in the RO-Crate rather than a synthesised one

- **Chosen.** Result files with a provenance record get
  `prov:wasGeneratedBy`. The E4 files get none, with a description
  saying why. `eval/make_ro_crate.py`.
- **Also defensible.** Describe the E4 runs too, since they happened.
- **Why this one.** The E4 latency numbers came from a sidecar service
  this repository does not contain. Lineage a reader cannot re-run is
  not worth encoding for tools that will not read the caveat.
- **Difference it makes.** Following `wasGeneratedBy` in the crate
  always lands on a run that can be repeated here.

### 17. v2.0.0 in the same Zenodo record, not a new deposit

- **Chosen.** A new version under concept DOI
  `10.5281/zenodo.20598936`.
- **Also defensible.** A new record, since the corpus and the E1 table
  both changed.
- **Why this one.** Zenodo DOIs cannot be withdrawn, so a new record
  would leave two records for one work with nothing saying which
  supersedes which.
- **Difference it makes.** One work with an ordered version history.
  `CHANGELOG.md` states that E1 is not comparable across the MAJOR
  boundary.

### 18. Deposit metadata generated from the repository, not typed into the form

- **Chosen.** `.zenodo.json`, `codemeta.json` and
  `ro-crate-metadata.json` are generated from `CITATION.cff` and the
  manifest, and `make check-deposit` fails when they disagree.
- **Also defensible.** Fill the Zenodo form by hand once per release.
- **Why this one.** The v1.x description kept the first release's
  record count through every later one. A hand-typed value has no
  reader to notice.
- **Difference it makes.** The description is more mechanical in tone,
  and it cannot drift from the corpus.

### 19. The Zenodo licence field stays `apache-2.0`, with the caveat in the description

- **Chosen.** `license: apache-2.0`, with a licensing paragraph near
  the top of the description giving the per-artefact position.
- **Also defensible.** `other-open`, or a separate record for the
  corpus.
- **Why this one.** `other-open` tells a reader nothing and hides the
  one licence that is unambiguous. Two records would split one work.
- **Difference it makes.** The field is right for the code only, and
  `FAIR-ASSESSMENT.md` records R1.1 as partial for that reason.

### 20. Zenodo holds the source archive; the corpus and results archives go on the GitHub release

- **Chosen.** The Zenodo record holds one file, the source zipball the
  GitHub integration produces, which contains the corpus and the
  results. `make deposit` builds a corpus archive and a results archive
  and both are attached to the GitHub release. Each carries
  `LICENSE-DATA`, `NOTICE`, `LICENSE`, `CITATION.cff` and `README.md`.
- **Also defensible.** Uploading the two archives to the Zenodo record
  as files of their own, with the GitHub integration switched off.
- **Why this one.** The integration publishes the record when the
  release is published, and files cannot be added to a published
  record. Keeping it deposits every version under the concept DOI the
  same way.
- **Difference it makes.** A reader who wants the corpus or the tables
  alone gets them from the GitHub release; the copy Zenodo preserves is
  the whole source tree. The archives are byte-reproducible, so their
  recorded hashes can be recomputed.

### 21. No score, and no tally of verdicts either

- **Chosen.** `FAIR-ASSESSMENT.md` gives a verdict with evidence per
  sub-principle and no aggregate.
- **Also defensible.** Report how many passed.
- **Why this one.** The weakest sub-principle is the finding, and a
  count hides it.
- **Difference it makes.** A reader has to read the table. The same
  rule applies to the maturity indicators in `REPRODUCIBILITY.md`.

### 22. "Tested by others" recorded as a failure, and our own walk labelled as ours

- **Chosen.** The indicator is recorded as **fail**, and the one
  end-to-end reproduction that exists is labelled as self-run.
- **Also defensible.** Count our own run.
- **Why this one.** The indicator asks whether somebody other than the
  authors has run the work, and nobody has.
- **Difference it makes.** `REPRODUCIBILITY.md` asks for a
  reproduction report.

### 23. The artifact names its own experiments, not the paper's table numbers

- **Chosen.** Files here refer to experiments (E1 to E4) and result
  files. The mapping to the paper's tables is in one paragraph of
  `REPRODUCIBILITY.md`.
- **Also defensible.** Use the paper's table numbers throughout.
- **Why this one.** Table numbers move whenever the manuscript is
  revised. Experiment identifiers do not.
- **Difference it makes.** One paragraph to update when the paper
  changes.
