"""Generate `.zenodo.json` and `codemeta.json` from the repository itself.

Why this exists rather than a hand-typed deposit form: a typed
description goes stale when the corpus changes and nothing notices.

So the description is derived, not written: the record count and the
per-source breakdown come from `eval/corpus/manifest.csv`, the people
and identifiers come from `CITATION.cff`, and the version comes from
`pyproject.toml`. `--check` fails when the committed files disagree
with what the sources now say.

Sources of truth, each used for exactly what it is authoritative for:

| Source | What it supplies |
|---|---|
| `CITATION.cff` | title, creators and ORCIDs, keywords, concept DOI, dates, the paper |
| `pyproject.toml` | version, repository URL, declared Python |
| `eval/corpus/manifest.csv` | record counts, per-source breakdown, source URLs |
| `eval/results/provenance/` | the environment the committed results came from |

Nothing here contacts Zenodo, publishes anything, or needs a token.
Both outputs are files in the working tree; depositing them is a
separate, manual act described in `DEPOSIT.md`.

Usage:
    python -m eval.make_deposit_metadata            # write both files
    python -m eval.make_deposit_metadata --check    # verify, write nothing
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from eval import cff

REPO_ROOT = Path(__file__).resolve().parent.parent
CITATION = REPO_ROOT / "CITATION.cff"
PYPROJECT = REPO_ROOT / "pyproject.toml"
MANIFEST = REPO_ROOT / "eval" / "corpus" / "manifest.csv"
ZENODO_JSON = REPO_ROOT / ".zenodo.json"
CODEMETA_JSON = REPO_ROOT / "codemeta.json"

#: How each manifest `source` value is described to a reader who has
#: never seen this repository. Derived counts are paired with these
#: labels, so a source added to the corpus without a label here makes
#: this script fail rather than quietly vanish from the description.
SOURCE_LABELS: dict[str, str] = {
    "data.europa.eu": "the EU Open Data Portal",
    "catalogue.grumets.cat": "the AD4GD catalogue (GeoNetwork, CREAF)",
    "sage-data-space.apps.bst2.paas.psnc.pl": (
        "the SAGE federated catalogue (Eclipse Dataspace Connector, PSNC)"
    ),
    "ceads-data-space.apps.bst2.paas.psnc.pl": (
        "the CEADS federated catalogue (Eclipse Dataspace Connector, PSNC)"
    ),
    "dcat.agrospai.udl.cat": "the AgrospAI DCAT proxy (Universitat de Lleida)",
    "synthetic": "synthetic stress-test variants authored for this evaluation",
}

#: Sources that are harvested from somewhere, in the order the
#: description lists them (largest first is set by the counts, not here).
#: `synthetic` is excluded because it has no upstream to relate to.
_NOT_HARVESTED = {"synthetic"}


# --------------------------------------------------------------- inputs


def read_version() -> str:
    """The version, from pyproject.toml, without a TOML dependency.

    `tomllib` would do, but this file is also read by the release-
    metadata test with a regex, and two readers that can disagree are
    worse than one that is obviously narrow.
    """
    text = PYPROJECT.read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit("pyproject.toml has no version")
    return match.group(1)


def read_repo_url() -> str:
    text = PYPROJECT.read_text(encoding="utf-8")
    match = re.search(r'^Repository\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit("pyproject.toml declares no Repository URL")
    return match.group(1).rstrip("/")


def read_manifest() -> list[dict[str, str]]:
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def source_counts(rows: list[dict[str, str]]) -> list[tuple[str, int]]:
    """Counts per source, largest first, ties broken by name.

    Sorted deterministically because this feeds a file under version
    control: a dict-order change must never show up as a diff.
    """
    counts = collections.Counter(row["source"] for row in rows)
    unlabelled = sorted(set(counts) - set(SOURCE_LABELS))
    if unlabelled:
        raise SystemExit(
            "these corpus sources have no label in SOURCE_LABELS, so they "
            "would be missing from the deposit description: "
            + ", ".join(unlabelled)
        )
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def source_origins(rows: list[dict[str, str]]) -> dict[str, str]:
    """The retrieval origin per source: scheme://host of its records.

    Derived rather than typed so a re-harvest against a moved endpoint
    cannot leave a stale URL in the deposit.
    """
    out: dict[str, str] = {}
    for row in rows:
        source, url = row["source"], row.get("source_url", "")
        if source in _NOT_HARVESTED or source in out:
            continue
        if url.startswith(("http://", "https://")):
            parts = urlsplit(url)
            out[source] = f"{parts.scheme}://{parts.netloc}"
    return out


def environment_note() -> str:
    """The environment the committed results came out of, from a record."""
    records = sorted((REPO_ROOT / "eval" / "results" / "provenance").glob("*.prov.json"))
    if not records:
        return ""
    env = json.loads(records[0].read_text(encoding="utf-8")).get("environment", {})
    python = env.get("python", "")
    impl = env.get("python_implementation", "")
    platform = env.get("platform", "")
    if not python:
        return ""
    return f"Python {python} ({impl}) on {platform}"


# ---------------------------------------------------------- description


def _creators(data: dict) -> list[dict[str, str]]:
    out = []
    for author in data["authors"]:
        entry = {
            "name": f"{author['family-names']}, {author['given-names']}",
            "affiliation": author.get("affiliation", ""),
        }
        orcid = author.get("orcid")
        if orcid:
            # Zenodo wants the bare identifier, not the resolver URL.
            entry["orcid"] = orcid.rsplit("/", 1)[-1]
        out.append({k: v for k, v in entry.items() if v})
    return out


def build_description(data: dict, rows: list[dict[str, str]]) -> str:
    """The deposit description, as the HTML subset Zenodo renders.

    Ordered by what a stranger needs before they can use the files, and
    the licensing position is first because it is the one thing the
    published record currently gets wrong.
    """
    counts = source_counts(rows)
    total = len(rows)
    paper = data["preferred-citation"]["title"]
    env = environment_note()

    items = "\n".join(
        f"    <li><strong>{n}</strong> &mdash; {SOURCE_LABELS[source]}</li>"
        for source, n in counts
    )

    return f"""<p>Reproducible evaluation framework and corpus for measuring
GeoDCAT-AP 3.0 / SHACL conformance, zero-loss metadata augmentation, MS
COCO toolchain compatibility and sidecar overhead in a Data Space
metadata augmentation pipeline. This is the artifact for the paper
&ldquo;{paper}&rdquo;.</p>

<p><strong>Licensing is not uniform across this deposit, and Zenodo&rsquo;s
single licence field cannot express that.</strong> The field below states
<code>Apache-2.0</code>, which is correct for the code and for nothing
else. Per artefact:</p>
<ul>
  <li><code>Apache-2.0</code> &mdash; the code.</li>
  <li><code>CC-BY-4.0</code> &mdash; our own data contributions: the
      selection, the conversions, the result tables and the synthetic
      fixtures.</li>
  <li><code>CC0-1.0</code> &mdash; the descriptive metadata we authored,
      which is the corpus manifest. Metadata is licensed separately
      from, and more openly than, the material it describes, so a
      catalogue can harvest it without reasoning about terms.</li>
  <li><strong>No licence is asserted</strong> over the harvested
      third-party records under <code>eval/corpus/</code>. They are
      redistributed with the consent of their operators where consent
      was sought, and they are not ours to license. The per-source
      position, and a contact for removal, is in <code>NOTICE</code>.</li>
  <li>Vendored third-party material keeps its upstream licence,
      including <code>EUPL-1.2</code>.</li>
</ul>
<p>Read <code>LICENSE-DATA</code> and <code>NOTICE</code> before reusing
any of the data. One further carve-out: the maize worked example derives
from a <code>CC-BY-NC-4.0</code> asset, so parts of it are outside the
CC-BY-4.0 grant.</p>

<p><strong>Corpus: {total} metadata records</strong> across
{len(counts)} sources.</p>
<ul>
{items}
</ul>

<p>Each source is an <strong>observation of a catalogue rather than a
sample of it</strong>, so no conformance figure here generalises to the
catalogue it came from, let alone beyond it. Conformance is reported
per source and <strong>never pooled</strong>.
<code>eval/README.md</code> states the limits of what the CEADS and SAGE
figures can support.</p>

<p><strong>Also included:</strong> vendored GeoDCAT-AP 3.0 SHACL shapes,
pinned by upstream URL and SHA-256; four experiment runners (E1&ndash;E4);
a corpus-hygiene gate; per-run provenance records giving the command,
commit, environment and input and output hashes for every committed
table; a data dictionary for every result CSV and a JSON Schema for the
12 of the 24 that declare one; and the pre-computed tables behind the
paper&rsquo;s evaluation section.</p>

<p><strong>Reproducing it:</strong> <code>make verify</code> runs six
gates, one of which re-runs the deterministic experiments and
byte-compares the result against what is committed.
<code>REPRODUCIBILITY.md</code> states what each gate proves, what
&ldquo;the same&rdquo; means for each experiment, and what cannot be
reproduced from this deposit at all.{f" The committed results were produced under {env}." if env else ""}</p>

<p><strong>Self-assessment:</strong> <code>FAIR-ASSESSMENT.md</code>
assesses this artifact against all fifteen FAIR sub-principles and
against FAIR4RS, with evidence for each verdict, and reports no
score. <code>DECISIONS.md</code> records the decisions taken
and what else was defensible at each.</p>

<p><strong>If this record is ever withdrawn</strong>, Zenodo replaces it
with a tombstone page stating the reason, and the metadata and files are
preserved rather than deleted. We will not request deletion of a
published version; a correction is published as a new version under the
same concept DOI, and <code>CHANGELOG.md</code> states whether the
numbers remain comparable.</p>"""


# ------------------------------------------------------------- renderers


def build_zenodo(data: dict, rows: list[dict[str, str]]) -> dict:
    version = read_version()
    repo = read_repo_url()
    related = [
        {
            "identifier": f"{repo}/tree/v{version}",
            "relation": "isSupplementTo",
            "resource_type": "software",
            "scheme": "url",
        }
    ]
    origins = source_origins(rows)
    for source, _ in source_counts(rows):
        if source in origins:
            related.append(
                {
                    "identifier": origins[source],
                    "relation": "isDerivedFrom",
                    "resource_type": "dataset",
                    "scheme": "url",
                }
            )

    return {
        # Generated: see eval/make_deposit_metadata.py. Not hand-edited.
        "upload_type": "software",
        "title": data["title"],
        "description": build_description(data, rows),
        "creators": _creators(data),
        "keywords": list(data["keywords"]),
        "license": "apache-2.0",
        "access_right": "open",
        "version": f"v{version}",
        "language": "eng",
        "related_identifiers": related,
        # No `isVersionOf` here. It is not an accepted relation in
        # Zenodo's deposit metadata — the documented vocabulary has
        # isSupplementTo and isDerivedFrom, both used above, but version
        # linking is not something a depositor declares. Zenodo derives
        # it from the concept DOI and emits it to DataCite, where the
        # minted record for v1.0.4 does carry `IsVersionOf` the concept
        # DOI. Declaring it by hand would at best be ignored.
        "notes": (
            "The licence field states Apache-2.0, which is correct for the "
            "code and not for the harvested corpus. See the description, "
            "LICENSE-DATA and NOTICE for the per-artefact position. The "
            "relation to the paper is stated in the description rather than "
            "as a related identifier, because the paper has no DOI yet; it "
            "is added here on acceptance."
        ),
    }


def build_codemeta(data: dict, rows: list[dict[str, str]]) -> dict:
    version = read_version()
    repo = read_repo_url()
    concept_doi = str(data["doi"])
    authors = []
    for author in data["authors"]:
        entry: dict[str, object] = {
            "@type": "Person",
            "familyName": author["family-names"],
            "givenName": author["given-names"],
        }
        if author.get("orcid"):
            entry["@id"] = author["orcid"]
        if author.get("affiliation"):
            entry["affiliation"] = {
                "@type": "Organization",
                "name": author["affiliation"],
            }
        authors.append(entry)

    env = environment_note()
    return {
        "@context": "https://doi.org/10.5063/schema/codemeta-2.0",
        "@type": "SoftwareSourceCode",
        "identifier": f"https://doi.org/{concept_doi}",
        "name": data["title"],
        "version": version,
        "description": (
            "Reproducible evaluation framework and corpus for measuring "
            "GeoDCAT-AP 3.0 / SHACL conformance, zero-loss metadata "
            f"augmentation, MS COCO toolchain compatibility and sidecar "
            f"overhead. Corpus of {len(rows)} metadata records across "
            f"{len(source_counts(rows))} sources. Licensing is not uniform: "
            "the code is Apache-2.0, our data contributions are CC-BY-4.0, "
            "the metadata we authored is CC0-1.0, and no licence is asserted "
            "over the harvested third-party records. See LICENSE-DATA."
        ),
        "author": authors,
        "codeRepository": repo,
        "datePublished": str(data["date-released"]),
        "dateModified": str(data["date-released"]),
        "license": [
            "https://spdx.org/licenses/Apache-2.0",
            "https://spdx.org/licenses/CC-BY-4.0",
            "https://spdx.org/licenses/CC0-1.0",
        ],
        "programmingLanguage": {
            "@type": "ComputerLanguage",
            "name": "Python",
            "version": "3.11",
        },
        "runtimePlatform": f"Python 3.11{f' ({env})' if env else ''}",
        "operatingSystem": [
            "macOS (the committed results were produced here)",
            "Linux (CI runs the same six gates on ubuntu-24.04)",
        ],
        "developmentStatus": "active",
        "applicationCategory": "Research software",
        "keywords": list(data["keywords"]),
        "readme": f"{repo}/blob/main/README.md",
        "softwareHelp": f"{repo}/blob/main/REPRODUCIBILITY.md",
        "referencePublication": {
            "@type": "ScholarlyArticle",
            "name": data["preferred-citation"]["title"],
            "description": (
                "Submitted to the ESWC 2027 In-Use track and not accepted "
                "at the time of this release, so it has no DOI. This entry "
                "carries the title only and is completed on acceptance."
            ),
        },
        "relatedLink": [
            f"https://doi.org/{concept_doi}",
            f"{repo}/blob/main/FAIR-ASSESSMENT.md",
        ],
        "contIntegration": f"{repo}/actions/workflows/verify.yml",
        "issueTracker": f"{repo}/issues",
    }


def render(payload: dict) -> str:
    """Stable JSON: sorted nowhere, indented two, one trailing newline.

    Key order follows insertion order above, which is editorial: a
    reader opening the file should meet the title before the keywords.
    Sorting would scatter that for no gain, and the order is stable
    because it is written down rather than derived from a set.
    """
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


# ----------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate .zenodo.json and codemeta.json from the repository."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify the committed files match the sources; write nothing",
    )
    args = parser.parse_args(argv)

    data = cff.load(CITATION)
    rows = read_manifest()
    wanted = {
        ZENODO_JSON: render(build_zenodo(data, rows)),
        CODEMETA_JSON: render(build_codemeta(data, rows)),
    }

    if args.check:
        stale = []
        for path, text in wanted.items():
            name = path.relative_to(REPO_ROOT)
            if not path.is_file():
                stale.append(f"{name}: missing")
            elif path.read_text(encoding="utf-8") != text:
                stale.append(f"{name}: does not match the sources")
        if stale:
            print("deposit metadata is stale:", file=sys.stderr)
            for line in stale:
                print(f"  {line}", file=sys.stderr)
            print(
                "\nrun: python -m eval.make_deposit_metadata",
                file=sys.stderr,
            )
            return 1
        counts = source_counts(rows)
        print(
            f"deposit metadata matches: {len(rows)} records, "
            f"{len(counts)} sources, version {read_version()}"
        )
        return 0

    for path, text in wanted.items():
        path.write_text(text, encoding="utf-8")
        print(f"wrote {path.relative_to(REPO_ROOT)}")
    counts = source_counts(rows)
    print(f"  {len(rows)} records across {len(counts)} sources:")
    for source, n in counts:
        print(f"    {n:3d}  {source}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
