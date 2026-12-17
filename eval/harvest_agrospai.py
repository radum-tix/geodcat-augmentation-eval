"""Harvest GeoDCAT-AP records from the AgrospAI data space (Task 1.3).

A corpus drawn entirely from data.europa.eu measures that harvester's
normalisation as much as it measures GeoDCAT-AP in practice. This module
adds a structurally independent source so E1 can report conformance
*per source* instead of in aggregate.

Why this source is a genuine second sample, not more of the same:

    * Different publication stack. data.europa.eu is a CKAN-style
      aggregator whose records we reconstruct from its search API;
      AgrospAI is an Ocean Enterprise marketplace whose DDO assets are
      mapped to GeoDCAT-AP JSON-LD by the operator's own wrapper
      (https://github.com/AgrospAI/dcat-ddo). Nothing in the pipeline is
      shared.
    * Different shape. These records are *flat* JSON-LD documents (no
      `@graph` envelope), carry `dct:creator` where data.europa.eu
      carries `dct:publisher`, and add r5r HVD predicates plus a
      `pontus-x:` extension vocabulary.

The DDO identifiers are a fixed list supplied by the catalogue's
operator: the datasets in the catalogue that are not test assets and
carry geographic metadata. The catalogue exposes no search facet for
that, so there is no query to reproduce. Treat `_DDOS` as the
reproducible identifier set and the committed snapshot under
`eval/corpus/real_agrospai/` as the versioned record.

Output layout (per record):
    eval/corpus/real_agrospai/<slug>.raw.json   exact fetched bytes
    eval/corpus/real_agrospai/<slug>.jsonld     normalised (E1/E2 input)

Manifest: appends one row per record, `source=dcat.agrospai.udl.cat`.
Dedupe key is `source_url`, so re-runs do not duplicate rows.

Run:
    python -m eval.harvest_agrospai
    python -m eval.harvest_agrospai --debug
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

from src.metadata import vocab

from eval import manifest_sentinels as sentinels

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "eval" / "corpus" / "real_agrospai"
MANIFEST = REPO_ROOT / "eval" / "corpus" / "manifest.csv"

SOURCE_ID = "dcat.agrospai.udl.cat"
DDO_BASE = "https://dcat.agrospai.udl.cat/api/aquarius/assets/ddo"

USER_AGENT = "timeworx-sidecar-eval/0.1 (+https://timeworx.io)"
HTTP_TIMEOUT_S = 30.0

# Fixed identifier set — see module docstring. Ordered as supplied.
_DDOS: list[str] = [
    "did:ope:9f582b681d16e4f901e07a3cbe55548ce6dfdfc2cdc361ffe777468629236873",
    "did:ope:c4a2dd47e37a0cd8cbeae9e2527a5925746daa928d4f9da4505b10b2b2512ce3",
    "did:ope:9483a8a387821e85bb8263177dad2cef804b85f289e813afbad5dec6d15369d2",
    "did:ope:b1169a0b878dfa5a45fb2d276dd4c3985f04e354a84da7fa907d807b16a6bcc4",
    "did:ope:79389e59831dfc30642c21c439d192b8e2f00f8119ce01a2b9d4d7d658676377",
    "did:ope:ba09f60a35d3c974ae5386b77dd609b46b318f97f948696b8eed79f21677513b",
    "did:ope:5bb777e9838312a9951d43b20bdb90292da836b8ed4240df10c220629b7944a0",
    "did:ope:88a9d7f8554e4cd2f051c178b5406a1ffc52694d831e2378b52c62274aee1f8a",
    "did:ope:c895280a0c8d0f21a704eba0f68ef9b1f477a5641aa0a9bb2275628111c6555e",
]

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


# --- HTTP ------------------------------------------------------------------


def _client() -> httpx.Client:
    return httpx.Client(
        timeout=HTTP_TIMEOUT_S,
        follow_redirects=True,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/ld+json, application/json;q=0.9",
            "Accept-Language": "en",
        },
    )


def _fetch(client: httpx.Client, did: str, *, debug: bool = False) -> tuple[bytes, str]:
    """GET one DDO. Returns (raw bytes, source URL)."""
    url = f"{DDO_BASE}/{did}"
    resp = client.get(url)
    if debug:
        ct = (resp.headers.get("content-type") or "").split(";")[0].strip()
        print(
            f"  {did[:20]}… HTTP {resp.status_code} content-type={ct!r} "
            f"bytes={len(resp.content)}",
            file=sys.stderr,
        )
    resp.raise_for_status()
    return resp.content, url


# --- Normalisation ---------------------------------------------------------


def _normalise(doc: dict) -> dict:
    """Wrap a flat AgrospAI DDO in the `@graph` envelope the sidecar expects.

    This is the *only* transform applied. Every predicate — including the
    whole `pontus-x:` extension vocabulary and the r5r HVD terms — rides
    through untouched, which is what makes these records a real test of
    E2's zero-loss claim rather than a rehearsal of it. In particular we
    do not synthesise `dct:publisher` from `dct:creator`, and we do not
    add the missing `locn:` prefix: both are properties of the source and
    belong in the measurement, not in the harvester.
    """
    node = {k: v for k, v in doc.items() if k != "@context"}
    context = doc.get("@context")
    out: dict = {}
    if context is not None:
        out["@context"] = context
    out["@graph"] = [node]
    return out


_PREFIX_RE = re.compile(r'"([A-Za-z][A-Za-z0-9._-]*):[^"]*"')
# Scheme-shaped strings that are values, not compact IRIs, and so are not
# evidence of a missing @context entry.
_NON_PREFIX = {"http", "https", "urn", "did", "data", "mailto", "ftp", "file"}


def _undeclared_prefixes(doc: dict) -> list[str]:
    """Compact-IRI prefixes used in the document but absent from @context.

    JSON-LD expansion drops such terms silently, so a record can lose
    content without any parser raising. Detected structurally (over keys
    and `@type`/`@id` values) rather than by regex over the whole blob,
    so a base64 `data:` URI in a description is not mistaken for a prefix.
    """
    ctx = doc.get("@context")
    declared = set(ctx.keys()) if isinstance(ctx, dict) else set()
    used: set[str] = set()

    def walk(node) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "@context":
                    continue
                if not k.startswith("@") and ":" in k:
                    used.add(k.split(":", 1)[0])
                if k in ("@type", "@id"):
                    for candidate in (v if isinstance(v, list) else [v]):
                        if isinstance(candidate, str) and ":" in candidate:
                            used.add(candidate.split(":", 1)[0])
                else:
                    walk(v)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(doc)
    return sorted(p for p in used - declared if p not in _NON_PREFIX)


def _flat_keys(node: dict) -> set[str]:
    return {k.split(":")[-1] if ":" in k else k for k in node}


def _richness_tier(node: dict) -> str:
    """Identical heuristic to `harvest_real._richness_tier`.

    Deliberately *not* re-tuned for this source. AgrospAI records carry
    `dct:creator` and no `dct:publisher`, so every record lands in `partial`.
    That is the honest reading of a shared metric: the tier is comparable
    across sources precisely because the definition does not move.
    """
    keys = _flat_keys(node)
    has_title = "title" in keys
    has_publisher = "publisher" in keys
    has_spatial = "spatial" in keys
    if has_title and has_publisher and has_spatial:
        return "rich"
    if has_title:
        return "partial"
    return "minimal"


# Prefix marking an input defect that makes the *output* fail SHACL under
# the augmenter's zero-loss invariant. `tests/test_geodcat_ap_conformance.py`
# reads this token to xfail the row: the sidecar is not permitted to repair
# client metadata, so inheriting an input violation is designed behaviour,
# and a corpus-driven gate should say so without hardcoding record ids.
VIOLATING_INPUT_MARKER = "SHACL-violating input:"

# Prefix marking an input defect that makes the record score as *lossy* in
# E2 even though no client assertion is discarded. Read by
# `tests/test_zeroloss_augmentation.py`. See `_rewritten_prefixes`.
ZERO_LOSS_EXEMPT_MARKER = "zero-loss-exempt:"


def _rewritten_prefixes(doc: dict) -> list[str]:
    """Prefixes the client left undeclared that the augmenter re-declares.

    A compact IRI whose prefix is missing from `@context` does not vanish —
    rdflib keeps it as a *relative* IRI, so `locn:geometry` parses as the
    literal term `locn:geometry`. The augmenter then runs
    `jsonld.ensure_context_prefixes(…, vocab.OUTPUT_CONTEXT_PREFIXES)`,
    which declares `locn`, and the very same term expands to
    `http://www.w3.org/ns/locn#geometry` on the output.

    Nothing the client asserted is dropped, but the predicate IRI changes,
    so E2's (predicate, object) diff — which compares by exact IRI, and
    should keep doing so — scores the triple as lost. Flagging it here
    keeps the gate honest about *why* the row is exempt instead of
    silently widening the metric until the number comes out right.
    """
    return [p for p in _undeclared_prefixes(doc) if p in vocab.OUTPUT_CONTEXT_PREFIXES]


def _violating_input_patterns(node: dict) -> list[str]:
    """Input defects known to propagate into a `sh:Violation` on the output.

    Both patterns below are invisible in the data.europa.eu half of the
    corpus — that harvester reconstructs records from a search API and
    emits IRI-shaped nodes throughout — which is precisely why a second
    source was worth harvesting.
    """
    found: list[str] = []

    # dcterms:license is rdfs:subPropertyOf dcterms:rights, and the vendored
    # shapes run with `inference="rdfs"`. A license given as a bare string
    # therefore entails `dct:rights "…"`, tripping DatasetShape's
    # sh:class dc1:RightsStatement and sh:nodeKind sh:BlankNodeOrIRI. An
    # IRI-shaped `{"@id": …}` value is fine; a JSON string is not.
    if isinstance(node.get("dct:license"), str):
        found.append(
            f"{VIOLATING_INPUT_MARKER} dct:license is a plain string literal "
            f"rather than an IRI node (dct:license rdfs:subPropertyOf "
            f"dct:rights, so DatasetShape's rights constraints fire)"
        )

    # skos:ConceptShape requires skos:inScheme to resolve to something typed
    # skos:ConceptScheme. AgrospAI references the AGROVOC scheme by IRI but
    # never types it, and nothing else in the graph supplies the type.
    untyped_schemes = sorted(_untyped_in_scheme_targets(node))
    if untyped_schemes:
        found.append(
            f"{VIOLATING_INPUT_MARKER} skos:inScheme target(s) carry no "
            f"skos:ConceptScheme type ({', '.join(untyped_schemes)})"
        )
    return found


def _untyped_in_scheme_targets(node) -> set[str]:
    """IRIs referenced by skos:inScheme that are never typed as a scheme."""
    targets: dict[str, bool] = {}

    def walk(n) -> None:
        if isinstance(n, dict):
            for k, v in n.items():
                if k == "skos:inScheme":
                    for t in (v if isinstance(v, list) else [v]):
                        if isinstance(t, dict) and "@id" in t:
                            types = t.get("@type")
                            typed = "skos:ConceptScheme" in (
                                types if isinstance(types, list) else [types]
                            )
                            targets[t["@id"]] = targets.get(t["@id"], False) or typed
                walk(v)
        elif isinstance(n, list):
            for item in n:
                walk(item)

    walk(node)
    return {iri for iri, typed in targets.items() if not typed}


def _known_issues(doc: dict, node: dict) -> str:
    """Machine-detected input issues, phrased like the synthetic rows'.

    E1's warning taxonomy is the authority on what the shapes think; this
    column exists so a reader can tell an input deficiency apart from an
    augmenter deficiency without re-running anything.
    """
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
    # An agent node that exists but names nobody. GeoDCAT-AP does not
    # flag it — `foaf:name ""` satisfies every cardinality and datatype
    # constraint the shapes impose — so it is invisible to E1 and worth
    # recording here: "conformant" and "useful" are not the same property.
    for term in ("dct:creator", "dct:publisher"):
        agent = node.get(term)
        if isinstance(agent, dict) and not (agent.get("foaf:name") or "").strip():
            if "foaf:name" in agent:
                issues.append(f"{term} present but foaf:name is empty")

    for prefix in _undeclared_prefixes(doc):
        issues.append(
            f"undeclared @context prefix {prefix}: (its terms parse as relative IRIs)"
        )
    for prefix in _rewritten_prefixes(doc):
        issues.append(
            f"{ZERO_LOSS_EXEMPT_MARKER} {prefix}: is undeclared in the client "
            f"@context but re-declared by the augmenter "
            f"(vocab.OUTPUT_CONTEXT_PREFIXES), so {prefix}:-prefixed predicate "
            f"IRIs differ between input and output; no client assertion is "
            f"discarded"
        )
    issues.extend(_violating_input_patterns(node))
    return "; ".join(issues)


_SLUG_RE = re.compile(r"[^a-z0-9-]+")


def _slug_for(did: str) -> str:
    slug = _SLUG_RE.sub("-", did.lower()).strip("-")
    return slug[:80] or hashlib.sha1(did.encode()).hexdigest()[:12]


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


# --- Main loop -------------------------------------------------------------


def harvest(*, debug: bool = False) -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    seen = _existing_source_urls()
    rows: list[dict] = []
    n_dupe = n_fetch_fail = n_parse_fail = 0
    retrieved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with _client() as client:
        for did in _DDOS:
            source_url = f"{DDO_BASE}/{did}"
            if source_url in seen:
                n_dupe += 1
                continue
            try:
                payload, source_url = _fetch(client, did, debug=debug)
            except Exception as e:  # noqa: BLE001
                n_fetch_fail += 1
                print(f"skip {source_url} (fetch): {e}", file=sys.stderr)
                continue
            try:
                doc = json.loads(payload.decode("utf-8"))
                if not isinstance(doc, dict):
                    raise RuntimeError(f"expected a JSON object, got {type(doc).__name__}")
                normalised = _normalise(doc)
                node = normalised["@graph"][0]
            except Exception as e:  # noqa: BLE001
                n_parse_fail += 1
                print(f"skip {source_url} (parse): {e}", file=sys.stderr)
                continue

            slug = _slug_for(did)
            (OUT_DIR / f"{slug}.raw.json").write_bytes(payload)
            with (OUT_DIR / f"{slug}.jsonld").open("w", encoding="utf-8") as f:
                json.dump(normalised, f, indent=2, ensure_ascii=False)
                f.write("\n")

            rows.append(
                {
                    "id": f"agrospai_{did.split(':')[-1][:16]}",
                    "path": str((OUT_DIR / f"{slug}.jsonld").relative_to(REPO_ROOT)),
                    "origin": "real",
                    "source": SOURCE_ID,
                    "richness_tier": _richness_tier(node),
                    "expected_path": "ai_ready",
                    "known_input_issues": _known_issues(doc, node) or sentinels.NONE_OBSERVED,
                    "source_url": source_url,
                    "retrieved_at": retrieved_at,
                }
            )
            seen.add(source_url)

    _append_manifest(rows)
    print(
        f"agrospai funnel: requested={len(_DDOS)} already_seen={n_dupe} "
        f"fetch_failed={n_fetch_fail} parse_failed={n_parse_fail} "
        f"accepted={len(rows)}",
        file=sys.stderr,
    )
    return len(rows)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument(
        "--debug",
        action="store_true",
        help="print per-DDO HTTP status, content-type and payload size to stderr",
    )
    args = p.parse_args()
    n = harvest(debug=args.debug)
    print(f"harvested {n} AgrospAI records -> {OUT_DIR}")
    print(f"manifest -> {MANIFEST}")


if __name__ == "__main__":
    main()
