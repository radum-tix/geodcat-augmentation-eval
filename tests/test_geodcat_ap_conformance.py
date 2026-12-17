"""Automated GeoDCAT-AP 3.0 conformance gate (Task 3 / E1 of the eval brief).

For every entry in `eval/corpus/manifest.csv`, route through the *real*
`augment_ai_ready` or `build_legacy_skeleton`, validate against the
vendored SHACL shapes, and fail the test if the output produces any
`sh:Violation`. Warnings are reported but do not fail the gate — that
matches the paper's framing (Violations = the contribution's claim;
Warnings = the empirical landscape of real client data).

The corpus spans two catalogues (`data.europa.eu` and
`dcat.agrospai.udl.cat`) plus the synthetic variants, and test ids are
keyed on `source` so a failure names the catalogue. Rows whose *input*
already violates the shapes are xfailed — the augmenter is contractually
forbidden from repairing client metadata, so inheriting such a violation
is designed behaviour. See `_VIOLATING_INPUT_MARKER` below.

Skipped (not failed) when:
  * `pyshacl` / `rdflib` aren't installed (developer hasn't run
    `pip install -r requirements-dev.txt` yet);
  * the vendored shapes aren't present (run `python -m eval.vendor_shapes`
    on a workstation first).

Both conditions surface a clear human-readable skip reason rather than
silently passing.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST = REPO_ROOT / "eval" / "corpus" / "manifest.csv"
SHAPES_DIR = REPO_ROOT / "tests" / "fixtures" / "shacl" / "geodcat-ap-3.0" / "shapes"


# --- Skip conditions -------------------------------------------------------


def _missing_dev_deps_reason() -> str | None:
    try:
        import pyshacl  # noqa: F401
        import rdflib  # noqa: F401
    except ImportError as e:
        return (
            f"dev dependency missing ({e.name}); "
            f"run `pip install -r requirements-dev.txt`"
        )
    return None


def _missing_vendor_reason() -> str | None:
    if not SHAPES_DIR.exists() or not list(SHAPES_DIR.glob("*.ttl")):
        return (
            f"SHACL shapes not vendored under {SHAPES_DIR}; "
            f"run `python -m eval.vendor_shapes` on a workstation first"
        )
    return None


def _missing_manifest_reason() -> str | None:
    if not MANIFEST.exists():
        return (
            f"corpus manifest not present at {MANIFEST}; "
            f"run `python -m eval.build_corpus` first"
        )
    return None


_SKIP_REASON = (
    _missing_dev_deps_reason()
    or _missing_vendor_reason()
    or _missing_manifest_reason()
)


# --- Manifest -> parametrization ------------------------------------------


def _manifest_rows() -> list[dict]:
    if _SKIP_REASON or not MANIFEST.exists():
        return []
    with MANIFEST.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


_ROWS = _manifest_rows()


def _ids(row: dict) -> str:
    """Test id. Keyed on `source`, not `origin`, so a failure names the
    catalogue it came from — the corpus now spans two."""
    source = row.get("source") or row["origin"]
    return f"{source}::{row['expected_path']}::{row['id']}"


# --- The gate --------------------------------------------------------------


# Synthetic variants whose input DELIBERATELY violates GeoDCAT-AP 3.0 to
# stress a known shape friction. The augmenter's zero-loss invariant
# means the output inherits the violation — that's the intended design,
# not a regression. xfail keeps the cell in E1 but doesn't break CI.
_KNOWN_INPUT_VIOLATIONS = {
    "multi_geometry": (
        "multi_geometry input has two locn:geometry encodings as WKT "
        "literals where GeoDCAT-AP requires locn:Geometry nodes; the "
        "augmenter preserves both (zero-loss). Brief calls this out as "
        "the known multi-geometry SHACL friction."
    ),
}

# Real records carry the same class of defect, but naming them by id would
# pin the gate to one harvest snapshot: re-run a harvester and the ids
# move. Instead the harvesters annotate `known_input_issues` with this
# token when they detect an input defect that provably propagates into a
# `sh:Violation`, and the gate reads it. See
# `eval/harvest_agrospai.VIOLATING_INPUT_MARKER` for the detectors.
_VIOLATING_INPUT_MARKER = "SHACL-violating input:"


# A harvester that can validate the raw client record also records *which*
# property paths already fail there, as `paths=<iri>,<iri>`. That turns the
# exemption from "this row is allowed to fail" into a real assertion: the
# augmented output may violate those paths, and no others. See
# `eval/harvest_ad4gd.VIOLATING_INPUT_MARKER`.
_PATHS_PREFIX = "paths="


# A record whose input expands to no RDF cannot be assessed: SHACL has no
# node to target, so every shape passes and the row would otherwise be
# counted as a clean conformance. Skipped rather than xfailed, because
# there is no failure to expect — there is nothing to test. See
# `eval/harvest_dataspace.UNMEASURABLE_INPUT_MARKER`.
_UNMEASURABLE_INPUT_MARKER = "unmeasurable-input:"


def _declared_unmeasurable(row: dict) -> str:
    clauses = [
        c.strip()
        for c in (row.get("known_input_issues") or "").split(";")
        if _UNMEASURABLE_INPUT_MARKER in c
    ]
    return "; ".join(clauses)


def _declared_input_violations(row: dict) -> str:
    """The row's declared violating-input clauses, or "" if it declares none."""
    clauses = [
        c.strip()
        for c in (row.get("known_input_issues") or "").split(";")
        if _VIOLATING_INPUT_MARKER in c
    ]
    return "; ".join(clauses)


def _declared_violation_paths(row: dict) -> set[str] | None:
    """Property paths the input already violates, or None if unrecorded.

    None and the empty set mean different things: None is "this harvester
    did not check", which falls back to xfail; an empty set would mean "the
    input is clean", which no marker clause should ever claim.
    """
    for clause in (row.get("known_input_issues") or "").split(";"):
        if _VIOLATING_INPUT_MARKER in clause and _PATHS_PREFIX in clause:
            raw = clause.split(_PATHS_PREFIX, 1)[1].strip()
            return {p.strip() for p in raw.split(",") if p.strip()}
    return None


@pytest.mark.skipif(_SKIP_REASON is not None, reason=str(_SKIP_REASON))
@pytest.mark.parametrize("row", _ROWS, ids=[_ids(r) for r in _ROWS])
def test_geodcat_ap_conformance(row: dict, request) -> None:
    rid = row["id"]

    unmeasurable = _declared_unmeasurable(row)
    if unmeasurable:
        pytest.skip(unmeasurable)

    # Preferred path: the harvester validated the raw input and recorded the
    # paths that already failed. Assert the real claim (the augmenter adds
    # no new violation) instead of excusing the row entirely.
    allowed = _declared_violation_paths(row)
    if allowed is not None:
        _assert_no_new_violations(row, allowed)
        return

    reason = _KNOWN_INPUT_VIOLATIONS.get(rid) or _declared_input_violations(row)
    if reason:
        # strict=True on purpose: if the input defect is ever fixed
        # upstream, or the augmenter starts repairing it, the xfail turns
        # into an XPASS failure and someone has to update the manifest
        # rather than let a stale exemption hide a real regression.
        request.node.add_marker(pytest.mark.xfail(reason=reason, strict=True))
    _assert_conforms(row)


def _assert_no_new_violations(row: dict, allowed_paths: set[str]) -> None:
    """The output may inherit the input's violations, but must not add any.

    This is the contribution's actual claim for records whose input is
    already non-conformant. A record that comes out clean passes too: the
    augmenter is allowed to improve matters (it supplies dct:description
    when the client had none), just never to make them worse.
    """
    output = _build_output(row)

    from tests.shacl_helpers import validate

    result = validate(output)
    new = sorted({v.path for v in result.violations} - allowed_paths)
    if new:
        lines = [
            f"augmenter introduced {len(new)} violation path(s) absent from the "
            f"input of {row['id']!r}:"
        ]
        for path in new:
            first = next(v for v in result.violations if v.path == path)
            lines.append(f"  - {path}\n      {first.message[:200]}")
        lines.append(f"  input already violated: {sorted(allowed_paths)}")
        pytest.fail("\n".join(lines))


def _build_output(row: dict) -> dict:
    """Route one manifest row through the real augmenter / skeleton builder."""
    # Imports inline so the module imports cleanly when deps are missing
    # (the file-level skipif still runs).
    from src.metadata.augmenter import augment_ai_ready
    from src.metadata.skeleton import build_legacy_skeleton
    from src.metadata.types import SegmentationType

    coco_url = f"https://example.org/coco/{row['id']}.json"
    expected = row["expected_path"]
    body = json.loads((REPO_ROOT / row["path"]).read_text(encoding="utf-8"))

    if expected == "ai_ready":
        return augment_ai_ready(
            body,
            job_id=row["id"],
            segmentation_type=SegmentationType.INSTANCE,
            coco_access_url=coco_url,
        )
    if expected == "legacy":
        return build_legacy_skeleton(
            job_id=row["id"],
            segmentation_type=SegmentationType.INSTANCE,
            raw_uri=body.get("rawDataUri", ""),
            target_class=body.get("targetClass", "object"),
            coco_access_url=coco_url,
        )
    pytest.fail(f"unknown expected_path={expected!r} on row {row['id']}")


def _assert_conforms(row: dict) -> None:
    """Every sidecar-produced output must conform (no `sh:Violation`).

    Warnings are collected into the test's recorded property bag so a
    failing-on-warnings run is easy to opt into later — but the
    contribution claim is Violation-clean.
    """
    from tests.shacl_helpers import validate

    output = _build_output(row)
    result = validate(output)
    if not result.conforms:
        # Render the first few violations into the assertion message; the
        # full report is in `result.text` if a deeper look is needed.
        lines = ["GeoDCAT-AP 3.0 SHACL violations:"]
        for v in result.violations[:5]:
            lines.append(
                f"  - {v.source_shape} @ {v.focus_node}\n"
                f"      path: {v.path}\n"
                f"      msg : {v.message[:200]}"
            )
        if len(result.violations) > 5:
            lines.append(f"  … {len(result.violations) - 5} more")
        pytest.fail("\n".join(lines))


def test_corpus_manifest_present() -> None:
    """Sanity: the gate above requires the manifest. Surface that as a
    distinct, always-runnable test so CI tells the developer to build the
    corpus before running E1."""
    if _SKIP_REASON and "manifest" in _SKIP_REASON:
        pytest.skip(_SKIP_REASON)
    assert MANIFEST.exists(), _SKIP_REASON or "manifest missing"
