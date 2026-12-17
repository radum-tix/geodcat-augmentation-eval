"""Gates on the deposit layer.

Each assertion covers a way the generated deposit files could go wrong
without anyone noticing:

- the description drifting from the corpus
  (`test_zenodo_description_counts_match_the_corpus`)
- the licensing position is stated in a field that cannot hold it, so
  the description has to carry it (`test_zenodo_description_states_...`)
- a crate that parses is not a crate that resolves
  (`test_ro_crate_has_no_dangling_references`)
- a generator that reads the working tree rather than git can package a
  secret (`test_archive_builder_refuses_live_credentials`)
- a hand-rolled YAML reader can disagree with a real one
  (`test_cff_reader_agrees_with_pyyaml`)

No network, no third-party dependency. The `rocrate` and `jsonschema`
validators live in `requirements-metadata.txt` and are run by hand; see
that file for why they are not in the locked environment.
"""

from __future__ import annotations

import csv
import json
import pathlib
import re
import subprocess
import sys
import tempfile

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from eval import cff  # noqa: E402
from eval.make_deposit_archives import _refuse_live_credentials  # noqa: E402
from eval.make_deposit_metadata import (  # noqa: E402
    SOURCE_LABELS,
    build_zenodo,
    build_codemeta,
    read_manifest,
)

ZENODO = REPO_ROOT / ".zenodo.json"
CODEMETA = REPO_ROOT / "codemeta.json"
CRATE = REPO_ROOT / "ro-crate-metadata.json"


@pytest.fixture(scope="module")
def zenodo() -> dict:
    return json.loads(ZENODO.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def codemeta() -> dict:
    return json.loads(CODEMETA.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def crate() -> dict:
    return json.loads(CRATE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def manifest() -> list[dict[str, str]]:
    return read_manifest()


# --- the files exist and are what they claim -------------------------


@pytest.mark.parametrize("path", [ZENODO, CODEMETA, CRATE])
def test_deposit_files_exist_and_parse(path: pathlib.Path):
    assert path.is_file(), f"{path.name} is missing; run `make deposit-metadata`"
    json.loads(path.read_text(encoding="utf-8"))


def test_generated_files_match_their_sources():
    """The gate itself, as a test, so `pytest` alone catches drift too."""
    for module in ("eval.make_deposit_metadata", "eval.make_ro_crate"):
        result = subprocess.run(
            [sys.executable, "-m", module, "--check"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, (
            f"{module} --check failed:\n{result.stdout}\n{result.stderr}"
        )


# --- the defect that started this ------------------------------------


def test_zenodo_description_counts_match_the_corpus(zenodo, manifest):
    """Asserted against the manifest rather than against a literal."""
    total = len(manifest)
    assert f"Corpus: {total} metadata records" in zenodo["description"]
    sources = {row["source"] for row in manifest}
    assert f"across\n{len(sources)} sources" in zenodo["description"] or (
        f"across {len(sources)} sources" in zenodo["description"]
    )


def test_every_corpus_source_is_named_in_the_description(zenodo, manifest):
    """A source with no label would silently vanish from the deposit."""
    counts: dict[str, int] = {}
    for row in manifest:
        counts[row["source"]] = counts.get(row["source"], 0) + 1
    missing = [s for s in counts if s not in SOURCE_LABELS]
    assert not missing, f"sources with no label: {missing}"
    for source, n in counts.items():
        label = SOURCE_LABELS[source]
        assert label in zenodo["description"], f"{source}: label absent"
        assert f"<strong>{n}</strong> &mdash; {label}" in zenodo["description"], (
            f"{source}: count {n} is not stated next to its label"
        )


def test_codemeta_record_count_matches(codemeta, manifest):
    assert f"{len(manifest)} metadata records" in codemeta["description"]


# --- licensing: the fail verdict in FAIR-ASSESSMENT.md ---------------


def test_zenodo_description_states_the_real_licensing_position(zenodo):
    """Zenodo's single licence field is wrong for most of the files.

    It cannot be made right, so the description must carry the real
    position. These are the five statements LICENSE-DATA makes.
    """
    description = zenodo["description"]
    for needed in (
        "Apache-2.0",
        "CC-BY-4.0",
        "CC0-1.0",
        "No licence is asserted",
        "LICENSE-DATA",
        "NOTICE",
        "EUPL-1.2",
    ):
        assert needed in description, f"the description does not mention {needed}"


def test_zenodo_licence_field_is_acknowledged_as_incomplete(zenodo):
    """If the field says apache-2.0, the record must say why that is partial.

    Were someone to "fix" this by deleting the caveat, the deposit would
    be back to claiming one licence for a mixed-licence artifact, which
    is the R1.1 failure.
    """
    assert zenodo["license"] == "apache-2.0"
    caveat = "single licence field cannot express"
    assert caveat in zenodo["description"]
    assert "correct for the code and not for the harvested corpus" in zenodo["notes"]


def test_no_licence_is_claimed_over_the_harvested_corpus(zenodo, crate):
    """The one statement that is not ours to make."""
    assert "not ours to license" in json.dumps(crate)
    assert "No licence is asserted" in zenodo["description"]


# --- the withdrawal position (FAIR A2) -------------------------------


def test_zenodo_description_states_a_withdrawal_position(zenodo):
    description = zenodo["description"]
    assert "tombstone" in description
    assert "will not request deletion" in description


# --- the crate -------------------------------------------------------


def test_ro_crate_declares_its_conformance(crate):
    descriptor = next(
        node for node in crate["@graph"] if node["@id"] == "ro-crate-metadata.json"
    )
    assert descriptor["conformsTo"] == {"@id": "https://w3id.org/ro/crate/1.1"}
    assert descriptor["about"] == {"@id": "./"}


def test_ro_crate_has_no_dangling_references(crate):
    """A `conformsTo` pointing at an undescribed local file is a broken link."""
    graph = crate["@graph"]
    known = {node["@id"] for node in graph}
    dangling: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "@id" and len(node) == 1:
                    if value not in known and not value.startswith(("http", "#")):
                        dangling.add(value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(graph)
    assert not dangling, f"referenced but never described: {sorted(dangling)}"


def test_ro_crate_local_entities_exist_on_disk(crate):
    missing = [
        node["@id"]
        for node in crate["@graph"]
        if not node["@id"].startswith(("http", "#"))
        and node["@id"] != "./"
        and not (REPO_ROOT / node["@id"]).exists()
    ]
    assert not missing, f"described but not present: {missing}"


def test_ro_crate_ids_are_unique(crate):
    ids = [node["@id"] for node in crate["@graph"]]
    duplicates = {i for i in ids if ids.count(i) > 1}
    assert not duplicates, f"duplicate @ids: {sorted(duplicates)}"


def test_every_gated_result_has_a_generating_action(crate):
    """And every E4 file has none, rather than a fabricated one.

    The honesty constraint that matters most in the crate: a reader who
    follows `wasGeneratedBy` must land on a run that actually happened.
    """
    graph = {node["@id"]: node for node in crate["@graph"]}
    gated = set()
    for record in sorted(
        (REPO_ROOT / "eval" / "results" / "provenance").glob("*.prov.json")
    ):
        data = json.loads(record.read_text(encoding="utf-8"))
        gated.update(out["path"] for out in data["outputs"])

    for path, node in graph.items():
        if not path.startswith("eval/results/") or not path.endswith(".csv"):
            continue
        if path in gated:
            assert "wasGeneratedBy" in node, f"{path} has a record but no action"
            action = graph[node["wasGeneratedBy"]["@id"]]
            assert action["@type"] == "CreateAction"
            assert "sha256" in node, f"{path} has no hash"
        else:
            assert "wasGeneratedBy" not in node, (
                f"{path} has no provenance record, so the crate must not "
                "claim an action produced it"
            )
            assert "No provenance record" in node.get("description", "")


def test_crate_hashes_come_from_the_provenance_records(crate):
    """Never recomputed here: that would defeat `provenance --verify`."""
    graph = {node["@id"]: node for node in crate["@graph"]}
    checked = 0
    for record in sorted(
        (REPO_ROOT / "eval" / "results" / "provenance").glob("*.prov.json")
    ):
        data = json.loads(record.read_text(encoding="utf-8"))
        for out in data["outputs"]:
            node = graph.get(out["path"])
            if node and "sha256" in node:
                assert node["sha256"] == out["sha256"], out["path"]
                assert node["contentSize"] == out["bytes"], out["path"]
                checked += 1
    assert checked >= 10, f"only {checked} hashes cross-checked"


def test_crate_records_that_runs_were_not_independent(crate):
    """The 'tested by others' failure must not be invisible in the crate."""
    agent = next(node for node in crate["@graph"] if node["@id"] == "#author-team")
    assert "No run in this crate was performed independently" in agent["description"]


# --- the archive builder ---------------------------------------------

#: (fires?, label, bytes). The quiet cases are shapes the real corpus
#: contains: a presigned URL whose three secret values were replaced
#: with REDACTED-BY-HARVESTER, leaving the parameter names behind. A
#: check that keyed off the names would fire on all 329 corpus files
#: and be switched off within a day.
_CREDENTIAL_CASES = (
    (True, "live signature", b'{"u":"?X-Amz-Signature=9f8e7d6c5b4a39281716151413121110ff00aabb"}'),
    (True, "live credential", b'{"u":"?X-Amz-Credential=AKIAIOSFODNN7EXAMPLE%2F20260101%2Feu"}'),
    (True, "access key id", b"config: AKIAIOSFODNN7EXAMPLE"),
    (True, "bearer token", b"Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9abcdef"),
    (True, "private key", b"-----BEGIN RSA PRIVATE KEY-----\nMIIE"),
    (False, "redacted signature", b'{"u":"?X-Amz-Signature=REDACTED-BY-HARVESTER"}'),
    (False, "redacted credential", b'{"u":"?X-Amz-Credential=REDACTED-BY-HARVESTER&X-Amz-Date=20260922T054518Z"}'),
    (False, "algorithm and expiry only", b'{"u":"?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Expires=604800"}'),
    (False, "the word bearer in prose", b"This record bears no relation to the others."),
    (False, "prose about credentials", b"A presigned URL carries X-Amz-Credential, which we redact."),
)


@pytest.mark.parametrize("should_fire,label,payload", _CREDENTIAL_CASES)
def test_archive_builder_refuses_live_credentials(
    should_fire: bool, label: str, payload: bytes
):
    with tempfile.TemporaryDirectory() as tmp:
        probe = pathlib.Path(tmp) / "probe.json"
        probe.write_bytes(payload)
        try:
            _refuse_live_credentials([(probe, "probe.json")])
            fired = False
        except SystemExit:
            fired = True
    assert fired is should_fire, (
        f"the credential check {'missed' if should_fire else 'wrongly flagged'}: {label}"
    )


def test_the_real_corpus_passes_the_credential_check():
    """Guard the guard: if this ever fails, do not relax the check."""
    from eval.make_deposit_archives import _members

    for kind in ("corpus", "results"):
        _refuse_live_credentials(_members(kind))


def test_licensing_travels_with_every_archive():
    """A corpus archive downloaded alone must still state its licensing."""
    from eval.make_deposit_archives import _members

    for kind in ("corpus", "results"):
        names = {name for _, name in _members(kind)}
        for needed in ("LICENSE-DATA", "NOTICE", "README.md", "CITATION.cff"):
            assert needed in names, f"{kind} archive omits {needed}"


# --- the CFF reader --------------------------------------------------


def test_cff_reader_agrees_with_pyyaml():
    """Cross-check the hand-rolled reader against a real YAML parser.

    PyYAML is not in `requirements.lock` on purpose — depending on it
    would work for the author and fail for anyone building from the
    lock. So it cannot be required here either; when it is absent this
    skips, and the reader's own tests below still run.
    """
    yaml = pytest.importorskip("yaml", reason="PyYAML is not a declared dependency")
    mine = cff.load(REPO_ROOT / "CITATION.cff")
    theirs = yaml.safe_load((REPO_ROOT / "CITATION.cff").read_text(encoding="utf-8"))

    def norm(value):
        if isinstance(value, dict):
            return {k: norm(v) for k, v in value.items()}
        if isinstance(value, list):
            return [norm(v) for v in value]
        if isinstance(value, str):
            return value.strip()
        return str(value) if not isinstance(value, (int, float, bool, type(None))) else value

    assert norm(mine) == norm(theirs)


def test_cff_reader_reads_the_constructs_the_file_uses():
    data = cff.load(REPO_ROOT / "CITATION.cff")
    assert data["cff-version"] == "1.2.0"
    assert isinstance(data["authors"], list) and len(data["authors"]) == 9
    # A folded scalar must come back as one line, not with newlines.
    assert "\n" not in data["abstract"].strip()
    # Unicode in an affiliation must survive.
    assert any("Mathématiques" in (a.get("affiliation") or "") for a in data["authors"])
    # A URL with a fragment-like tail must not be truncated as a comment.
    orcids = [a["orcid"] for a in data["authors"] if a.get("orcid")]
    assert len(orcids) == 8
    assert all(o.startswith("https://orcid.org/") for o in orcids)
    # Nested mapping inside a sequence item.
    assert data["preferred-citation"]["type"] == "article"
    assert len(data["preferred-citation"]["authors"]) == 9


def test_the_paper_and_artifact_credit_lists_agree():
    """The artifact's creators and the paper's authors are the same
    nine people, so the two lists are kept in step."""
    data = cff.load(REPO_ROOT / "CITATION.cff")
    creators = [a["family-names"] for a in data["authors"]]
    paper = [a["family-names"] for a in data["preferred-citation"]["authors"]]
    assert creators == paper


@pytest.mark.parametrize(
    "text",
    [
        "keys: [a, b]",
        "keys: {a: 1}",
        "base: &anchor value",
        "ref: *anchor",
    ],
)
def test_cff_reader_refuses_what_it_does_not_implement(text: str):
    """A parser that guesses is worse than one that stops."""
    with pytest.raises(cff.CffError):
        cff.loads(text)


# --- cross-file agreement --------------------------------------------


def test_creators_agree_across_every_metadata_file(zenodo, codemeta):
    data = cff.load(REPO_ROOT / "CITATION.cff")
    expected = [
        f"{a['family-names']}, {a['given-names']}" for a in data["authors"]
    ]
    assert [c["name"] for c in zenodo["creators"]] == expected
    assert [
        f"{a['familyName']}, {a['givenName']}" for a in codemeta["author"]
    ] == expected


def test_orcids_agree_and_are_bare_in_zenodo(zenodo):
    data = cff.load(REPO_ROOT / "CITATION.cff")
    cff_orcids = {
        a["orcid"].rsplit("/", 1)[-1] for a in data["authors"] if a.get("orcid")
    }
    zenodo_orcids = {c["orcid"] for c in zenodo["creators"] if "orcid" in c}
    assert zenodo_orcids == cff_orcids
    for orcid in zenodo_orcids:
        assert re.fullmatch(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", orcid), orcid


def test_version_agrees_across_the_deposit_files(zenodo, codemeta, crate):
    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE).group(1)
    assert zenodo["version"] == f"v{version}"
    assert codemeta["version"] == version
    root = next(node for node in crate["@graph"] if node["@id"] == "./")
    assert root["version"] == version


def test_the_github_relation_points_at_this_version(zenodo):
    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE).group(1)
    supplements = [
        r for r in zenodo["related_identifiers"] if r["relation"] == "isSupplementTo"
    ]
    assert len(supplements) == 1
    assert supplements[0]["identifier"].endswith(f"/tree/v{version}")


def test_the_concept_doi_is_not_declared_as_a_relation(zenodo):
    """`isVersionOf` is not a relation a depositor declares.

    Zenodo derives version linking from the concept DOI and emits
    `IsVersionOf` to DataCite itself; it is not in the deposit API's
    documented relation vocabulary.
    """
    assert not [
        r for r in zenodo["related_identifiers"] if r["relation"] == "isVersionOf"
    ]


def test_each_harvested_source_is_related_to_the_deposit(zenodo, manifest):
    derived = {
        r["identifier"]
        for r in zenodo["related_identifiers"]
        if r["relation"] == "isDerivedFrom"
    }
    hosts = set()
    for row in manifest:
        url = row.get("source_url", "")
        if url.startswith(("http://", "https://")):
            hosts.add("/".join(url.split("/", 3)[:3]))
    assert derived == hosts, (
        "every harvested catalogue must be a related identifier"
    )


def test_the_missing_paper_relation_is_visible_in_the_record(zenodo):
    """An omission a reader cannot see is indistinguishable from an oversight."""
    assert "paper has no DOI yet" in zenodo["notes"]


def test_crate_start_times_match_the_provenance_records(crate):
    """A `startTime` the records do not have means a mid-flight read.

    The crate copies `generated_at` into each `CreateAction`. While
    `check_regeneration` is running, a provenance record on disk is
    briefly the one its re-run just wrote, and the check restores the
    original afterwards. A crate generated in that window carries a
    timestamp that then exists nowhere. It happened once during
    development; this is the gate that names the cause instead of
    leaving a bare "does not match the provenance records".
    """
    actions = {
        node["@id"]: node["startTime"]
        for node in crate["@graph"]
        if node.get("@type") == "CreateAction"
    }
    assert actions, "the crate records no runs"
    for record in sorted(
        (REPO_ROOT / "eval" / "results" / "provenance").glob("*.prov.json")
    ):
        data = json.loads(record.read_text(encoding="utf-8"))
        key = f"#run-{data['runner']}"
        assert key in actions, f"{data['runner']} has no action in the crate"
        assert actions[key] == data["generated_at"], (
            f"{data['runner']}: the crate says {actions[key]} but the "
            f"record says {data['generated_at']}. If these differ only in "
            "the timestamp, the crate was generated while a regeneration "
            "was in flight; regenerate with nothing else running."
        )
