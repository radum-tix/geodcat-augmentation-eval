# Sample provenance

These JSON-LD samples are the deterministic output of the sidecar's
**augmentation library** — specifically:

- `src.metadata.augmenter.augment_ai_ready` for AI-Ready inputs
- `src.metadata.skeleton.build_legacy_skeleton` for Legacy raw descriptors
- `src.metadata.coco.inject_semantic_uris` for the COCO `semantic_uri`
  extension (worked maize example only)

They are produced by `python -m eval.build_samples`, which walks
`eval/corpus/manifest.csv` and writes one output file per corpus row.

## How they were captured

The Timeworx Data Space sidecar (FastAPI app, HTTP routers, Timeworx
client, GCS gateway) is intentionally not part of this artifact (see the
top-level `README.md`, section "What this repository does *not*
contain"). The augmentation library shipped here is the same code the
sidecar wraps over HTTP — the HTTP layer routes and authenticates
requests, but the JSON-LD bytes are shaped by these library functions.

Capturing from the library rather than from a live HTTP response gives
us two things a reviewer can rely on:

1. **Determinism / regenerability.** A fresh clone + `python -m
   eval.build_samples` yields byte-identical samples. Live HTTP captures
   drift across runs (job UUIDs, signed staging URLs, timestamps).
2. **No credential surface.** No Timeworx tokens, signed-URL queries, or
   live endpoints land in the repo.

## Deterministic build parameters

For every row, the script supplies:

| Parameter | Value | Source of value |
|---|---|---|
| `job_id` | corpus row id | `eval/corpus/manifest.csv` |
| `segmentation_type` | `INSTANCE` | matches `eval/run_e1_conformance.py` |
| `coco_access_url` | `https://example.org/coco/{{job_id}}.json` | matches `eval/run_e1_conformance.py` |

These are the same values E1 used when it produced the reported
conformance numbers, so the per-row SHACL outcomes here line up with the
E1 totals.

## Layout

```
eval/samples/
├── maize/                              # the paper's worked example
│   ├── input.jsonld                    # AgrifoodTEF maize input
│   │                                   # (DID did:op:2222da17…6a11fbe)
│   ├── augmented.jsonld                # raw augmenter output, including
│   │                                   # prov:wasDerivedFrom lineage
│   └── coco.semantic.json              # COCO with AGROVOC c_12332
│                                       # injected on the "maize plant"
│                                       # category
├── synthetic/
│   ├── <id>.augmented.jsonld           # ai_ready synthetic rows
│   └── <id>.skeleton.jsonld            # legacy synthetic rows
├── real/
│   └── <slug>.augmented.jsonld         # one per data.europa.eu record
├── real_agrospai/
│   └── <slug>.augmented.jsonld         # one per AgrospAI record
├── conformance.csv                     # SHACL pass/fail per sample,
│                                       # with a `source` column
└── PROVENANCE.md                       # this file
```

The `conformance.csv` summary is produced by piping each generated
sample through `tests.shacl_helpers.validate()`, the same helper E1
uses. Rows show `skipped` when the SHACL dev deps (`pyshacl`, `rdflib`)
or the vendored shapes are not available — see
`eval/README.md` Task 2 for how to vendor the shapes.

## Relationship to existing fixtures

`tests/fixtures/output-geodcat.jsonld` is the **narrative-prose**
output fixture (with the paper's domain-edited title and description).
Unit tests depend on its shape and we leave it alone.
`eval/samples/maize/augmented.jsonld` is the **raw augmenter output** —
title and description come straight from the augmenter's rule
(`"AgrifoodTEF: Time series of maize images (RGB) — Instance
Segmentation"`) rather than the curated narrative form. The paper
points readers at `eval/samples/maize/` so the "after" the reader sees
is the captured library output, not the prose version.

## SHACL conformance summary (last run)

- Records: **169**
- Conforming (no `sh:Violation`): **94**
- Validation backend: `tests.shacl_helpers.validate`
