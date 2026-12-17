"""Generate and verify JSON Schemas for the corpus manifest and results CSVs.

    python -m eval.make_dictionaries          # write schemas, then verify
    python -m eval.make_dictionaries --check  # verify only, write nothing

The schemas are the machine-readable half of the data dictionaries in
`eval/corpus/manifest.dictionary.md` and `eval/results/DICTIONARY.md`.

Two modelling choices, stated because JSON Schema over CSV always
involves them:

1. A schema describes **one row after type coercion**, not the raw text
   of the file. `n_records` is an `integer`, not a string of digits.
2. A column whose empty cell carries meaning is typed as nullable, e.g.
   `["integer", "null"]`, and the empty string coerces to `null`. The
   dictionary says what each such null means; the schema only records
   that it is permitted.

Enumerations are **declared here, not inferred from the data.** Inferring
them would encode today's observations as tomorrow's constraints: a
column that happens to be all-zero in this corpus would reject a
legitimate non-zero value on the next harvest. Only domains that are
genuinely closed are enumerated.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CORPUS_DIR = REPO_ROOT / "eval" / "corpus"
RESULTS_DIR = REPO_ROOT / "eval" / "results"
SCHEMA_DIR = RESULTS_DIR / "schemas"

SCHEMA_VERSION = "https://json-schema.org/draft/2020-12/schema"

# The manifest's absence vocabulary, declared in one place and reused by
# the harvesters, the schema and the dictionaries.
from eval.manifest_sentinels import SENTINELS  # noqa: E402

# --- Closed domains, declared ------------------------------------------

SOURCES = [
    "catalogue.grumets.cat",
    "ceads-data-space.apps.bst2.paas.psnc.pl",
    "data.europa.eu",
    "dcat.agrospai.udl.cat",
    "sage-data-space.apps.bst2.paas.psnc.pl",
    "synthetic",
]
ORIGINS = ["real", "synthetic"]
OUTPUT_TYPES = ["ai_ready", "legacy"]
RICHNESS = ["minimal", "partial", "rich"]
YES_NO = ["yes", "no"]
STRATEGIES = ["augment", "regenerate_from_scratch"]
LOADERS = [
    "plain_json",
    "pycocotools_COCO",
    "pycocotools_COCOeval",
    "torchvision_CocoDetection",
]
CONCURRENCY = ["c1", "c10", "c50"]

# --- Column builders ---------------------------------------------------

def enum(values: list[str], desc: str) -> dict:
    return {"enum": list(values), "description": desc}


def count(desc: str, *, nullable: bool = False) -> dict:
    t = ["integer", "null"] if nullable else "integer"
    return {"type": t, "minimum": 0, "description": desc}


def rate(desc: str) -> dict:
    return {
        "type": "number", "minimum": 0.0, "maximum": 1.0, "description": desc,
    }


def ms(desc: str) -> dict:
    return {"type": "number", "minimum": 0.0, "description": desc}


def text(desc: str, *, nullable: bool = False) -> dict:
    t = ["string", "null"] if nullable else "string"
    return {"type": t, "description": desc}


def ident(desc: str) -> dict:
    return {"type": "string", "minLength": 1, "description": desc}


def absence_or(desc: str, absence_desc: str) -> dict:
    """A column that always carries either content or an absence token.

    The manifest has no empty cells. Where a value does not exist, one of
    the four tokens in `eval/manifest_sentinels.py` is written instead, so
    a reader can tell "does not apply" from "nobody looked". The schema
    therefore requires a non-empty string and enumerates the tokens, which
    is stricter and more useful to a consumer than permitting null.
    """
    return {
        "type": "string",
        "minLength": 1,
        "description": f"{desc} {absence_desc} Absence tokens: {', '.join(sorted(SENTINELS))}.",
        "$comment": "An empty string is invalid here; absence is written as a token.",
    }


SOURCE_COL = enum(SOURCES, "Catalogue host, or 'synthetic'. The only aggregation key; results are never pooled across these.")
ORIGIN_COL = {
    "type": "string",
    "description": "'real' or 'synthetic'. Carries both, '|'-joined, if a source ever spans origins.",
}

# --- Per-file specifications -------------------------------------------

SPECS: dict[str, dict] = {
    "manifest": {
        "path": CORPUS_DIR / "manifest.csv",
        "schema_path": CORPUS_DIR / "manifest.schema.json",
        "title": "Corpus manifest row",
        "description": "One harvested or generated record. See eval/corpus/manifest.dictionary.md.",
        "columns": {
            "id": ident("Stable record identifier; the join key for every results CSV."),
            "path": {"type": "string", "pattern": "^eval/corpus/", "description": "Repo-relative path to the record file."},
            "origin": enum(ORIGINS, "Harvested from a live catalogue, or generated here."),
            "source": SOURCE_COL,
            "richness_tier": enum(RICHNESS, "How much metadata the input carries. Not a quality filter."),
            "expected_path": enum(OUTPUT_TYPES, "Which augmentation path the record exercises."),
            "known_input_issues": absence_or(
                "Defects observed at harvest, ';'-separated. Carries four machine-read markers.",
                "'none observed' where nothing was detected.",
            ),
            "source_url": absence_or(
                "Retrieval URL, or a repo-relative path for synthetic records derived from a fixture.",
                "'not applicable' for generated records with no retrieval source.",
            ),
            "retrieved_at": absence_or(
                "Retrieval time, ISO 8601 with UTC offset.",
                "'not applicable' for generated records, which were never retrieved.",
            ),
        },
    },
    "e1_conformance": {
        "title": "E1 conformance aggregate row, as reported",
        "columns": {
            "output_type": enum(OUTPUT_TYPES, "Augmentation path that produced the validated output."),
            "source": SOURCE_COL,
            "origin": ORIGIN_COL,
            "n_records": count("The SCORED count: bucket size after unmeasurable records are removed."),
            "n_excluded_unmeasurable": count("Records excluded because the input expands to no RDF."),
            "n_conforming": count("Records whose output validates clean."),
            "conformance_rate": rate("n_conforming / n_records. Unmeasurable records are in neither term."),
            "n_records_with_warnings": count("Records with at least one SHACL warning."),
            "total_violations": count("Violation results across the bucket. Counts findings, not records."),
            "total_warnings": count("Warning results across the bucket."),
            "n_distinct_warning_shapes": count("Distinct shapes that produced a warning."),
        },
    },
    "e1_per_record": {
        "title": "E1 per-record row",
        "columns": {
            "id": ident("Manifest id."),
            "output_type": enum(OUTPUT_TYPES, "Augmentation path."),
            "origin": enum(ORIGINS, "As manifest."),
            "source": SOURCE_COL,
            "richness_tier": enum(RICHNESS, "As manifest."),
            "conforms": enum(YES_NO, "Whether the output validates clean."),
            "n_violations": count("Violation results on the output."),
            "n_warnings": count("Warning results on the output."),
            "n_input_violation_paths": count("Distinct paths the input already violated. Null means the input was not validated (every legacy row); distinct from 0, which means validated and clean.", nullable=True),
            "n_paths_added_by_augmenter": count("Paths on the output but not the input. The central E1 claim is that this is 0. Null where the input was not validated.", nullable=True),
            "n_paths_removed_by_augmenter": count("Paths on the input but not the output. NOT a repair figure.", nullable=True),
            "distinct_warning_shapes": text("';'-separated warning shape ids.", nullable=True),
            "first_violation": text("One violation for triage, chosen deterministically; blank nodes normalised to _:blank. Diagnostic only.", nullable=True),
            "error": text("Why the row was excluded. Null means processed normally.", nullable=True),
        },
    },
    "e1_violation_delta_by_source": {
        "title": "E1 violation delta row (the contribution claim)",
        "columns": {
            "source": SOURCE_COL,
            "n_records_checked": count("Rows where both input and output were validated."),
            "n_records_input_already_violating": count("Of those, how many arrived non-conformant."),
            "n_records_augmenter_added_a_path": count("THE CLAIM UNDER TEST. Expected 0."),
            "total_paths_added": count("Sum of added path occurrences. Expected 0."),
            "total_paths_removed": count("Sum of removed path occurrences. Do NOT read as repair; mixes improvement with intentional distribution replacement."),
            "paths_added": text("'<IRI> (<n>); ...', descending count then IRI.", nullable=True),
            "paths_removed": text("Same format. Stable ordering, so the file is byte-reproducible.", nullable=True),
        },
    },
    "e1_violation_taxonomy_by_source": {
        "title": "E1 violation taxonomy row",
        "columns": {
            "source": SOURCE_COL,
            "shape_id": ident("SHACL shape node IRI that reported the violation."),
            "path": text("Property path the violation is on.", nullable=True),
            "count": count("Violation results for this (source, shape, path)."),
            "n_records_affected": count("Distinct records contributing to count. Always <= count."),
            "representative_message": text("One validator message, truncated to 240 chars. Most frequent, ties alphabetical. Illustrative, not exhaustive.", nullable=True),
        },
    },
    "e1_warning_taxonomy": {
        "title": "E1 warning taxonomy row",
        "description": "Intentionally empty in this corpus: zero SHACL warnings. The file is written anyway so 'no warnings' is a recorded observation.",
        "columns": {
            "shape_id": ident("SHACL shape node IRI."),
            "count": count("Warning results for this shape."),
            "representative_message": text("One validator message.", nullable=True),
        },
    },
    "e1_warning_taxonomy_by_source": {
        "title": "E1 warning taxonomy row, per source",
        "description": "Intentionally empty in this corpus: zero SHACL warnings.",
        "columns": {
            "source": SOURCE_COL,
            "shape_id": ident("SHACL shape node IRI."),
            "count": count("Warning results."),
            "n_records_affected": count("Distinct records affected."),
            "representative_message": text("One validator message.", nullable=True),
        },
    },
    "e2_zeroloss": {
        "title": "E2 zero-loss aggregate row, as reported",
        "columns": {
            "source": SOURCE_COL,
            "origin": ORIGIN_COL,
            "strategy": enum(STRATEGIES, "'augment' is the contribution; 'regenerate_from_scratch' is the baseline."),
            "n_records": count("Records in the bucket."),
            "client_triples_in_total": count("Client triples presented."),
            "preserved_total": count("Client triples surviving in the output."),
            "lost_total": count("Client triples absent, INCLUDING intentional replacements."),
            "mean_preservation_rate": rate("Mean of per-record rates, NOT preserved_total/client_triples_in_total. Records weighted equally."),
            "min_preservation_rate": rate("Minimum per-record rate in the bucket."),
            "max_preservation_rate": rate("Maximum per-record rate in the bucket."),
        },
    },
    "e2_per_record": {
        "title": "E2 per-record row",
        "description": "166 records x 2 strategies. The 5 manifest records absent are the 3 legacy rows and the 2 unmeasurable ones, none of which has a client graph to preserve.",
        "columns": {
            "id": ident("Manifest id."),
            "origin": enum(ORIGINS, "As manifest."),
            "source": SOURCE_COL,
            "richness_tier": enum(RICHNESS, "As manifest."),
            "strategy": enum(STRATEGIES, "As above."),
            "client_triples_in": count("Client triples presented for this record."),
            "preserved": count("Client triples surviving. preserved + lost == client_triples_in."),
            "lost": count("Client triples absent from the output."),
            "preservation_rate": rate("preserved / client_triples_in."),
            "lost_predicates": text("';'-separated predicate IRIs that did not survive.", nullable=True),
            "custom_pass_through": text("'yes', 'n/a', or 'no (<n> missing: ...)'. 'n/a' means the record carries no custom predicates, distinct from a passed check.", nullable=True),
            "error": text("Augmentation error. Null means none.", nullable=True),
        },
    },
    "e3_coco_compat": {
        "title": "E3 COCO compatibility row, as reported",
        "columns": {
            "sample_id": ident("COCO sample identifier."),
            "loader": enum(LOADERS, "Unmodified third-party loader. Nothing is patched."),
            "parses_without_error": enum(YES_NO, "Loader accepted the file."),
            "standard_fields_accessible": enum(YES_NO, "Standard COCO fields readable after load."),
            "semantic_uri_preserved_or_ignored": enum(YES_NO, "The additive extension survived or was ignored, never caused a failure."),
            "diagnostic": text("Failure detail. Null means none.", nullable=True),
        },
    },
    "e3_semantic_roundtrip": {
        "title": "E3 semantic URI round-trip row",
        "columns": {
            "sample_id": ident("COCO sample identifier."),
            "theme_uris": count("AGROVOC theme URIs on the JSON-LD side."),
            "semantic_uris": count("semantic_uri values on the COCO side."),
            "intersection": count("URIs present on both sides."),
            "set_equal": enum(YES_NO, "Whether the two URI sets match exactly."),
            "missing_in_coco": text("Theme URIs absent from the COCO file.", nullable=True),
            "extra_in_coco": text("semantic_uri values with no matching theme.", nullable=True),
        },
    },
    "e4_augment_cost": {
        "title": "E4 augmentation cost row",
        "columns": {
            "pad_predicates": count("Synthetic predicates added to vary input size."),
            "input_triples_approx": count("Resulting approximate triple count."),
            "n_runs": count("Repeats at this size."),
            "p50_ms": ms("Median augmentation wall time."),
            "p95_ms": ms("95th percentile."),
            "p99_ms": ms("99th percentile."),
            "min_ms": ms("Fastest run."),
            "max_ms": ms("Slowest run."),
        },
    },
    "e4_latency": {
        "title": "E4 end-to-end latency row",
        "description": "NOT reproducible from this repository: measured against a running HTTP service that is deliberately not published here.",
        "columns": {
            "concurrency": enum(CONCURRENCY, "Concurrent clients."),
            "n_requests": count("Requests issued."),
            "p50_ms": ms("Median response time."),
            "p95_ms": ms("95th percentile."),
            "p99_ms": ms("99th percentile."),
            "failures": count("Failed requests."),
        },
    },
}


def build_schema(name: str, spec: dict) -> dict:
    props = spec["columns"]
    required = [
        c for c, s in props.items()
        if "null" not in (s.get("type") if isinstance(s.get("type"), list) else [])
    ]
    schema = {
        "$schema": SCHEMA_VERSION,
        "$id": f"https://github.com/radum-tix/geodcat-augmentation-eval/eval/results/schemas/{name}.schema.json",
        "title": spec["title"],
        "type": "object",
        "properties": props,
        "required": required,
        "additionalProperties": False,
    }
    if spec.get("description"):
        schema["description"] = spec["description"]
    return schema


def coerce(value: str, spec: dict):
    """Coerce one CSV cell per its declared type. '' becomes null."""
    types = spec.get("type")
    types = types if isinstance(types, list) else ([types] if types else [])
    if value == "":
        if "null" in types:
            return None
        return ""
    if "integer" in types:
        return int(value)
    if "number" in types:
        return float(value)
    if "boolean" in types:
        return {"true": True, "false": False}[value.strip().lower()]
    if "enum" in spec or "string" in types or not types:
        return value
    return value


def verify(name: str, spec: dict, schema: dict) -> list[str]:
    """Validate the CSV against the schema. Returns a list of problems."""
    csv_path = spec.get("path") or RESULTS_DIR / f"{name}.csv"
    if not csv_path.exists():
        return [f"{name}: CSV missing at {csv_path}"]
    problems: list[str] = []
    with csv_path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        header = reader.fieldnames or []
        declared = list(spec["columns"])
        if header != declared:
            problems.append(
                f"{name}: header mismatch\n    file:     {header}\n    declared: {declared}"
            )
            return problems
        for i, row in enumerate(reader, start=2):
            for col, cspec in spec["columns"].items():
                raw = row[col]
                try:
                    val = coerce(raw, cspec)
                except (ValueError, KeyError):
                    problems.append(f"{name}:{i} {col}={raw!r} not coercible to {cspec.get('type')}")
                    continue
                if "enum" in cspec and val is not None and val not in cspec["enum"]:
                    problems.append(f"{name}:{i} {col}={val!r} not in declared enum")
                if val is None and col in schema["required"]:
                    problems.append(f"{name}:{i} {col} is empty but declared required")
                t = cspec.get("type")
                t = t if isinstance(t, list) else ([t] if t else [])
                if "integer" in t and isinstance(val, int) and "minimum" in cspec and val < cspec["minimum"]:
                    problems.append(f"{name}:{i} {col}={val} below minimum {cspec['minimum']}")
                if "number" in t and isinstance(val, float):
                    if "minimum" in cspec and val < cspec["minimum"]:
                        problems.append(f"{name}:{i} {col}={val} below minimum")
                    if "maximum" in cspec and val > cspec["maximum"]:
                        problems.append(f"{name}:{i} {col}={val} above maximum")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="verify only; write nothing")
    args = ap.parse_args()

    SCHEMA_DIR.mkdir(parents=True, exist_ok=True)
    all_problems: list[str] = []
    for name, spec in SPECS.items():
        schema = build_schema(name, spec)
        target = spec.get("schema_path") or SCHEMA_DIR / f"{name}.schema.json"
        if not args.check:
            target.write_text(
                json.dumps(schema, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            print(f"  → {target.relative_to(REPO_ROOT)}")
        all_problems.extend(verify(name, spec, schema))

    print()
    if all_problems:
        print(f"{len(all_problems)} problem(s):")
        for p in all_problems:
            print(f"  {p}")
        return 1
    print(f"all {len(SPECS)} CSVs match their declared schema")
    return 0


if __name__ == "__main__":
    sys.exit(main())
