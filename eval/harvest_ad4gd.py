"""Harvest GeoDCAT records from a GeoNetwork CSW endpoint (Task 1.4).

Third data-space participant, and a third publication stack. The corpus
previously spanned an aggregator (data.europa.eu) and an Ocean Enterprise
marketplace (AgrospAI); this adds the route most geospatial metadata
actually travels, an ISO 19139 catalogue crosswalked to DCAT and served
over CSW.

Why this source earns its place:

    * Different transport. CSW `GetRecords` with
      `outputSchema=http://www.w3.org/ns/dcat#`, returning one
      self-contained `<rdf:RDF>` document per result inside a
      `<csw:SearchResults>` envelope. Neither existing harvester parses
      RDF/XML at all.
    * Different crosswalk. Records come from GeoNetwork's ISO-to-DCAT
      mapping rather than from anyone authoring DCAT directly, so the
      deviations are systematic rather than per-record: `dct:abstract`
      where GeoDCAT-AP wants `dct:description`, `dct:language` and
      `dct:accrualPeriodicity` as bare literals where the shapes want
      authority-table IRIs, geometry in a non-standard
      `http://www.opengis.net/rdf#` namespace rather than GeoSPARQL.
    * Different defects. Some thesaurus IRIs carry unencoded spaces and
      parentheses. They parse from RDF/XML and serialise to JSON-LD, but
      any attempt to write them as Turtle or N-Triples raises. We keep
      them verbatim (see `_to_jsonld`) rather than repairing them.

The endpoint is configurable so a second CSW catalogue costs a constant
and a `--endpoint` flag rather than a new module. The committed snapshot
under `eval/corpus/real_ad4gd/` is the versioned record.

Output layout (per record):
    eval/corpus/real_ad4gd/<slug>.raw.xml     verbatim <rdf:RDF> block
    eval/corpus/real_ad4gd/<slug>.jsonld      normalised (E1/E2 input)

Manifest: appends one row per record, `source=catalogue.grumets.cat`.
Dedupe key is `source_url`, so re-runs do not duplicate rows.

Run:
    python -m eval.harvest_ad4gd
    python -m eval.harvest_ad4gd --debug
    python -m eval.harvest_ad4gd --endpoint '<other CSW GetRecords URL>'
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx

from eval import manifest_sentinels as sentinels

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "eval" / "corpus" / "real_ad4gd"
MANIFEST = REPO_ROOT / "eval" / "corpus" / "manifest.csv"

SOURCE_ID = "catalogue.grumets.cat"

# NOTE: plain http, deliberately. Port 443 on this host does not speak TLS
# (an `https://` request fails with "wrong version number"), so the https
# form of this URL cannot be fetched at all. Reported upstream; revert to
# https the moment it is serving.
CSW_ENDPOINT = (
    "http://catalogue.grumets.cat/geonetwork/ad4gd/cat/csw"
    "?REQUEST=GetRecords&SERVICE=CSW&version=2.0.2&resultType=results"
    "&typeNames=dcat"
    "&namespace=xmlns(gmd=http://www.isotc211.org/2005/gmd)"
    "&outputSchema=http://www.w3.org/ns/dcat%23"
    "&maxRecords=100&elementSetName=full"
)

USER_AGENT = "timeworx-sidecar-eval/0.1 (+https://timeworx.io)"
HTTP_TIMEOUT_S = 90.0

# Fixed context for the normalised output. Compacting against a known
# context keeps the corpus files readable and gives the augmenter the
# compact `dcat:Dataset` type its `find_dataset` looks for; rdflib's
# JSON-LD serialiser emits absolute IRIs otherwise.
JSONLD_CONTEXT = {
    "dcat": "http://www.w3.org/ns/dcat#",
    "dct": "http://purl.org/dc/terms/",
    "foaf": "http://xmlns.com/foaf/0.1/",
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "locn": "http://www.w3.org/ns/locn#",
    "geo": "http://www.opengis.net/ont/geosparql#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "vcard": "http://www.w3.org/2006/vcard/ns#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
}

MANIFEST_COLUMNS = [
    "id",
    "path",
    "origin",
    "source",
    "richness_tier",
    "expected_path",
    "known_input_issues",
    "source_url",
    "retrieved_at",
]

# Marker read by `tests/test_geodcat_ap_conformance.py`. Unlike the
# AgrospAI harvester, which hand-describes each defect it pattern-matches,
# this module derives the clause by validating the *input* against the
# vendored shapes and listing the property paths that already fail there.
# That is both less brittle and strictly more useful: the gate can assert
# the output violates no path the input did not, rather than waving the
# row through on an xfail.
VIOLATING_INPUT_MARKER = "SHACL-violating input:"
_PATHS_PREFIX = "paths="
# `known_input_issues` is a "; "-joined clause list, so no single clause may
# contain that separator. Keep new messages semicolon-free.
_CLAUSE_SEP = "; "

_RDF_BLOCK_RE = re.compile(r"<rdf:RDF\b.*?</rdf:RDF>", re.S)
_SLUG_RE = re.compile(r"[^a-z0-9-]+")


# --- HTTP ------------------------------------------------------------------


def _client() -> httpx.Client:
    return httpx.Client(
        timeout=HTTP_TIMEOUT_S,
        follow_redirects=True,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/xml, text/xml",
            "Accept-Language": "en",
        },
    )


def _fetch(client: httpx.Client, endpoint: str, *, debug: bool = False) -> str:
    resp = client.get(endpoint)
    if debug:
        ct = (resp.headers.get("content-type") or "").split(";")[0].strip()
        print(
            f"  GET {endpoint[:70]}… HTTP {resp.status_code} "
            f"content-type={ct!r} bytes={len(resp.content)}",
            file=sys.stderr,
        )
    resp.raise_for_status()
    return resp.text


def _split_records(envelope: str) -> list[str]:
    """One `<rdf:RDF>` document per CSW result.

    GeoNetwork does not emit a single RDF graph for the whole response; it
    repeats a complete, independently-namespaced RDF document per record.
    Concatenating them under a synthetic root does not parse, so each is
    handled on its own.
    """
    return _RDF_BLOCK_RE.findall(envelope)


# --- Normalisation ---------------------------------------------------------


def _to_jsonld(block: str) -> Optional[dict]:
    """RDF/XML for one record -> compacted JSON-LD, or None if unparseable.

    Uses rdflib's JSON-LD serialiser directly rather than the N-Quads route
    `harvest_real.py` takes. That is not a stylistic choice: this source
    emits thesaurus IRIs containing unencoded spaces and parentheses (for
    example `.../Variable%20domain/Atmosphere (upper air)`), and while
    JSON-LD serialises them without complaint, N-Triples, Turtle and
    N-Quads all refuse outright. Going via N-Quads would force us to
    percent-encode or drop those IRIs, i.e. to alter client data in the
    harvester, which is exactly what the corpus is supposed to avoid.
    """
    import rdflib

    g = rdflib.Graph()
    g.parse(data=block, format="xml")
    doc = json.loads(
        g.serialize(format="json-ld", context=dict(JSONLD_CONTEXT), auto_compact=True)
    )
    if not isinstance(doc, dict):
        return None
    nodes = doc.get("@graph")
    if nodes is None:
        nodes = [{k: v for k, v in doc.items() if k != "@context"}]
    return {"@context": doc.get("@context", dict(JSONLD_CONTEXT)), "@graph": nodes}


def _find_dataset_node(doc: dict) -> Optional[dict]:
    for node in doc.get("@graph", []):
        if not isinstance(node, dict):
            continue
        t = node.get("@type")
        types = t if isinstance(t, list) else [t]
        if "dcat:Dataset" in types:
            return node
    return None


def _flat_keys(node: dict) -> set[str]:
    return {k.split(":")[-1] if ":" in k else k for k in node}


def _richness_tier(node: dict) -> str:
    """Same heuristic as the other two harvesters, deliberately unchanged.

    The tier is only comparable across sources because the definition does
    not move to flatter any particular catalogue. These records carry
    `dct:abstract` rather than `dct:description`, and most carry no
    `dct:publisher` on the dataset node, so they land low. That is the
    honest reading, not a bug in the heuristic.
    """
    keys = _flat_keys(node)
    if {"title", "publisher", "spatial"} <= keys:
        return "rich"
    if "title" in keys:
        return "partial"
    return "minimal"


def _malformed_iris(node) -> set[str]:
    """IRI-valued entries carrying characters no RDF text format accepts.

    These round-trip through RDF/XML and JSON-LD but make Turtle,
    N-Triples and N-Quads serialisation raise, so a consumer with an
    ordinary RDF toolchain cannot process the record at all. Recorded
    rather than repaired.
    """
    found: set[str] = set()

    def walk(n) -> None:
        if isinstance(n, dict):
            for k, v in n.items():
                if k in ("@id", "@type") and isinstance(v, str):
                    if " " in v or "(" in v or ")" in v:
                        found.add(v)
                else:
                    walk(v)
        elif isinstance(n, list):
            for item in n:
                walk(item)

    walk(node)
    return found


# --- Input-side SHACL probe ------------------------------------------------


def _input_violation_paths(doc: dict) -> Optional[list[str]]:
    """Property paths on which the *input* already fails the shapes.

    Returns None when validation could not run (shapes not vendored, or
    pyshacl missing), so callers can tell "no violations" apart from "not
    checked". Running the shapes over the raw client record is what lets
    the CI gate make a real assertion later: the augmented output must not
    violate any path the input did not already violate.
    """
    try:
        from tests.shacl_helpers import validate
    except Exception:  # noqa: BLE001 — deps or shapes absent
        return None
    try:
        result = validate(doc)
    except Exception as e:  # noqa: BLE001
        print(f"  input validation unavailable: {type(e).__name__}: {e}", file=sys.stderr)
        return None
    return sorted({v.path for v in result.violations if v.path})


def _known_issues(node: dict, violation_paths: Optional[list[str]]) -> str:
    keys = _flat_keys(node)
    issues: list[str] = []

    for term, label in (
        ("title", "dct:title"),
        ("publisher", "dct:publisher"),
        ("description", "dct:description"),
        ("distribution", "dcat:distribution"),
    ):
        if term not in keys:
            issues.append(f"missing {label}")

    # Systematic consequence of the ISO-to-DCAT crosswalk rather than a
    # per-record slip, so worth naming explicitly.
    if "description" not in keys and "abstract" in keys:
        issues.append("carries dct:abstract in place of dct:description")

    bad = _malformed_iris(node)
    if bad:
        sample = sorted(bad)[0]
        issues.append(
            f"{len(bad)} malformed IRI(s) with unencoded spaces/parentheses "
            f"which break Turtle/N-Triples serialisation (e.g. {sample})"
        )

    if violation_paths:
        issues.append(
            f"{VIOLATING_INPUT_MARKER} the input record already violates "
            f"GeoDCAT-AP 3.0 on {len(violation_paths)} property path(s), "
            f"{_PATHS_PREFIX}{','.join(violation_paths)}"
        )
    return _CLAUSE_SEP.join(issues)


# --- Manifest --------------------------------------------------------------


def _existing_source_urls() -> set[str]:
    if not MANIFEST.exists():
        return set()
    with MANIFEST.open("r", encoding="utf-8", newline="") as f:
        # `present` filters the sentinels as well as the empty string: a
        # row reading "not applicable" records that there is no source
        # URL, and must never be taken for one already harvested.
        return {
            row["source_url"]
            for row in csv.DictReader(f)
            if sentinels.present(row.get("source_url"))
        }


def _append_manifest(rows: list[dict]) -> None:
    new_file = not MANIFEST.exists()
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    with MANIFEST.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=MANIFEST_COLUMNS)
        if new_file:
            w.writeheader()
        for r in rows:
            w.writerow(r)


def _slug_for(dataset_uri: str, identifier: object) -> str:
    base = identifier if isinstance(identifier, str) and identifier else dataset_uri.rsplit("/", 1)[-1]
    slug = _SLUG_RE.sub("-", str(base).lower()).strip("-")
    return slug[:80] or "record"


# --- Main loop -------------------------------------------------------------


def harvest(*, endpoint: str = CSW_ENDPOINT, debug: bool = False) -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    seen = _existing_source_urls()
    rows: list[dict] = []
    n_blocks = n_parse_fail = n_no_dataset = n_dupe = 0
    retrieved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with _client() as client:
        envelope = _fetch(client, endpoint, debug=debug)

    blocks = _split_records(envelope)
    if debug:
        print(f"  {len(blocks)} <rdf:RDF> block(s) in envelope", file=sys.stderr)

    for block in blocks:
        n_blocks += 1
        try:
            doc = _to_jsonld(block)
        except Exception as e:  # noqa: BLE001
            n_parse_fail += 1
            print(f"skip block {n_blocks} (parse): {type(e).__name__}: {e}", file=sys.stderr)
            continue
        if doc is None:
            n_parse_fail += 1
            continue
        node = _find_dataset_node(doc)
        if node is None:
            # CSW returns CatalogRecord-only results too; not an error.
            n_no_dataset += 1
            continue

        dataset_uri = node.get("@id") or ""
        slug = _slug_for(dataset_uri, node.get("dct:identifier"))
        # The dataset's own IRI is the stable per-record identity; the CSW
        # query URL is shared by every record in the response and so is
        # useless as a dedupe key.
        source_url = dataset_uri or f"{endpoint}#{slug}"
        if source_url in seen:
            n_dupe += 1
            continue

        (OUT_DIR / f"{slug}.raw.xml").write_text(block, encoding="utf-8")
        with (OUT_DIR / f"{slug}.jsonld").open("w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2, ensure_ascii=False)
            f.write("\n")

        rows.append(
            {
                "id": f"ad4gd_{slug}",
                "path": str((OUT_DIR / f"{slug}.jsonld").relative_to(REPO_ROOT)),
                "origin": "real",
                "source": SOURCE_ID,
                "richness_tier": _richness_tier(node),
                "expected_path": "ai_ready",
                "known_input_issues": _known_issues(node, _input_violation_paths(doc)),
                "source_url": source_url,
                "retrieved_at": retrieved_at,
            }
        )
        seen.add(source_url)

    _append_manifest(rows)
    print(
        f"ad4gd funnel: blocks={n_blocks} parse_failed={n_parse_fail} "
        f"no_dataset_node={n_no_dataset} already_seen={n_dupe} "
        f"accepted={len(rows)}",
        file=sys.stderr,
    )
    return len(rows)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument(
        "--endpoint",
        default=CSW_ENDPOINT,
        help="CSW GetRecords URL with outputSchema=dcat (default: AD4GD)",
    )
    p.add_argument(
        "--debug",
        action="store_true",
        help="print HTTP status, content-type and per-block counts to stderr",
    )
    args = p.parse_args()
    n = harvest(endpoint=args.endpoint, debug=args.debug)
    print(f"harvested {n} AD4GD records -> {OUT_DIR}")
    print(f"manifest -> {MANIFEST}")


if __name__ == "__main__":
    main()
