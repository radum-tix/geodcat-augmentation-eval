"""Harvest GeoDCAT records from EDC federated catalogues (Task 1.5).

Fourth and fifth data-space participants, and the first two reached
through a live dataspace connector rather than a metadata catalogue.
CEADS (Common European Agricultural Data Space) and SAGE are both
Eclipse Dataspace Connector deployments operated by PSNC; when harvested
on 8 December 2026 each exposed a federated catalogue cache that answered
an unauthenticated `POST …/api/catalog-proxy/catalog/request` carrying an
EDC `QuerySpec`. PSNC removed that proxy on 10 December 2026 and both
catalogues now require authentication, so the request below is answered
with HTTP 405 and this harvester no longer returns records.

Why these are a genuinely different sample, and not two more catalogues:

    * Different producer. The other three sources are catalogues whose
      records a human or a crosswalk authored. These records are emitted
      by the connector itself: it takes an operator-registered asset and
      renders it as `dcat:Dataset` with an ODRL offer attached. The
      metadata author and the serialiser are different parties.
    * Different failure mode, and a systematic one. Every record carries
      a `dcat:distribution` block the connector synthesises from the
      asset's `dataAddress`: `dct:format` is a transfer-type token
      (`HttpData-PULL`) rather than a media type, and the
      `dcat:accessService` has neither `dcat:endpointURL` nor a title.
      So the dominant violations on this source are attributable to
      data-space infrastructure rather than to whoever described the
      data. No other source in the corpus can show that.
    * Different identifier discipline. Asset `@id`s are bare opaque
      strings (`slu-test-dataset-01`), not IRIs. See `_BASE_NOTE`.
    * Federation, visible in the data. One response contains one
      sub-catalogue per participant, each tagged with its
      `dspace:participantId` (a `did:web:`) and `edc:originator` (its DSP
      endpoint). CEADS carries two AgrospAI connectors and SAGE carries
      `grumets-creaf`, so the same organisations appear here *and* as
      their own sources — reached by a completely different route.

Records are capped at `MAX_RECORDS` per source and chosen round-robin
across participants, by sorted identifier — see `_selection`, which
explains why the obvious "first N as returned" is neither reproducible
nor representative here. Nothing is filtered for quality: the test
fixtures and half-populated assets a live data space actually contains
are the point, not a blemish on it, and the selection rule never reads a
record's content.

Output layout (per source):
    eval/corpus/real_<key>/_envelope.raw.json   complete response
    eval/corpus/real_<key>/<slug>.raw.json      dataset node as served
    eval/corpus/real_<key>/<slug>.jsonld        normalised (E1/E2 input)

The first two are as served except for one thing: presigned-URL signing
parameter values are blanked before anything is written, because one CEADS
asset arrives with a live S3 credential in it. See
`_redact_signing_params`; affected rows carry `REDACTED_CREDENTIAL_MARKER`
in `known_input_issues`, and `tests/test_corpus_hygiene.py` is the
repo-side gate.

Manifest: appends one row per record, one `source` value per data space.
Dedupe key is `source_url`, so re-runs do not duplicate rows.

Run:
    python -m eval.harvest_dataspace
    python -m eval.harvest_dataspace --debug
    python -m eval.harvest_dataspace --only sage
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin

import httpx

from eval import manifest_sentinels as sentinels

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST = REPO_ROOT / "eval" / "corpus" / "manifest.csv"

USER_AGENT = "timeworx-sidecar-eval/0.1 (+https://timeworx.io)"
HTTP_TIMEOUT_S = 90.0

# Cap per source. SAGE offers 244 datasets, two virtual participants
# contributing 210 of them; an uncapped harvest would let one data space
# outweigh the other five sources put together.
MAX_RECORDS = 50


@dataclass(frozen=True)
class DataSpace:
    key: str          # short name; also the corpus sub-directory suffix
    source_id: str    # `source` column value
    catalog_url: str  # federated-catalogue endpoint (POST, QuerySpec body)
    label: str


# The `source` ids name the data-space deployment rather than a single
# hostname, because no one host is the catalogue: the dashboard proxies the
# request, a connector answers it, and each participant's records arrive
# from its own `edc:originator`. Every such host sits under the domain used
# here, and the exact endpoint is recorded per row in `source_url`.
_DATA_SPACES: tuple[DataSpace, ...] = (
    DataSpace(
        key="ceads",
        source_id="ceads-data-space.apps.bst2.paas.psnc.pl",
        catalog_url=(
            "https://ceads-public-dashboard-ceads-data-space.apps.bst2.paas.psnc.pl"
            "/api/catalog-proxy/catalog/request"
        ),
        label="CEADS",
    ),
    DataSpace(
        key="sage",
        source_id="sage-data-space.apps.bst2.paas.psnc.pl",
        catalog_url=(
            "https://sage-public-dashboard-sage-data-space.apps.bst2.paas.psnc.pl"
            "/api/catalog-proxy/catalog/request"
        ),
        label="SAGE",
    ),
)

# The federated catalogue cache expects an EDC QuerySpec. Posting a
# `CatalogRequest` — the shape the DSP spec uses for a direct
# provider-to-consumer catalogue request — is rejected with
# `does not match expected types: [QuerySpec]`.
_QUERY_SPEC = {
    "@context": {"@vocab": "https://w3id.org/edc/v0.0.1/ns/"},
    "@type": "QuerySpec",
    "offset": 0,
    "limit": 500,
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

# Same contract as `eval/harvest_ad4gd.py`: the clause is derived by
# validating the *input*, and carries the property paths that already fail
# there so `tests/test_geodcat_ap_conformance.py` can assert the real claim
# (the augmenter adds no violation path) instead of excusing the row.
VIOLATING_INPUT_MARKER = "SHACL-violating input:"
_PATHS_PREFIX = "paths="

# Marker for a record that cannot be measured at all, because its input
# expands to no RDF. Both CI gates read it and skip, which is the point:
# an empty graph satisfies every SHACL shape and loses no triple, so left
# alone such a row reports as a conformant, zero-loss success on both
# experiments while saying nothing. Read by
# `tests/test_geodcat_ap_conformance.py` and
# `tests/test_zeroloss_augmentation.py`.
UNMEASURABLE_INPUT_MARKER = "unmeasurable-input:"
# `known_input_issues` is a "; "-joined clause list, so no single clause may
# contain that separator. Keep new messages semicolon-free.
_CLAUSE_SEP = "; "

_BASE_NOTE = (
    "dataset @id is a bare asset identifier rather than an IRI, so it "
    "resolves against the document base"
)

# Characters that cannot appear in an IRI. An `@id` containing one does not
# merely look wrong: once resolved against the base, pyld discards the node
# and everything under it, so the record parses to *zero* triples and no
# parser raises. See `_unusable_id` and `eval/run_e1_conformance` — a record
# that yields no dataset is reported as an evaluation error rather than
# silently counted as conformant, which an empty graph otherwise would be.
_IRI_FORBIDDEN_RE = re.compile(r"[\s<>\"{}|\\^`]")

_SLUG_RE = re.compile(r"[^a-z0-9._-]+")

# --- Credential redaction --------------------------------------------------
#
# One CEADS asset's `edc:baseUrl` carries a **presigned S3 URL**. Its
# signing parameters (`X-Amz-Credential`, `X-Amz-Security-Token`,
# `X-Amz-Signature`) are the one thing this harvester does not keep
# verbatim.
#
# Only the *values* of the signing parameters are replaced. The host, path,
# and every unsigned parameter stay exactly as served, so the record still
# shows what the connector publishes and the triple count does not move —
# a literal is still a literal.
#
# This is a third declared transform alongside the two in `_normalise`.
# Records it touches are marked in `known_input_issues` with
# `REDACTED_CREDENTIAL_MARKER`.
REDACTED_CREDENTIAL_MARKER = "redacted-credential:"

_REDACTED_VALUE = "REDACTED-BY-HARVESTER"

# Parameter names whose value authenticates the bearer. Deliberately only
# the unambiguous long forms: Azure SAS uses two-letter names (`sig`, `sv`,
# `se`, `sp`, `sr`) that collide with ordinary query parameters in the
# third-party URLs these catalogues point at, and blanking those would
# corrupt verbatim data to guard against a credential style neither source
# currently emits. Extend this list, with a test, if one appears.
_SIGNING_PARAMS = (
    "X-Amz-Credential",
    "X-Amz-Security-Token",
    "X-Amz-Signature",
    "X-Goog-Credential",
    "X-Goog-Signature",
)

# A URL inside a JSON string ends at `"`; a parameter ends at `&` or there.
# `\u0026` covers an escaped ampersand, which `json.dumps` does not emit
# but a server may.
_SIGNING_RE = re.compile(
    r"(?P<key>"
    + "|".join(re.escape(k) for k in _SIGNING_PARAMS)
    + r")=(?P<val>(?:(?!&|\\u0026|\"|\s).)+)",
    re.IGNORECASE,
)


def _redact_signing_params(text: str) -> tuple[str, int]:
    """Blank the values of presigned-URL signing parameters in `text`.

    Returns the redacted text and the number of values replaced. Operates
    on the serialised response rather than the parsed object so that the
    committed `_envelope.raw.json` and every per-record file are redacted
    by the same single pass and cannot drift apart.
    """
    n = 0

    def sub(m: "re.Match[str]") -> str:
        nonlocal n
        n += 1
        return f"{m.group('key')}={_REDACTED_VALUE}"

    return _SIGNING_RE.sub(sub, text), n


# --- HTTP ------------------------------------------------------------------


def _client() -> httpx.Client:
    return httpx.Client(
        timeout=HTTP_TIMEOUT_S,
        follow_redirects=True,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, application/ld+json;q=0.9",
            "Accept-Language": "en",
        },
    )


def _fetch_catalog(client: httpx.Client, ds: DataSpace, *, debug: bool = False) -> str:
    resp = client.post(ds.catalog_url, json=_QUERY_SPEC)
    if debug:
        ct = (resp.headers.get("content-type") or "").split(";")[0].strip()
        print(
            f"  POST {ds.catalog_url[:62]}… HTTP {resp.status_code} "
            f"content-type={ct!r} bytes={len(resp.content)}",
            file=sys.stderr,
        )
    resp.raise_for_status()
    return resp.text


# --- Response walking ------------------------------------------------------


def _sub_catalogs(payload: object) -> list[dict]:
    """One entry per participant. A single participant is not wrapped."""
    if isinstance(payload, dict):
        return [payload]
    if isinstance(payload, list):
        return [c for c in payload if isinstance(c, dict)]
    return []


def _datasets_of(catalog: dict) -> list[dict]:
    """`dcat:dataset` is a bare object when a participant offers exactly one.

    Iterating the dict directly would yield its keys, i.e. silently harvest
    strings instead of records, so the shape is normalised here rather than
    at each call site.
    """
    v = catalog.get("dcat:dataset")
    if isinstance(v, dict):
        return [v]
    if isinstance(v, list):
        return [d for d in v if isinstance(d, dict)]
    return []


def _selection(catalogs: list[dict], limit: int) -> list[tuple[dict, dict]]:
    """Which records to keep, as `(catalog, node)` in harvest order.

    The sub-catalogue travels with the node rather than being looked up by
    participant id afterwards: ids are assumed unique but nothing in the
    response guarantees it, and a collision would otherwise silently pair
    a record with another participant's `@context`.

    Two properties this needs, and the obvious "first `limit` as returned"
    has neither.

    *Deterministic.* The endpoint returns participants in a different order
    on every call, so taking a prefix of the response selects a different
    subset each run — two harvests minutes apart overlapped on 2 of 50
    records. Participants are therefore sorted by id, and each
    participant's records by `@id`, before anything is taken.

    *Spread across participants.* SAGE's 244 datasets include 118 from one
    virtual test participant and 92 from another; any prefix rule hands
    almost the whole sample to whichever of those sorts first. Records are
    taken round-robin instead, one per participant per pass, so a cap of 50
    over 9 participants keeps all 9 rather than 1.

    Neither rule looks at record content: nothing here reads a title, a
    licence or a validation result, so no record is preferred for being
    better formed than another. This decides *how many* come from each
    participant, never *which* participant deserves the slot.
    """
    buckets: list[tuple[dict, list[dict]]] = []
    for catalog in sorted(catalogs, key=_participant_of):
        nodes = sorted(
            _datasets_of(catalog), key=lambda n: str(n.get("@id") or n.get("edc:id") or "")
        )
        if nodes:
            buckets.append((catalog, nodes))

    picked: list[tuple[dict, dict]] = []
    depth = 0
    while len(picked) < limit and any(len(nodes) > depth for _, nodes in buckets):
        for catalog, nodes in buckets:
            if len(picked) >= limit:
                break
            if len(nodes) > depth:
                picked.append((catalog, nodes[depth]))
        depth += 1
    return picked


def _participant_of(catalog: dict) -> str:
    v = catalog.get("dspace:participantId") or catalog.get("participantId") or ""
    if isinstance(v, dict):
        return str(v.get("@id") or "")
    return str(v)


# --- Normalisation ---------------------------------------------------------


def _normalise(catalog: dict, node: dict, *, base: str) -> dict:
    """Wrap one dataset node in the `@graph` envelope the sidecar expects.

    Two transforms here, both recorded rather than silent. A third one
    happens earlier, on the whole response: see `_redact_signing_params`.

    1. The participant's `@context` is carried over verbatim, remote URL
       included. `https://w3id.org/edc/connector/management/v2` is vendored
       under `tests/fixtures/shacl/.../contexts/` and mapped in
       `tests.shacl_helpers`, so validation stays offline; it is also
       provably inert for these documents (every dataset node parses to a
       graph isomorphic to the one it yields with that entry removed).

    2. `@base` is pinned to the catalogue endpoint. The connector emits
       bare asset identifiers as `@id`, which JSON-LD resolves against the
       document's own URL — the endpoint this was fetched from. Saving the
       document to a file loses that URL and the identifiers would then
       resolve against the reader's working directory, making every
       focus-node IRI, and so every committed result file, depend on where
       the repository happens to sit on disk. Pinning the base preserves
       the IRIs the document already had; it does not invent them.
    """
    ctx = catalog.get("@context")
    if isinstance(ctx, list):
        ctx = list(ctx) + [{"@base": base}]
    elif isinstance(ctx, dict):
        ctx = {**ctx, "@base": base}
    else:
        ctx = [ctx, {"@base": base}] if ctx else {"@base": base}
    return {"@context": ctx, "@graph": [node]}


def _flat_keys(node: dict) -> set[str]:
    return {k.split(":")[-1] if ":" in k else k for k in node}


def _richness_tier(node: dict) -> str:
    """Same heuristic as the other three harvesters, deliberately unchanged.

    These records carry `edc:name` almost universally and `dct:title` on a
    minority, and the connector puts no `dct:publisher` on the dataset
    node, so most land in `minimal`. The tier is only comparable across
    sources because the definition does not move to flatter a catalogue.
    """
    keys = _flat_keys(node)
    if {"title", "publisher", "spatial"} <= keys:
        return "rich"
    if "title" in keys:
        return "partial"
    return "minimal"


def _unusable_id(asset_id: object) -> bool:
    """True when `@id` cannot resolve to a well-formed IRI.

    Kept separate from the general "it is a bare identifier" note because
    the consequences differ by a lot: a bare identifier resolves fine
    against the pinned base, whereas one containing a space resolves to
    something no parser will accept and the record vanishes in silence.
    """
    return isinstance(asset_id, str) and bool(_IRI_FORBIDDEN_RE.search(asset_id))


def _synthesised_distribution_defects(node: dict) -> list[str]:
    """Defects in the `dcat:distribution` block the connector generates.

    This is the systematic finding for this source, so it is detected
    structurally rather than asserted in prose: the transfer-type token in
    `dct:format` and the endpoint-less `dcat:accessService` are what make
    these records non-conformant, and neither was written by whoever
    described the dataset.
    """
    dists = node.get("dcat:distribution")
    dists = [dists] if isinstance(dists, dict) else (dists or [])
    bad_format: set[str] = set()
    n_no_endpoint = 0
    for dist in dists:
        if not isinstance(dist, dict):
            continue
        fmt = dist.get("dct:format")
        if isinstance(fmt, dict) and isinstance(fmt.get("@id"), str):
            token = fmt["@id"]
            # A media type would be an IRI or contain a slash; the connector
            # emits its own transfer-type vocabulary instead.
            if "://" not in token and "/" not in token:
                bad_format.add(token)
        svc = dist.get("dcat:accessService")
        svcs = [svc] if isinstance(svc, dict) else (svc or [])
        for s in svcs:
            if isinstance(s, dict) and not s.get("dcat:endpointURL"):
                n_no_endpoint += 1

    issues: list[str] = []
    if bad_format:
        issues.append(
            f"connector-synthesised dcat:distribution carries dct:format as a "
            f"transfer-type token rather than a media type "
            f"({', '.join(sorted(bad_format))})"
        )
    if n_no_endpoint:
        issues.append(
            f"{n_no_endpoint} connector-synthesised dcat:accessService node(s) "
            f"carry no dcat:endpointURL"
        )
    return issues


# --- Input-side SHACL probe ------------------------------------------------


def _input_violation_paths(doc: dict) -> Optional[list[str]]:
    """Property paths on which the *input* already fails the shapes.

    None means "could not check" (shapes not vendored, or pyshacl absent),
    which is a different thing from "nothing failed" and leaves the CI gate
    free to fall back to an xfail.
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
    ):
        if term not in keys:
            issues.append(f"missing {label}")

    # Not counted as "missing dcat:distribution": the connector always
    # supplies one. Whether it says anything useful is a separate clause.
    if "distribution" not in keys:
        issues.append("missing dcat:distribution")

    # The connector's own asset-property vocabulary standing in for DCAT
    # terms. Systematic across the source, like AD4GD's dct:abstract.
    if "title" not in keys and node.get("edc:name"):
        issues.append("carries edc:name in place of dct:title")

    asset_id = node.get("@id")
    if isinstance(asset_id, str) and "://" not in asset_id:
        issues.append(_BASE_NOTE)
    if _unusable_id(asset_id):
        issues.append(
            f"{UNMEASURABLE_INPUT_MARKER} dataset @id {asset_id!r} contains a "
            f"character no IRI may hold, so the resolved IRI is malformed and "
            f"JSON-LD expansion drops the whole node — the record parses to "
            f"zero triples, which no experiment can measure"
        )

    # Same defect class as AgrospAI: dct:license is rdfs:subPropertyOf
    # dct:rights and the shapes run with inference="rdfs", so a bare string
    # entails a dct:rights literal and trips the rights constraints.
    if isinstance(node.get("dct:license"), str):
        issues.append(
            "dct:license is a plain string literal rather than an IRI node "
            "(dct:license rdfs:subPropertyOf dct:rights so the rights "
            "constraints fire)"
        )

    issues.extend(_synthesised_distribution_defects(node))

    # Declared, not silent: this record as served carried a live bearer
    # credential, and the committed copy does not.
    if _REDACTED_VALUE in json.dumps(node):
        issues.append(
            f"{REDACTED_CREDENTIAL_MARKER} the catalogue served a presigned "
            f"URL whose signing parameter values are blanked in the committed "
            f"copy (see eval/harvest_dataspace._redact_signing_params) - "
            f"everything else is as served"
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


def _slug_for(asset_id: str) -> str:
    slug = _SLUG_RE.sub("-", str(asset_id).lower()).strip("-")
    return slug[:80] or "record"


# --- Main loop -------------------------------------------------------------


def harvest_one(ds: DataSpace, *, debug: bool = False) -> int:
    out_dir = REPO_ROOT / "eval" / "corpus" / f"real_{ds.key}"
    out_dir.mkdir(parents=True, exist_ok=True)
    seen = _existing_source_urls()
    rows: list[dict] = []
    n_participants = n_offered = n_dupe = n_slug_clash = 0
    retrieved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with _client() as client:
        raw = _fetch_catalog(client, ds, debug=debug)

    raw, n_redacted = _redact_signing_params(raw)
    if n_redacted:
        print(
            f"  redacted {n_redacted} presigned-URL signing parameter value(s) "
            f"from the response before writing anything to disk",
            file=sys.stderr,
        )

    # The complete response, with only the presigned-URL signing parameter
    # values blanked (see `_redact_signing_params`), so a reader can rebuild
    # every per-record file and see what was left on the floor by
    # MAX_RECORDS.
    (out_dir / "_envelope.raw.json").write_text(raw, encoding="utf-8")

    payload = json.loads(raw)
    catalogs = _sub_catalogs(payload)
    used_slugs: set[str] = set()

    for catalog in catalogs:
        n_participants += 1
        n_offered += len(_datasets_of(catalog))
        if debug:
            print(
                f"  participant {_participant_of(catalog) or '(unnamed)'}: "
                f"{len(_datasets_of(catalog))} dataset(s) offered",
                file=sys.stderr,
            )

    selected = _selection(catalogs, MAX_RECORDS)
    by_participant: dict[str, int] = {}

    for catalog, node in selected:
        participant = _participant_of(catalog)
        by_participant[participant] = by_participant.get(participant, 0) + 1

        asset_id = node.get("@id") or node.get("edc:id") or ""
        source_url = urljoin(ds.catalog_url, str(asset_id))
        if source_url in seen:
            n_dupe += 1
            continue

        slug = _slug_for(asset_id)
        if slug in used_slugs:
            # Distinct ids can slugify the same; keep both files.
            n_slug_clash += 1
            suffix = 2
            while f"{slug}-{suffix}" in used_slugs:
                suffix += 1
            slug = f"{slug}-{suffix}"
        used_slugs.add(slug)

        doc = _normalise(catalog, node, base=ds.catalog_url)

        with (out_dir / f"{slug}.raw.json").open("w", encoding="utf-8") as f:
            json.dump(node, f, indent=2, ensure_ascii=False)
            f.write("\n")
        with (out_dir / f"{slug}.jsonld").open("w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2, ensure_ascii=False)
            f.write("\n")

        rows.append(
            {
                "id": f"{ds.key}_{slug}",
                "path": str((out_dir / f"{slug}.jsonld").relative_to(REPO_ROOT)),
                "origin": "real",
                "source": ds.source_id,
                "richness_tier": _richness_tier(node),
                "expected_path": "ai_ready",
                "known_input_issues": _known_issues(
                    node, _input_violation_paths(doc)
                ),
                "source_url": source_url,
                "retrieved_at": retrieved_at,
            }
        )
        seen.add(source_url)

    _append_manifest(rows)
    spread = ", ".join(
        f"{p.split(':')[-1]}={n}" for p, n in sorted(by_participant.items())
    )
    print(
        f"{ds.key} funnel: participants={n_participants} offered={n_offered} "
        f"cap={MAX_RECORDS} already_seen={n_dupe} slug_clashes={n_slug_clash} "
        f"accepted={len(rows)}",
        file=sys.stderr,
    )
    print(f"{ds.key} per participant: {spread}", file=sys.stderr)
    return len(rows)


def harvest(*, only: Optional[str] = None, debug: bool = False) -> int:
    total = 0
    for ds in _DATA_SPACES:
        if only and ds.key != only:
            continue
        total += harvest_one(ds, debug=debug)
    return total


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument(
        "--only",
        choices=[d.key for d in _DATA_SPACES],
        help="harvest a single data space instead of all of them",
    )
    p.add_argument(
        "--debug",
        action="store_true",
        help="print HTTP status and per-participant dataset counts to stderr",
    )
    args = p.parse_args()
    n = harvest(only=args.only, debug=args.debug)
    print(f"harvested {n} data-space records")
    print(f"manifest -> {MANIFEST}")


if __name__ == "__main__":
    main()
