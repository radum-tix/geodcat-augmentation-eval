"""Experiment E1 — SHACL conformance against GeoDCAT-AP 3.0.

For each manifest row, route to the *real* augmenter or skeleton builder,
parse the JSON-LD output into rdflib, validate against the vendored shapes,
and record violations + warnings. Aggregate per source.

The aggregate is keyed **per source** and never pooled. A corpus drawn from a
single portal measures that portal's harvester as much as it measures
GeoDCAT-AP, so `data.europa.eu` and `dcat.agrospai.udl.cat` are reported
side by side and never summed into one conformance rate. `origin`
(synthetic vs real) rides along as a derived column — it is a property of
the source, so it never splits a bucket.

Outputs:
    eval/results/e1_per_record.csv             one row per manifest entry
    eval/results/e1_conformance.csv            the reported aggregate — by (output_type, source)
    eval/results/e1_warning_taxonomy.csv       its footnote — warning shape → count → cause
    eval/results/e1_warning_taxonomy_by_source.csv
                                               the same taxonomy split by source, so a
                                               shape that only fires on one catalogue is
                                               visible as such
    eval/results/e1_violation_taxonomy_by_source.csv
                                               every sh:Violation grouped by
                                               (source, shape, property path) — the
                                               companion a per-source conformance rate
                                               needs, since "0/40 conforming" is a number
                                               and not yet an explanation
    eval/results/e1_violation_delta_by_source.csv
                                               input-vs-output violation paths per
                                               source. A conformance *rate* over real
                                               records mostly measures the catalogue that
                                               published them; the delta measures the
                                               sidecar, which is the thing under test

Run from the root folder (vendored shapes + dev deps required):

    python -m eval.run_e1_conformance
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from src.metadata.augmenter import augment_ai_ready
from src.metadata.skeleton import build_legacy_skeleton
from src.metadata.types import SegmentationType

from tests.shacl_helpers import ValidationFinding, ValidationResult, validate

from eval import provenance

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST = REPO_ROOT / "eval" / "corpus" / "manifest.csv"
RESULTS_DIR = REPO_ROOT / "eval" / "results"

PER_RECORD_CSV = RESULTS_DIR / "e1_per_record.csv"
TABLE1_CSV = RESULTS_DIR / "e1_conformance.csv"
WARNING_TAXONOMY_CSV = RESULTS_DIR / "e1_warning_taxonomy.csv"
WARNING_TAXONOMY_BY_SOURCE_CSV = RESULTS_DIR / "e1_warning_taxonomy_by_source.csv"
VIOLATION_TAXONOMY_BY_SOURCE_CSV = RESULTS_DIR / "e1_violation_taxonomy_by_source.csv"
VIOLATION_DELTA_BY_SOURCE_CSV = RESULTS_DIR / "e1_violation_delta_by_source.csv"

# Placeholder COCO URL — E1 does not exercise the COCO surface, but the
# augmenter/skeleton both expect a value. Use a stable URL so the resulting
# graph is deterministic across runs.
_COCO_URL_TEMPLATE = "https://example.org/coco/{job_id}.json"

# E1 is shape-driven, not segmentation-driven. Fix one type so the outputs
# differ only by their inputs. INSTANCE matches the maize fixture.
_SEGMENTATION_TYPE = SegmentationType.INSTANCE


@dataclass
class ManifestRow:
    id: str
    path: str
    origin: str           # synthetic | real
    source: str           # synthetic | data.europa.eu | dcat.agrospai.udl.cat
    richness_tier: str    # minimal | partial | rich
    expected_path: str    # ai_ready | legacy
    known_input_issues: str = ""
    source_url: str = ""
    retrieved_at: str = ""


@dataclass
class PerRecord:
    id: str
    output_type: str          # ai_ready | legacy
    origin: str
    source: str
    richness_tier: str
    conforms: bool
    n_violations: int
    n_warnings: int
    # Input-side validation, for AI-Ready rows only. `None` means the input
    # was not validated (Legacy rows have no client graph to validate), and
    # is deliberately distinct from an empty set meaning "input was clean".
    input_violation_paths: Optional[frozenset] = None
    output_violation_paths: frozenset = frozenset()
    distinct_warning_shapes: tuple[str, ...] = field(default_factory=tuple)
    first_violation: str = ""  # short message for triage
    error: str = ""            # set if augment/skeleton/validate raised


# --- Manifest IO -----------------------------------------------------------


def load_manifest() -> list[ManifestRow]:
    if not MANIFEST.exists():
        raise FileNotFoundError(
            f"{MANIFEST} not present — run `python -m eval.build_corpus` first."
        )
    with MANIFEST.open("r", encoding="utf-8", newline="") as f:
        return [ManifestRow(**_with_source(row)) for row in csv.DictReader(f)]


def _with_source(row: dict) -> dict:
    """Backfill `source` for manifests written before the column existed.

    Pre-multi-source snapshots had exactly two provenances, so the mapping
    is unambiguous: every real row came from data.europa.eu. Inferring it
    here keeps an old committed manifest loadable instead of crashing on a
    missing dataclass field.
    """
    if not row.get("source"):
        row = dict(row)
        row["source"] = "synthetic" if row.get("origin") == "synthetic" else "data.europa.eu"
    return row


def load_input_dict(row: ManifestRow) -> dict:
    """Returns the corpus entry as a Python dict.

    AI-Ready: a JSON-LD `dict` with `@context` + `@graph`.
    Legacy: a flat `{rawDataUri, targetClass}` body.
    """
    path = REPO_ROOT / row.path
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


# --- Routing to the sidecar's real functions --------------------------------


def _augment_with_real(row: ManifestRow, body: dict) -> dict:
    return augment_ai_ready(
        body,
        job_id=row.id,
        segmentation_type=_SEGMENTATION_TYPE,
        coco_access_url=_COCO_URL_TEMPLATE.format(job_id=row.id),
    )


def _skeleton_with_real(row: ManifestRow, body: dict) -> dict:
    raw_uri = body.get("rawDataUri") or body.get("raw_uri") or ""
    target_class = body.get("targetClass") or body.get("target_class") or "object"
    return build_legacy_skeleton(
        job_id=row.id,
        segmentation_type=_SEGMENTATION_TYPE,
        raw_uri=raw_uri,
        target_class=target_class,
        coco_access_url=_COCO_URL_TEMPLATE.format(job_id=row.id),
    )


def build_output(row: ManifestRow) -> dict:
    body = load_input_dict(row)
    if row.expected_path == "ai_ready":
        return _augment_with_real(row, body)
    if row.expected_path == "legacy":
        return _skeleton_with_real(row, body)
    raise ValueError(f"row {row.id}: unknown expected_path={row.expected_path!r}")


# --- Validation + per-record ----------------------------------------------


_UNMEASURABLE_INPUT_MARKER = "unmeasurable-input:"

# Every `error` string for an excluded-as-unmeasurable row starts with this,
# which is how `main` tells a declared corpus property apart from a genuine
# run failure when choosing an exit code.
_EXCLUDED_ERROR_PREFIX = "input expands to no RDF"


def _unmeasurable_reason(row: ManifestRow) -> str:
    """Why this row cannot contribute to a conformance rate, or "" if it can.

    The test is on the *input*, not the output, because the output always
    looks fine: the augmenter assigns its own `@id`, so a client record
    that vanished at parse time still comes back as a flawless,
    fully-conformant dataset assembled from nothing. Scored normally such a
    row adds a free conformance tick while representing no client metadata
    at all.

    Two halves. The marker is what the harvester declared; `_has_dataset`
    is the live measurement, which catches a record no harvester flagged.
    Only AI-Ready inputs are GeoDCAT records — a legacy row's input is a
    job body with no dataset node by design — so the measured half is
    scoped to exclude those. Both CI gates skip these rows and E2 excludes
    them; see `eval/harvest_dataspace.UNMEASURABLE_INPUT_MARKER`.
    """
    if _UNMEASURABLE_INPUT_MARKER in (row.known_input_issues or ""):
        return (
            "input expands to no RDF (declared unmeasurable in the manifest), "
            "so output conformance would measure the augmenter's own skeleton "
            "rather than augmentation of client metadata"
        )
    if row.expected_path == "ai_ready":
        try:
            doc = load_input_dict(row)
        except Exception:  # noqa: BLE001 — surfaced by the caller's error path
            return ""
        if not _has_dataset(doc):
            return (
                "input expands to no RDF, so output conformance would measure "
                "the augmenter's own skeleton rather than augmentation of "
                "client metadata"
            )
    return ""


def _has_dataset(doc: dict) -> bool:
    """Does `doc` parse to a graph containing a `dcat:Dataset` subject?

    Asked of the RDF, not of the JSON: the point is precisely to catch
    documents whose JSON says `"@type": "dcat:Dataset"` but which expand to
    nothing. A parse failure counts as "no dataset" and surfaces through
    the caller's error path.
    """
    import rdflib

    from tests.shacl_helpers import install_offline_context_loader

    try:
        install_offline_context_loader()
        g = rdflib.Graph()
        g.parse(data=json.dumps(doc), format="json-ld")
    except Exception:  # noqa: BLE001 — treated as "no dataset" by the caller
        return False
    return (
        next(
            g.subjects(rdflib.RDF.type, rdflib.URIRef("http://www.w3.org/ns/dcat#Dataset")),
            None,
        )
        is not None
    )


def evaluate(row: ManifestRow) -> PerRecord:
    try:
        out = build_output(row)
    except Exception as e:  # noqa: BLE001 — surface as an evaluation failure
        return PerRecord(
            id=row.id,
            output_type=row.expected_path,
            origin=row.origin,
            source=row.source,
            richness_tier=row.richness_tier,
            conforms=False,
            n_violations=0,
            n_warnings=0,
            error=f"build_output: {type(e).__name__}: {e}",
        )
    try:
        result: ValidationResult = validate(out)
    except Exception as e:  # noqa: BLE001
        return PerRecord(
            id=row.id,
            output_type=row.expected_path,
            origin=row.origin,
            source=row.source,
            richness_tier=row.richness_tier,
            conforms=False,
            n_violations=0,
            n_warnings=0,
            error=f"validate: {type(e).__name__}: {e}",
        )
    distinct_warning_shapes = tuple(
        sorted({f.source_shape for f in result.warnings if f.source_shape})
    )
    first_violation = _triage_line(result.violations)
    return PerRecord(
        id=row.id,
        output_type=row.expected_path,
        origin=row.origin,
        source=row.source,
        richness_tier=row.richness_tier,
        conforms=result.conforms,
        n_violations=len(result.violations),
        n_warnings=len(result.warnings),
        distinct_warning_shapes=distinct_warning_shapes,
        first_violation=first_violation,
    )


# --- Aggregation -----------------------------------------------------------


# The aggregate is keyed by (output_type, source). `origin` is carried as a
# derived column, not a key: it is a function of the source, so adding it
# to the key would never split a bucket but would invite a reader to sum
# across sources — which is exactly the pooling this table exists to avoid.
_AGG_COLUMNS = [
    "output_type",
    "source",
    "origin",
    "n_records",
    "n_excluded_unmeasurable",
    "n_conforming",
    "conformance_rate",
    "n_records_with_warnings",
    "total_violations",
    "total_warnings",
    "n_distinct_warning_shapes",
]


def aggregate(per_records: Iterable[PerRecord]) -> list[dict]:
    by_bucket: dict[tuple[str, str], list[PerRecord]] = {}
    for r in per_records:
        by_bucket.setdefault((r.output_type, r.source), []).append(r)
    rows: list[dict] = []
    for (output_type, source), group in sorted(by_bucket.items()):
        # Rows whose input expands to no RDF are reported, but never scored:
        # leaving them in the denominator silently lowers a source's rate
        # for records the experiment could not assess, and leaving them in
        # the numerator would be worse still — an empty graph satisfies
        # every shape. `n_records` is therefore the *scored* count and
        # `n_excluded` carries the rest, so either figure is recoverable.
        n_excluded = sum(1 for r in group if _EXCLUDED_ERROR_PREFIX in r.error)
        group = [r for r in group if _EXCLUDED_ERROR_PREFIX not in r.error]
        n = len(group)
        origins = sorted({r.origin for r in group})
        # One source, one origin — if that ever stops holding, say so in
        # the cell rather than silently reporting whichever came first.
        origin = origins[0] if len(origins) == 1 else "|".join(origins)
        n_conf = sum(1 for r in group if r.conforms)
        n_with_warn = sum(1 for r in group if r.n_warnings > 0)
        total_v = sum(r.n_violations for r in group)
        total_w = sum(r.n_warnings for r in group)
        distinct_shapes = set()
        for r in group:
            distinct_shapes.update(r.distinct_warning_shapes)
        rows.append(
            {
                "output_type": output_type,
                "source": source,
                "origin": origin,
                "n_records": n,
                "n_excluded_unmeasurable": n_excluded,
                "n_conforming": n_conf,
                "conformance_rate": f"{n_conf / n:.3f}" if n else "0.000",
                "n_records_with_warnings": n_with_warn,
                "total_violations": total_v,
                "total_warnings": total_w,
                "n_distinct_warning_shapes": len(distinct_shapes),
            }
        )
    return rows


# The warning taxonomy is built inside `run()`, where the live
# `ValidationResult` findings still carry their `sh:resultMessage`. The
# `PerRecord` dataclass keeps only shape IDs so the per-record CSV stays
# small, which means there is nothing to reconstruct a taxonomy from once
# the loop has moved on.


# --- Main loop -------------------------------------------------------------


def _write_per_record(rows: list[PerRecord]) -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    cols = [
        "id",
        "output_type",
        "origin",
        "source",
        "richness_tier",
        "conforms",
        "n_violations",
        "n_warnings",
        "n_input_violation_paths",
        "n_paths_added_by_augmenter",
        "n_paths_removed_by_augmenter",
        "distinct_warning_shapes",
        "first_violation",
        "error",
    ]
    with PER_RECORD_CSV.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow(
                {
                    "id": r.id,
                    "output_type": r.output_type,
                    "origin": r.origin,
                    "source": r.source,
                    "richness_tier": r.richness_tier,
                    "conforms": "yes" if r.conforms else "no",
                    "n_violations": r.n_violations,
                    "n_warnings": r.n_warnings,
                    "n_input_violation_paths": (
                        "" if r.input_violation_paths is None
                        else len(r.input_violation_paths)
                    ),
                    "n_paths_added_by_augmenter": (
                        "" if r.input_violation_paths is None
                        else len(r.output_violation_paths - r.input_violation_paths)
                    ),
                    "n_paths_removed_by_augmenter": (
                        "" if r.input_violation_paths is None
                        else len(r.input_violation_paths - r.output_violation_paths)
                    ),
                    "distinct_warning_shapes": "; ".join(r.distinct_warning_shapes),
                    "first_violation": r.first_violation,
                    "error": r.error,
                }
            )


def _write_table1(agg_rows: list[dict]) -> None:
    with TABLE1_CSV.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=_AGG_COLUMNS)
        w.writeheader()
        for row in agg_rows:
            w.writerow(row)


def _write_warning_taxonomy(taxonomy: list[dict]) -> None:
    cols = ["shape_id", "count", "representative_message"]
    with WARNING_TAXONOMY_CSV.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for row in taxonomy:
            w.writerow(row)


_DELTA_COLUMNS = [
    "source",
    "n_records_checked",
    "n_records_input_already_violating",
    "n_records_augmenter_added_a_path",
    "total_paths_added",
    "total_paths_removed",
    "paths_added",
    "paths_removed",
]


def violation_delta(per_records: Iterable[PerRecord]) -> list[dict]:
    """Per source: which violation paths augmentation added, and which it removed.

    This is the number that actually speaks to the contribution. A raw
    conformance rate over harvested records is mostly a property of the
    catalogue that published them, so a source whose inputs are already
    non-conformant will score near zero however well the sidecar behaves.
    `total_paths_added` is the claim under test: it should be 0.
    """
    by_source: dict[str, list[PerRecord]] = {}
    for r in per_records:
        if r.input_violation_paths is None or r.error:
            continue  # not validated on the input side; nothing to compare
        by_source.setdefault(r.source, []).append(r)

    rows: list[dict] = []
    for source, group in sorted(by_source.items()):
        added: Counter[str] = Counter()
        removed: Counter[str] = Counter()
        n_added_records = 0
        for r in group:
            gained = r.output_violation_paths - r.input_violation_paths
            lost = r.input_violation_paths - r.output_violation_paths
            added.update(gained)
            removed.update(lost)
            if gained:
                n_added_records += 1
        rows.append(
            {
                "source": source,
                "n_records_checked": len(group),
                "n_records_input_already_violating": sum(
                    1 for r in group if r.input_violation_paths
                ),
                "n_records_augmenter_added_a_path": n_added_records,
                "total_paths_added": sum(added.values()),
                "total_paths_removed": sum(removed.values()),
                "paths_added": "; ".join(
                    f"{p} ({n})" for p, n in _ranked(added)
                ),
                "paths_removed": "; ".join(
                    f"{p} ({n})" for p, n in _ranked(removed)
                ),
            }
        )
    return rows


def _write_violation_delta(rows: list[dict]) -> None:
    with VIOLATION_DELTA_BY_SOURCE_CSV.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=_DELTA_COLUMNS)
        w.writeheader()
        for row in rows:
            w.writerow(row)


def _write_violation_taxonomy_by_source(taxonomy: list[dict]) -> None:
    cols = [
        "source", "shape_id", "path", "count", "n_records_affected",
        "representative_message",
    ]
    with VIOLATION_TAXONOMY_BY_SOURCE_CSV.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for row in taxonomy:
            w.writerow(row)


def _write_warning_taxonomy_by_source(taxonomy: list[dict]) -> None:
    cols = ["source", "shape_id", "count", "n_records_affected", "representative_message"]
    with WARNING_TAXONOMY_BY_SOURCE_CSV.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for row in taxonomy:
            w.writerow(row)


def run() -> tuple[list[PerRecord], list[dict], list[dict], list[dict], list[dict]]:
    """Drive E1 end-to-end.

    Re-walks `validate(...)`'s output once per record so the warning
    taxonomy can capture messages (the `PerRecord` dataclass only retains
    shape IDs to keep the CSV small).
    """
    manifest = load_manifest()
    per_records: list[PerRecord] = []
    shape_counter: Counter[str] = Counter()
    shape_msg_counter: dict[str, Counter[str]] = {}
    # (source, shape) → total findings / distinct records / message votes.
    # `n_records_affected` matters more than raw `count` when comparing
    # sources of different sizes: one record with 40 bbox warnings and 40
    # records with one each are very different stories about a catalogue.
    src_shape_counter: Counter[tuple[str, str]] = Counter()
    src_shape_records: dict[tuple[str, str], set[str]] = {}
    src_shape_msgs: dict[tuple[str, str], Counter[str]] = {}
    # Violations get the same treatment, keyed additionally on the property
    # path: one shape can fire for several unrelated reasons, and "which
    # predicate" is the first question anyone asks about a failing record.
    viol_counter: Counter[tuple[str, str, str]] = Counter()
    viol_records: dict[tuple[str, str, str], set[str]] = {}
    viol_msgs: dict[tuple[str, str, str], Counter[str]] = {}

    for row in manifest:
        unmeasurable = _unmeasurable_reason(row)
        if unmeasurable:
            per_records.append(
                PerRecord(
                    id=row.id,
                    output_type=row.expected_path,
                    origin=row.origin,
                    source=row.source,
                    richness_tier=row.richness_tier,
                    conforms=False,
                    n_violations=0,
                    n_warnings=0,
                    error=unmeasurable,
                )
            )
            print(f"  excluded {row.id}: {unmeasurable}", file=sys.stderr)
            continue

        # Build the augmented/skeleton output once, then both record + count.
        try:
            out = build_output(row)
            result = validate(out)
            # Validate the client record too, so the report can separate
            # "this catalogue publishes non-conformant metadata" from "the
            # sidecar damaged it". Only AI-Ready rows have a client graph.
            input_paths: Optional[frozenset] = None
            if row.expected_path == "ai_ready":
                in_result = validate(load_input_dict(row))
                input_paths = frozenset(
                    v.path for v in in_result.violations if v.path
                )
        except Exception as e:  # noqa: BLE001
            per_records.append(
                PerRecord(
                    id=row.id,
                    output_type=row.expected_path,
                    origin=row.origin,
                    source=row.source,
                    richness_tier=row.richness_tier,
                    conforms=False,
                    n_violations=0,
                    n_warnings=0,
                    error=f"{type(e).__name__}: {e}",
                )
            )
            continue

        distinct = tuple(
            sorted({f.source_shape for f in result.warnings if f.source_shape})
        )
        first_v = _triage_line(result.violations)

        per_records.append(
            PerRecord(
                id=row.id,
                output_type=row.expected_path,
                origin=row.origin,
                source=row.source,
                richness_tier=row.richness_tier,
                conforms=result.conforms,
                n_violations=len(result.violations),
                n_warnings=len(result.warnings),
                input_violation_paths=input_paths,
                output_violation_paths=frozenset(
                    v.path for v in result.violations if v.path
                ),
                distinct_warning_shapes=distinct,
                first_violation=first_v,
            )
        )

        # Build warning taxonomy live so we keep the messages.
        for f in result.warnings:
            sid = f.source_shape or "(anonymous)"
            shape_counter[sid] += 1
            shape_msg_counter.setdefault(sid, Counter())[f.message] += 1
            key = (row.source, sid)
            src_shape_counter[key] += 1
            src_shape_records.setdefault(key, set()).add(row.id)
            src_shape_msgs.setdefault(key, Counter())[f.message] += 1

        for f in result.violations:
            vkey = (row.source, f.source_shape or "(anonymous)", f.path or "")
            viol_counter[vkey] += 1
            viol_records.setdefault(vkey, set()).add(row.id)
            viol_msgs.setdefault(vkey, Counter())[f.message] += 1

    taxonomy_rows = [
        {
            "shape_id": sid,
            "count": count,
            "representative_message": _most_common(shape_msg_counter.get(sid)),
        }
        for sid, count in _ranked(shape_counter)
    ]
    by_source_rows = [
        {
            "source": source,
            "shape_id": sid,
            "count": count,
            "n_records_affected": len(src_shape_records.get((source, sid), ())),
            "representative_message": _most_common(src_shape_msgs.get((source, sid))),
        }
        for (source, sid), count in sorted(
            src_shape_counter.items(), key=lambda kv: (kv[0][0], -kv[1], kv[0][1]),
        )
    ]
    violation_rows = [
        {
            "source": source,
            "shape_id": sid,
            "path": path,
            "count": count,
            "n_records_affected": len(viol_records.get((source, sid, path), ())),
            "representative_message": _most_common(viol_msgs.get((source, sid, path))),
        }
        for (source, sid, path), count in sorted(
            viol_counter.items(), key=lambda kv: (kv[0][0], -kv[1], kv[0][1], kv[0][2]),
        )
    ]
    agg_rows = aggregate(per_records)
    return per_records, agg_rows, taxonomy_rows, by_source_rows, violation_rows


_BLANK_NODE_RE = re.compile(r"\bN[0-9a-f]{32}\b")


def _triage_line(violations: "list") -> str:
    """One violation per record, for triage, chosen so re-runs agree.

    Two things here were nondeterministic and both reached the published CSV.

    `violations[0]` is whichever finding pyshacl happened to yield first,
    which is not stable: rows changed between consecutive runs.
    The findings are therefore ordered explicitly and the first of that
    order is taken.

    The focus node is then normalised. rdflib mints blank-node labels like
    `N3f7b…` fresh on every parse, so a line naming one can never reproduce
    byte-for-byte, and the label identifies nothing a reader can look up. The
    shape and the message are what make the row useful, so the label is
    replaced with `_:blank` rather than dropping the field.
    """
    if not violations:
        return ""
    def key(v):  # noqa: ANN001,ANN202 - local sort key
        return (v.source_shape or "", v.path or "", v.message or "",
                _BLANK_NODE_RE.sub("_:blank", str(v.focus_node or "")))
    v = sorted(violations, key=key)[0]
    focus = _BLANK_NODE_RE.sub("_:blank", str(v.focus_node))
    return f"{v.source_shape} @ {focus}: {v.message[:160]}"


def _ranked(c: Counter[str]) -> list[tuple[str, int]]:
    """Counter contents, most frequent first, ties broken alphabetically.

    `Counter.most_common()` is not usable in anything this module writes to
    disk. It orders ties by insertion order, and the insertions here come from
    iterating `frozenset` differences, whose order depends on string hashing
    and therefore varies between processes. Three consecutive runs of this
    file over identical inputs produced three byte-different
    `e1_violation_delta_by_source.csv` files before this was introduced, which
    makes the published table unverifiable: a reader re-running the experiment
    cannot tell a real difference from a reshuffle.
    """
    return sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))


def _most_common(c: Optional[Counter[str]]) -> str:
    """The most frequent message, ties broken alphabetically. See `_ranked`."""
    if not c:
        return ""
    return _ranked(c)[0][0][:240]


def main() -> None:
    per_records, agg_rows, taxonomy, by_source, violations = run()
    _write_per_record(per_records)
    _write_table1(agg_rows)
    _write_warning_taxonomy(taxonomy)
    _write_warning_taxonomy_by_source(by_source)
    _write_violation_taxonomy_by_source(violations)
    delta_rows = violation_delta(per_records)
    _write_violation_delta(delta_rows)
    n = len(per_records)
    n_conf = sum(1 for r in per_records if r.conforms)
    # Rows excluded because their input expands to no RDF carry an `error`
    # so the CSV says why, but they are an expected, declared property of
    # the corpus rather than a run failure — the exit code below must not
    # treat them as one, or the suite fails for as long as the upstream
    # record stays broken. Counted and reported separately.
    n_excluded = sum(1 for r in per_records if _EXCLUDED_ERROR_PREFIX in r.error)
    n_err = sum(1 for r in per_records if r.error and _EXCLUDED_ERROR_PREFIX not in r.error)
    print(
        f"E1: {n_conf}/{n - n_excluded} conformant "
        f"({n - n_conf - n_err - n_excluded} non-conforming, "
        f"{n_excluded} excluded as unmeasurable, {n_err} errored)"
    )
    # Print the per-source split too. The pooled number above is a
    # convenience for spotting regressions at a glance; it is *not* the
    # figure the paper reports, and printing only it would quietly
    # reintroduce the aggregation the reviewers objected to.
    for source in sorted({r.source for r in per_records}):
        group = [r for r in per_records if r.source == source]
        gc = sum(1 for r in group if r.conforms)
        gw = sum(1 for r in group if r.n_warnings > 0)
        gx = sum(1 for r in group if _EXCLUDED_ERROR_PREFIX in r.error)
        scored = len(group) - gx
        excl = f", {gx} excluded as unmeasurable" if gx else ""
        print(
            f"  {source:>24}: {gc}/{scored} conformant{excl}, "
            f"{gw} with warnings, "
            f"{sum(r.n_warnings for r in group)} warnings total"
        )
    print(f"  → {PER_RECORD_CSV.relative_to(REPO_ROOT)}")
    print(f"  → {TABLE1_CSV.relative_to(REPO_ROOT)}")
    print(f"  → {WARNING_TAXONOMY_CSV.relative_to(REPO_ROOT)}")
    print(f"  → {WARNING_TAXONOMY_BY_SOURCE_CSV.relative_to(REPO_ROOT)}")
    print(f"  → {VIOLATION_TAXONOMY_BY_SOURCE_CSV.relative_to(REPO_ROOT)}")
    print(f"  → {VIOLATION_DELTA_BY_SOURCE_CSV.relative_to(REPO_ROOT)}")
    provenance.record_run(
        "e1_conformance",
        command="python -m eval.run_e1_conformance",
        inputs=[MANIFEST],
        outputs=[
            PER_RECORD_CSV, TABLE1_CSV, WARNING_TAXONOMY_CSV,
            WARNING_TAXONOMY_BY_SOURCE_CSV, VIOLATION_TAXONOMY_BY_SOURCE_CSV,
            VIOLATION_DELTA_BY_SOURCE_CSV,
        ],
        reproducibility=provenance.DETERMINISTIC,
        notes=(
            "Conformance is reported per source and never pooled. "
            "`n_records` in e1_conformance.csv is the scored count; "
            "unmeasurable records are in neither numerator nor denominator."
        ),
    )
    print(f"  → {provenance.PROV_DIR.relative_to(REPO_ROOT)}/e1_conformance.prov.json")
    total_added = sum(int(r["total_paths_added"]) for r in delta_rows)
    print(
        f"  augmenter-introduced violation paths across all validated "
        f"inputs: {total_added}"
    )
    if n_excluded:
        print(
            f"  {n_excluded} record(s) excluded as unmeasurable — see `error` column",
            file=sys.stderr,
        )
    if n_err:
        # Non-conformance is the experimental finding to report, not a fatal
        # condition, and nor is a declared unmeasurable record. Unexpected
        # errors are.
        print(f"  {n_err} record(s) errored — see `error` column", file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
