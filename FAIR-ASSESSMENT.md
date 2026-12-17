# FAIR self-assessment

Assessed by the author team for **v2.0.0, as prepared for deposit**.
Fifteen sub-principles, one at a time, with evidence.

**There is no score in this file, and no percentage**, and no tally of
how many verdicts are passes. A single number hides the weakest part
inside an average, and the weakest part is the finding.

Sub-principle wording is quoted verbatim from the published principles
(Wilkinson et al. 2016; GO FAIR Foundation).

Verdicts marked † concern the Zenodo record. They rest on the deposit
metadata this repository generates (`.zenodo.json`) and on how the
v1.0.4 record under the same concept DOI behaves, and should be
re-checked against the published v2.0.0 record.

---

## The asset

**GeoDCAT-AP augmentation evaluation framework and corpus**: code, a
169-record metadata corpus from six sources, vendored GeoDCAT-AP 3.0
SHACL shapes, four experiment runners, and the result tables behind the
evaluation section of the accompanying paper.

Concept DOI [`10.5281/zenodo.20598936`](https://doi.org/10.5281/zenodo.20598936).
Repository `github.com/radum-tix/geodcat-augmentation-eval`.

## Summary

The artifact is strongest where its subject is: interoperability and
provenance. The corpus is JSON-LD validated against vendored SHACL
shapes, every gated result file has a per-run record of the command,
commit, environment and input hashes, and the committed tables
regenerate byte-identical from the committed code.

It is weakest in what a Zenodo record can express. The record has one
licence field for a deposit whose licensing is deliberately not
uniform, the files inside it have no identifiers of their own, and the
paper it supports has no DOI to relate it to yet.

## The fifteen

### Findable

| Code | Requirement (verbatim) | Verdict | Evidence |
|---|---|---|---|
| **F1** | (Meta)data are assigned a globally unique and persistent identifier | **pass** † | Concept DOI `10.5281/zenodo.20598936`, and a version DOI per release, minted by Zenodo on publication. |
| **F2** | Data are described with rich metadata | **pass** † | Keywords, a structured description, nine creators with ORCIDs where they have one, resource type `Software`. The record count and per-source breakdown in the description are counted from `eval/corpus/manifest.csv`, and `make check-deposit` fails if they drift. |
| **F3** | Metadata clearly and explicitly include the identifier of the data they describe | **pass** † | The record states its own DOI and concept DOI. `CITATION.cff` carries `doi:` and an `identifiers:` block. |
| **F4** | (Meta)data are registered or indexed in a searchable resource | **partial** † | Zenodo registers each version with DataCite; the v1.0.4 record is findable there. We could not confirm indexing in a disciplinary aggregator: the OpenAIRE API paths we tried returned HTTP 405 and its search page served a bot-detection interstitial, which we did not try to bypass. |

### Accessible

| Code | Requirement (verbatim) | Verdict | Evidence |
|---|---|---|---|
| **A1** | (Meta)data are retrievable by their identifier using a standardised communications protocol | **pass** † | Plain HTTPS from the DOI; the Zenodo REST API returns the record as JSON. |
| **A1.1** | The protocol is open, free, and universally implementable | **pass** † | HTTPS and a REST JSON API. No proprietary client and no registration. |
| **A1.2** | The protocol allows for an authentication and authorisation procedure, where necessary | **not applicable** | The deposit is open, so no authentication is necessary. |
| **A2** | Metadata are accessible, even when the data are no longer available | **pass** † | Zenodo serves a tombstone page for a withdrawn record and preserves its metadata. The description states our own position as well: we will not request deletion of a published version, and a correction is published as a new version. |

### Interoperable

| Code | Requirement (verbatim) | Verdict | Evidence |
|---|---|---|---|
| **I1** | (Meta)data use a formal, accessible, shared, and broadly applicable language for knowledge representation | **pass** | The corpus is JSON-LD, validated as RDF against vendored GeoDCAT-AP 3.0 SHACL shapes. The deposit's own metadata is DataCite schema via Zenodo, plus `codemeta.json` and an RO-Crate with PROV-O lineage. |
| **I2** | (Meta)data use vocabularies that follow FAIR principles | **partial** | Resolvable namespaces throughout: DCMI Terms, DCAT, PROV-O, LOCN, SKOS, FOAF, AGROVOC concept URIs, and GeoDCAT-AP 3.0 as the profile. Two qualifications, below. |
| **I3** | (Meta)data include qualified references to other (meta)data | **partial** † | The records carry typed relationships such as `prov:wasDerivedFrom`. The deposit declares `isSupplementTo` the GitHub tree at v2.0.0 and `isDerivedFrom` each harvested catalogue. It cannot yet declare a relation to the paper, which has no DOI; the paper is named in the description and the relation is added on acceptance. |

**I2, first qualification.** The COCO extension adds a `semantic_uri`
field whose values are resolvable AGROVOC URIs. The key itself is local,
because MS COCO has no formal vocabulary to register a term in.

**I2, second qualification.** The synthetic records carry bespoke
predicates under the reserved `client.example` domain. They exist to
test that augmentation preserves terms it cannot interpret, and are not
a vocabulary offered for reuse.

**Also noted.** The dataset IRIs the augmenter mints
(`https://timeworx.io/datasets/…`) do not dereference to a metadata
record. They appear only in augmented output under `eval/samples/`, not
in the corpus, and resolving them is a matter for the platform rather
than for this artifact.

### Reusable

| Code | Requirement (verbatim) | Verdict | Evidence |
|---|---|---|---|
| **R1** | (Meta)data are richly described with a plurality of accurate and relevant attributes | **pass** | `eval/corpus/manifest.csv` records `source`, `source_url`, `retrieved_at` and `known_input_issues` per record, with absence written as one of four defined tokens. Data dictionaries define every column of the manifest and of every results CSV, and `make check-dictionaries` validates the files against their schemas. |
| **R1.1** | (Meta)data are released with a clear and accessible data usage license | **partial** † | In the repository the position is clear: `LICENSE-DATA` states one licence per artefact with SPDX identifiers, and `NOTICE` gives the per-source position and a contact for removal. Zenodo has a single licence field, which says `apache-2.0` and is right for the code only. The description carries the full position near the top and each deposited archive carries `LICENSE-DATA` and `NOTICE`, but a sentence is a weaker guarantee than a field. |
| **R1.2** | (Meta)data are associated with detailed provenance | **pass** | Per-run records in `eval/results/provenance/` give the command, timestamp, commit, environment, input hashes and the SHA-256 of every output, re-checked by `python -m eval.provenance --verify`. Vendored shapes are pinned by upstream URL, SHA-256 and timestamp. `retrieved_at` is recorded per corpus record. |
| **R1.3** | (Meta)data meet domain-relevant community standards | **pass** | GeoDCAT-AP 3.0 and DCAT-AP with the official SHACL shapes; MS COCO for annotations; PROV-O for lineage; `CITATION.cff` 1.2.0; JSON Schema 2020-12; Keep a Changelog; semantic versioning. |

**R1.1, one further point.** The maize worked example derives from a
`CC-BY-NC-4.0` asset, so parts of it are carved out of the CC-BY-4.0
grant, and the carve-out reaches the ten synthetic variants derived from
it. `LICENSE-DATA` section 5 and `NOTICE` say which elements;
`DECISIONS.md`, "The maize worked example carved out rather than
de-identified", records the alternative.

## Access

Open access is appropriate to this content. The corpus is public
catalogue metadata retrieved from unauthenticated endpoints, the code is
ours, and nothing here is personal data. `NOTICE` records the
redistribution position per source.

---

## FAIR4RS: the software side

Assessed separately because the statements differ, and named
`FAIR4RS Fn` / `FAIR4RS Rn` so they are not confused with the
sub-principles above. This section assesses against the changes FAIR4RS
makes to the original fifteen (Chue Hong et al. 2022) and does not quote
its statements.

| Aspect | Verdict | Evidence |
|---|---|---|
| **FAIR4RS F1.2**, distinct identifiers per version | **pass** † | One version DOI per release under the concept DOI. `CITATION.cff` asks readers to cite the version DOI for any reported number. |
| **FAIR4RS F1.1**, distinct identifiers per component | **partial** † | The Zenodo record holds one archive, the source tree, so the corpus and the results have no identifier of their own. Each is also attached to the GitHub release as its own archive, so it can be downloaded alone. |
| **Interoperability** | **pass** | JSON-LD in, GeoDCAT-AP 3.0 JSON-LD and MS COCO out, SHACL-validated. E3 shows the COCO extension loads in third-party tooling. |
| **Usability**, it executes | **pass** | `make verify` runs six gates from a locked environment, including byte-identical regeneration of the deterministic tables. |
| **Reusability**, it can be understood, modified, built on | **partial** | Apache-2.0, documented modules, a decision log. Against that, the repository is not an installable package, so building on `src.metadata` means working inside this directory, and there is no API documentation beyond docstrings. |
| **FAIR4RS R2**, qualified references to other software | **partial** | The vendored shapes are pinned by upstream URL, SHA-256 and timestamp. Dependencies are pinned by name and version in `requirements.lock` but without hashes, and `CITATION.cff` cites none of them. |
| **FAIR4RS R3**, domain-relevant community standards | **pass** | `CITATION.cff` 1.2.0, Keep a Changelog, semantic versioning, JSON Schema 2020-12, SPDX identifiers. |

## References

- Wilkinson, M. D. et al. (2016). The FAIR Guiding Principles for
  scientific data management and stewardship. *Scientific Data*
  3:160018. <https://doi.org/10.1038/sdata.2016.18>
- GO FAIR Foundation. *FAIR Principles.*
  <https://www.gofair.foundation/fair-principles>
- Barker, M. et al. (2022). Introducing the FAIR Principles for research
  software. *Scientific Data* 9:622.
  <https://doi.org/10.1038/s41597-022-01710-x>
- Chue Hong, N. P. et al. (2022). *FAIR Principles for Research Software
  (FAIR4RS Principles)*, version 1.0. Research Data Alliance.
  <https://doi.org/10.15497/RDA00068>
- Zenodo. *Policies.* <https://about.zenodo.org/policies/>
