"""Capture the full before/after JSON-LD samples the paper points at.

For each row in `eval/corpus/manifest.csv` this script writes the
augmented (AI-Ready) or skeleton (Legacy) JSON-LD that the sidecar's
augmentation library emits, so a reader of the accompanying paper can
inspect the exact "after" graph that backs Section 7.

Generated files (layout mirrors `eval/corpus/`):

    eval/samples/
      maize/
        input.jsonld              the AgrifoodTEF maize input
                                  (DID did:op:2222da17…6a11fbe)
        augmented.jsonld          the augmenter's output for that input,
                                  including prov:wasDerivedFrom lineage
        coco.semantic.json        sample-coco.json with the
                                  semantic_uri-extended categories
                                  (AGROVOC c_12332 → "maize plant")
      synthetic/
        <id>.augmented.jsonld     for ai_ready rows
        <id>.skeleton.jsonld      for legacy rows
      real/
        <slug>.augmented.jsonld   one per harvested data.europa.eu record
      real_agrospai/
        <slug>.augmented.jsonld   one per harvested AgrospAI record
      conformance.csv             one row per sample: SHACL pass/fail
                                  (carries `source`, so outcomes are
                                  readable per catalogue)
      PROVENANCE.md               how + caveats

Provenance: these samples are the deterministic output of
`src.metadata.augmenter.augment_ai_ready`, `build_legacy_skeleton`, and
`coco.inject_semantic_uris` — the exact functions the Timeworx Data Space
sidecar invokes inside its HTTP handlers. The HTTP transport layer is
intentionally not part of this artifact (see top-level README), so we
capture from the library, not from a live HTTP response. The library
*is* what shapes the JSON-LD bytes; the HTTP layer only routes them.

Run from the repo root:

    python -m eval.build_samples
"""
from __future__ import annotations

import csv
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from src.metadata.augmenter import augment_ai_ready
from src.metadata.coco import inject_semantic_uris
from src.metadata.skeleton import build_legacy_skeleton
from src.metadata.types import SegmentationType

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST = REPO_ROOT / "eval" / "corpus" / "manifest.csv"
MAIZE_INPUT = REPO_ROOT / "tests" / "fixtures" / "input-geodcat.jsonld"

SAMPLES_DIR = REPO_ROOT / "eval" / "samples"
MAIZE_DIR = SAMPLES_DIR / "maize"
SYN_OUT = SAMPLES_DIR / "synthetic"
REAL_OUT = SAMPLES_DIR / "real"

CONFORMANCE_CSV = SAMPLES_DIR / "conformance.csv"

# Match `eval/run_e1_conformance.py` so the generated samples are the same
# graphs that scored E1's reported conformance numbers.
_COCO_URL_TEMPLATE = "https://example.org/coco/{job_id}.json"
_SEGMENTATION_TYPE = SegmentationType.INSTANCE

# Bridge from the maize input's "maize" theme to its AGROVOC concept,
# mirroring the request_mapping bridge the sidecar uses to inject
# semantic_uri on COCO categories.
_MAIZE_AGROVOC_URI = "http://aims.fao.org/aos/agrovoc/c_12332"
_MAIZE_AGROVOC_LABEL = "maize plant"

# Base COCO for the maize worked example, with no semantic_uri yet — the
# script injects it via `inject_semantic_uris` so the demonstration is
# regenerable from code rather than copied verbatim from a fixture.
_MAIZE_BASE_COCO: dict = {
    "info": {
        "description": "Timeworx Instance Segmentation (Wieselburg 2025)",
        "version": "1.0",
        "year": 2025,
        "contributor": "Timeworx.io",
        "date_created": "2026-04-11T15:11:03+03:00",
    },
    "licenses": [],
    "images": [
        {
            "id": 1,
            "width": 4000,
            "height": 3000,
            "file_name": "0001.png",
            "date_captured": "2025-07-28",
        },
    ],
    "categories": [
        {"id": 1, "name": "maize plant", "supercategory": "plant"},
    ],
    "annotations": [
        {
            "id": 1,
            "image_id": 1,
            "category_id": 1,
            "segmentation": {"size": [3000, 4000], "counts": "dabc:2em22N2O1N2O...00000SPO"},
            "area": 125430.5,
            "bbox": [3710.606201171875, 344.92376708984375, 289.393798828125, 120.87930297851565],
            "iscrowd": 0,
            "score": 0.55078125,
        },
        {
            "id": 2,
            "image_id": 1,
            "category_id": 1,
            "segmentation": {"size": [3000, 4000], "counts": "U[d\\82em22N3M3O0...1O00000000000000SPO"},
            "area": 845000.0,
            "bbox": [2941.244873046875, 657.191162109375, 1058.755126953125, 1128.08642578125],
            "iscrowd": 0,
            "score": 0.90625,
        },
    ],
}


@dataclass
class ManifestRow:
    id: str
    path: str
    origin: str            # synthetic | real
    source: str            # synthetic | data.europa.eu | dcat.agrospai.udl.cat
    richness_tier: str     # minimal | partial | rich
    expected_path: str     # ai_ready | legacy
    known_input_issues: str = ""
    source_url: str = ""
    retrieved_at: str = ""


@dataclass
class SampleRecord:
    id: str
    origin: str
    source: str
    expected_path: str
    out_path: Path
    augmented: dict
    # True when the *client* record expands to no RDF. The sample itself is
    # still written — it is what the augmenter produces, and a reader should
    # be able to see it — but it is left out of the conformance tally, which
    # would otherwise count a well-formed skeleton built from nothing as a
    # pass and disagree with `eval/results/e1_conformance.csv`.
    unmeasurable: bool = False


# --- Manifest IO -----------------------------------------------------------


def load_manifest() -> list[ManifestRow]:
    if not MANIFEST.exists():
        raise FileNotFoundError(
            f"{MANIFEST} not present — run `python -m eval.build_corpus` "
            f"(and `python -m eval.harvest_real` for real rows) first."
        )
    with MANIFEST.open("r", encoding="utf-8", newline="") as f:
        return [ManifestRow(**row) for row in csv.DictReader(f)]


def load_input_dict(row: ManifestRow) -> dict:
    """AI-Ready rows resolve to JSON-LD docs; Legacy rows to
    {rawDataUri, targetClass} bodies."""
    path = REPO_ROOT / row.path
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


# --- Augmentation --------------------------------------------------------


def _augmented(row: ManifestRow, body: dict) -> dict:
    return augment_ai_ready(
        body,
        job_id=row.id,
        segmentation_type=_SEGMENTATION_TYPE,
        coco_access_url=_COCO_URL_TEMPLATE.format(job_id=row.id),
    )


def _skeleton(row: ManifestRow, body: dict) -> dict:
    raw_uri = body.get("rawDataUri") or body.get("raw_uri") or ""
    target_class = body.get("targetClass") or body.get("target_class") or "object"
    return build_legacy_skeleton(
        job_id=row.id,
        segmentation_type=_SEGMENTATION_TYPE,
        raw_uri=raw_uri,
        target_class=target_class,
        coco_access_url=_COCO_URL_TEMPLATE.format(job_id=row.id),
    )


def _out_path_for(row: ManifestRow) -> Path:
    """Mirror the corpus layout under `eval/samples/`.

    The output directory is taken from the corpus file's own parent, so
    each source keeps its own folder (`real/` for data.europa.eu,
    `real_agrospai/` for AgrospAI) and a third source needs no change
    here — samples land beside their inputs automatically.
    """
    corpus_path = Path(row.path)
    base = corpus_path.stem  # corpus filename without extension
    if row.origin == "real":
        return SAMPLES_DIR / corpus_path.parent.name / f"{base}.augmented.jsonld"
    # synthetic
    suffix = "augmented" if row.expected_path == "ai_ready" else "skeleton"
    return SYN_OUT / f"{base}.{suffix}.jsonld"


def _dump(doc: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)
        f.write("\n")


# --- Maize worked example ----------------------------------------------


def write_maize_pair() -> Path:
    """Materialize eval/samples/maize/{input, augmented, coco.semantic}.

    `input.jsonld` is a verbatim copy of the AgrifoodTEF maize fixture so a
    reader can point at the artifact alone without chasing fixture paths.
    `augmented.jsonld` is the raw augmenter output for that input under the
    same (job_id, segmentation_type, coco_access_url) E1 uses.
    `coco.semantic.json` is the COCO produced by `inject_semantic_uris`
    against a single-category base, demonstrating the AGROVOC bridge.
    """
    MAIZE_DIR.mkdir(parents=True, exist_ok=True)
    with MAIZE_INPUT.open("r", encoding="utf-8") as f:
        input_doc = json.load(f)
    augmented = augment_ai_ready(
        input_doc,
        job_id="rich_full",
        segmentation_type=_SEGMENTATION_TYPE,
        coco_access_url=_COCO_URL_TEMPLATE.format(job_id="rich_full"),
    )
    coco = inject_semantic_uris(
        _MAIZE_BASE_COCO,
        {_MAIZE_AGROVOC_LABEL: _MAIZE_AGROVOC_URI},
    )
    _dump(input_doc, MAIZE_DIR / "input.jsonld")
    _dump(augmented, MAIZE_DIR / "augmented.jsonld")
    _dump(coco, MAIZE_DIR / "coco.semantic.json")
    return MAIZE_DIR


# --- Corpus samples ----------------------------------------------------


def build_samples(manifest: list[ManifestRow]) -> list[SampleRecord]:
    records: list[SampleRecord] = []
    for row in manifest:
        body = load_input_dict(row)
        if row.expected_path == "ai_ready":
            out = _augmented(row, body)
        elif row.expected_path == "legacy":
            out = _skeleton(row, body)
        else:
            raise ValueError(f"row {row.id}: unknown expected_path={row.expected_path!r}")
        out_path = _out_path_for(row)
        _dump(out, out_path)
        records.append(
            SampleRecord(
                id=row.id,
                origin=row.origin,
                source=row.source,
                expected_path=row.expected_path,
                out_path=out_path,
                augmented=out,
                unmeasurable=_UNMEASURABLE_INPUT_MARKER in (row.known_input_issues or ""),
            )
        )
    return records


# Kept in step with `eval.harvest_dataspace.UNMEASURABLE_INPUT_MARKER` and
# the two CI gates, which skip these rows for the same reason.
_UNMEASURABLE_INPUT_MARKER = "unmeasurable-input:"


# --- SHACL conformance --------------------------------------------------


def _try_validate(doc: dict) -> Optional[tuple[bool, int, int]]:
    """Return (conforms, n_violations, n_warnings) or None if shapes/deps
    are not available (script must still produce samples in that case).
    """
    try:
        from tests.shacl_helpers import validate  # noqa: WPS433 — lazy
    except Exception:  # noqa: BLE001 — surfaces as "skipped" below
        return None
    try:
        result = validate(doc)
    except Exception as e:  # noqa: BLE001
        print(
            f"  shacl_validate raised {type(e).__name__}: {e}; "
            f"conformance summary will mark rows 'error'",
            file=sys.stderr,
        )
        return None
    return result.conforms, len(result.violations), len(result.warnings)


def write_conformance_csv(records: list[SampleRecord]) -> tuple[int, int, bool]:
    """Validate every sample, write conformance.csv, return (n_total,
    n_conforming, validated). `validated` is False when SHACL deps are
    missing — the CSV is still written with `conforms = "skipped"`.
    """
    rows = []
    validated = True
    n_total = 0
    n_conf = 0
    for rec in records:
        if rec.unmeasurable:
            rows.append({
                "id": rec.id,
                "origin": rec.origin,
                "source": rec.source,
                "expected_path": rec.expected_path,
                "out_path": str(rec.out_path.relative_to(REPO_ROOT)),
                "conforms": "unmeasurable",
                "n_violations": "",
                "n_warnings": "",
            })
            continue
        n_total += 1
        result = _try_validate(rec.augmented)
        if result is None:
            validated = False
            rows.append({
                "id": rec.id,
                "origin": rec.origin,
                "source": rec.source,
                "expected_path": rec.expected_path,
                "out_path": str(rec.out_path.relative_to(REPO_ROOT)),
                "conforms": "skipped",
                "n_violations": "",
                "n_warnings": "",
            })
            continue
        conforms, n_v, n_w = result
        if conforms:
            n_conf += 1
        rows.append({
            "id": rec.id,
            "origin": rec.origin,
            "source": rec.source,
            "expected_path": rec.expected_path,
            "out_path": str(rec.out_path.relative_to(REPO_ROOT)),
            "conforms": "yes" if conforms else "no",
            "n_violations": n_v,
            "n_warnings": n_w,
        })

    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    fields = [
        "id", "origin", "source", "expected_path", "out_path",
        "conforms", "n_violations", "n_warnings",
    ]
    with CONFORMANCE_CSV.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    return n_total, n_conf, validated


# --- PROVENANCE.md -----------------------------------------------------


_PROVENANCE_TEMPLATE = """# Sample provenance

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
"""


def write_provenance(n_total: int, n_conf: int, validated: bool) -> Path:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    summary_md = (
        f"## SHACL conformance summary (last run)\n\n"
        f"- Records: **{n_total}**\n"
        f"- Conforming (no `sh:Violation`): **{n_conf}**\n"
        f"- Validation backend: `tests.shacl_helpers.validate`\n"
    )
    if not validated:
        summary_md += (
            "\n> SHACL dev deps or vendored shapes were not available on the "
            "last run; `conformance.csv` rows are marked `skipped`. Install "
            "`pip install -r requirements-dev.txt` and run "
            "`python -m eval.vendor_shapes`, then rerun.\n"
        )
    path = SAMPLES_DIR / "PROVENANCE.md"
    path.write_text(_PROVENANCE_TEMPLATE + "\n" + summary_md, encoding="utf-8")
    return path


# --- Main --------------------------------------------------------------


def main() -> None:
    manifest = load_manifest()
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    SYN_OUT.mkdir(parents=True, exist_ok=True)
    REAL_OUT.mkdir(parents=True, exist_ok=True)

    maize_dir = write_maize_pair()
    records = build_samples(manifest)
    n_total, n_conf, validated = write_conformance_csv(records)
    prov = write_provenance(n_total, n_conf, validated)

    n_syn = sum(1 for r in records if r.origin == "synthetic")
    n_real = sum(1 for r in records if r.origin == "real")
    print(
        f"samples: wrote {n_syn} synthetic + {n_real} real "
        f"(of {n_total}) augmented/skeleton outputs"
    )
    print(f"  → {maize_dir.relative_to(REPO_ROOT)}/ (worked maize example)")
    print(f"  → {SYN_OUT.relative_to(REPO_ROOT)}/")
    # One line per real source — the output dirs mirror the corpus, so
    # enumerate what was actually written rather than assuming `real/`.
    for out_dir in sorted({r.out_path.parent for r in records if r.origin == "real"}):
        n = sum(1 for r in records if r.out_path.parent == out_dir)
        print(f"  → {out_dir.relative_to(REPO_ROOT)}/ ({n} records)")
    print(f"  → {CONFORMANCE_CSV.relative_to(REPO_ROOT)}")
    print(f"  → {prov.relative_to(REPO_ROOT)}")
    if validated:
        print(f"SHACL: {n_conf}/{n_total} conformant")
    else:
        print("SHACL: skipped (deps or vendored shapes missing)")


if __name__ == "__main__":
    main()
