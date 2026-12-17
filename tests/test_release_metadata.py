"""The release metadata must agree with itself and with the repository.

`CITATION.cff`, `pyproject.toml`, `CHANGELOG.md`, the lock file and the
prose files all state facts about this release (the version, the record
count, the licences). Nothing but people reads those files, so these
tests do.

Deliberately dependency-free: `tomllib` ships with Python 3.11, and
`CITATION.cff` is read with regular expressions rather than a YAML
parser.
"""

from __future__ import annotations

import csv
import re
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

PYPROJECT = REPO_ROOT / "pyproject.toml"
CITATION = REPO_ROOT / "CITATION.cff"
CHANGELOG = REPO_ROOT / "CHANGELOG.md"
PYTHON_VERSION = REPO_ROOT / ".python-version"
LOCK = REPO_ROOT / "requirements.lock"
MANIFEST = REPO_ROOT / "eval" / "corpus" / "manifest.csv"


# --- helpers -------------------------------------------------------------


def _pyproject() -> dict:
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))


def _cff_scalar(key: str) -> str:
    """A top-level scalar from CITATION.cff.

    Matches at column zero only, so `version:` inside the nested
    `preferred-citation:` block cannot be picked up by accident.
    """
    pattern = re.compile(rf"^{re.escape(key)}:[ \t]*(.+?)[ \t]*$", re.MULTILINE)
    matches = pattern.findall(CITATION.read_text(encoding="utf-8"))
    assert matches, f"CITATION.cff has no top-level `{key}:`"
    assert len(matches) == 1, f"CITATION.cff has {len(matches)} `{key}:` keys"
    return matches[0].strip().strip('"').strip("'")


def _changelog_versions() -> list[str]:
    """Released versions, newest first, from `## [x.y.z] - date` headings."""
    text = CHANGELOG.read_text(encoding="utf-8")
    return re.findall(r"^##\s*\[(\d+\.\d+\.\d+)\]", text, re.MULTILINE)


def _text_files() -> list[Path]:
    """The prose and metadata files a reader is handed."""
    roots = [
        REPO_ROOT / "README.md",
        REPO_ROOT / "CITATION.cff",
        REPO_ROOT / "LICENSE-DATA",
        REPO_ROOT / "NOTICE",
        REPO_ROOT / "DECISIONS.md",
        REPO_ROOT / "DEPOSIT.md",
        REPO_ROOT / "FAIR-ASSESSMENT.md",
        REPO_ROOT / "REPRODUCIBILITY.md",
        REPO_ROOT / "eval" / "README.md",
    ]
    return [p for p in roots if p.is_file()]


# --- the version is one number, written in three places ------------------


def test_version_agrees_across_pyproject_citation_and_changelog():
    pyproject_version = _pyproject()["project"]["version"]
    cff_version = _cff_scalar("version")
    changelog_versions = _changelog_versions()

    assert changelog_versions, "CHANGELOG.md has no `## [x.y.z]` heading"
    assert pyproject_version == cff_version, (
        f"pyproject.toml says {pyproject_version}, "
        f"CITATION.cff says {cff_version}"
    )
    assert changelog_versions[0] == cff_version, (
        f"CITATION.cff says {cff_version} but the newest CHANGELOG entry "
        f"is {changelog_versions[0]}. Either the release was not written up "
        "or the version was not bumped."
    )


def test_changelog_versions_are_ordered_newest_first():
    versions = [tuple(map(int, v.split("."))) for v in _changelog_versions()]
    assert versions == sorted(versions, reverse=True), (
        "CHANGELOG.md entries are not in descending version order: "
        f"{_changelog_versions()}"
    )


def test_citation_release_date_is_iso():
    date = _cff_scalar("date-released")
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", date), (
        f"date-released is {date!r}; it must be an ISO date"
    )


# --- the declared interpreter is one version, written in two places ------


def test_python_version_file_satisfies_requires_python():
    exact = PYTHON_VERSION.read_text(encoding="utf-8").strip()
    assert re.fullmatch(r"\d+\.\d+\.\d+", exact), (
        f".python-version is {exact!r}; it should be an exact interpreter "
        "version, which is what makes it the environment declaration"
    )
    requires = _pyproject()["project"]["requires-python"]
    major_minor = ".".join(exact.split(".")[:2])
    assert requires == f"=={major_minor}.*", (
        f".python-version pins {exact} but pyproject.toml requires "
        f"{requires}; they disagree about which Python this runs on"
    )


# --- the lock covers everything the requirements files name --------------


def test_lock_pins_every_declared_requirement():
    from eval.lock_requirements import parse_lock, read_roots
    from packaging.utils import canonicalize_name

    locked = parse_lock(LOCK.read_text(encoding="utf-8"))
    for req in read_roots():
        key = canonicalize_name(req.name)
        assert key in locked, (
            f"{req.name} is declared in a requirements file but is not in "
            "requirements.lock; regenerate it with "
            "`python -m eval.lock_requirements`"
        )
        if req.specifier:
            assert req.specifier.contains(locked[key], prereleases=True), (
                f"{req.name}: requirements pin {req.specifier}, "
                f"requirements.lock pins {locked[key]}"
            )


def test_lock_is_bigger_than_the_requirements_files():
    """A lock the same size as the declared list is not a lock.

    The point of the file is the transitive closure. If it ever comes
    out with only the ten declared packages, the resolver walked
    nothing and the file is telling a reader the environment is far
    smaller than it is.
    """
    from eval.lock_requirements import parse_lock, read_roots

    locked = parse_lock(LOCK.read_text(encoding="utf-8"))
    declared = read_roots()
    assert len(locked) > len(declared) + 10, (
        f"requirements.lock pins {len(locked)} packages for "
        f"{len(declared)} declared requirements, which is too few to be "
        "the transitive closure"
    )


# --- statements the v1.x metadata made that are no longer true -----------

RETIRED_CLAIMS = (
    ("four CI gates", "count the gates in the Makefile instead"),
    ("60 records", "the corpus holds 171 records across six sources"),
    ("Timeworx/geodcat", "the repository is radum-tix/geodcat-augmentation-eval"),
)

#: The changelog describes past releases, so it may say what they said.
CLAIM_EXEMPT = {"CHANGELOG.md"}


@pytest.mark.parametrize("claim,why", RETIRED_CLAIMS)
def test_retired_claims_are_gone(claim: str, why: str):
    offenders = []
    for path in _text_files():
        if path.name in CLAIM_EXEMPT:
            continue
        text = path.read_text(encoding="utf-8")
        for n, line in enumerate(text.splitlines(), 1):
            if claim in line:
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{n}: {line.strip()}")
    assert not offenders, (
        f"{claim!r} is no longer true ({why}):\n  " + "\n  ".join(offenders)
    )


#: Narrow on purpose; see the meta-test below.
_CORPUS_CC_BY = re.compile(
    r"eval/corpus/?(?!\w)[^\w\n]{0,3}\s*"
    r"(?:is|are|released under|licen[cs]ed under)\b[^\n]{0,24}CC[- ]BY",
    re.IGNORECASE,
)


def test_no_file_claims_the_harvested_corpus_is_cc_by():
    """CC-BY-4.0 covers our own contributions; no licence is asserted
    over the harvested records. No file may say otherwise."""
    offenders = []
    for path in _text_files():
        for n, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), 1
        ):
            if _CORPUS_CC_BY.search(line):
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{n}: {line.strip()}")
    assert not offenders, (
        "a file claims the harvested corpus is CC-BY. Our selection, "
        "conversions and manifests are; the third-party record content is "
        "not ours to licence. See LICENSE-DATA and NOTICE:\n  "
        + "\n  ".join(offenders)
    )


# --- the abstract's record count is the manifest's record count ----------


def test_citation_abstract_record_count_matches_the_manifest():
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        n_records = sum(1 for _ in csv.DictReader(fh))
    abstract = CITATION.read_text(encoding="utf-8")
    assert f"{n_records} records" in abstract, (
        f"the manifest holds {n_records} records, and CITATION.cff's "
        "abstract does not say so"
    )


# The gate must fire on the wrong wording and stay quiet on the right one.
_CC_BY_GATE_CASES = (
    (True, "The evaluation corpus under `eval/corpus/` is licensed under CC-BY-4.0."),
    (True, "Records in eval/corpus/ are released under CC-BY 4.0."),
    (True, "Everything in `eval/corpus/` is CC-BY-4.0."),
    (True, "The corpus (eval/corpus) is licensed CC-BY-4.0."),
    (False, "| `eval/corpus/synthetic/` | CC-BY-4.0 | our stress-test variants |"),
    (False, "| `eval/corpus/manifest.csv` | CC0-1.0 | metadata we authored |"),
    (False, "No licence is asserted over the records under `eval/corpus/real*/`."),
    (False, "Our own files in eval/corpus/synthetic/ are CC-BY-4.0."),
)


@pytest.mark.parametrize("should_fire,line", _CC_BY_GATE_CASES)
def test_cc_by_gate_catches_the_wording_it_was_written_for(
    should_fire: bool, line: str
):
    fired = bool(_CORPUS_CC_BY.search(line))
    assert fired is should_fire, (
        f"the corpus-licence gate {'missed' if should_fire else 'wrongly flagged'}: "
        f"{line!r}"
    )


# --- cross-references into the decision log ------------------------------
# References quote the heading rather than the number, so they can be
# checked.

DECISIONS = REPO_ROOT / "DECISIONS.md"

_NUMERIC_REF = re.compile(r"DECISIONS\.md[^\n]{0,30}?\bentr(?:y|ies)\s+\d", re.I)
# Curly or straight quotes.
_TITLED_REF = re.compile(
    r"DECISIONS\.md`?\)?[,:]?\s*"
    # Curly first, then straight. Single-quoted so the double quotes in
    # the second alternative need no escaping.
    '(?:\u201c([^\u201d]+)\u201d|"([^"]+)")',
    re.S,
)


def _decision_headings() -> set[str]:
    text = DECISIONS.read_text(encoding="utf-8")
    return {
        re.sub(r"\s+", " ", title).strip()
        for title in re.findall(r"^#{2,3}\s*\d+\.\s*(.+?)\s*$", text, re.MULTILINE)
    }


def _referring_files() -> list[Path]:
    return [p for p in _text_files() + [
        REPO_ROOT / "REPRODUCIBILITY.md",
        REPO_ROOT / "CHANGELOG.md",
        REPO_ROOT / "eval" / "corpus" / "manifest.dictionary.md",
        REPO_ROOT / "eval" / "results" / "DICTIONARY.md",
    ] if p.is_file()]


def test_no_decision_is_referenced_by_number():
    offenders = []
    for path in _referring_files():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if _NUMERIC_REF.search(line):
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{n}: {line.strip()}")
    assert not offenders, (
        "quote the decision's heading instead of its number:\n  "
        + "\n  ".join(offenders)
    )


def test_every_referenced_decision_heading_exists():
    headings = _decision_headings()
    assert headings, "DECISIONS.md has no numbered headings"
    missing = []
    for path in _referring_files():
        if path == DECISIONS:
            continue
        for groups in _TITLED_REF.findall(path.read_text(encoding="utf-8")):
            # One group per quote style; take whichever matched.
            raw = next((g for g in groups if g), "")
            if not raw:
                continue
            title = re.sub(r"\s+", " ", raw).strip()
            if title not in headings:
                missing.append(f"{path.relative_to(REPO_ROOT)}: {title!r}")
    assert not missing, (
        "these files quote a DECISIONS.md heading that does not exist:\n  "
        + "\n  ".join(missing)
        + "\n  headings are:\n    " + "\n    ".join(sorted(headings))
    )


# --- the assessment files may not carry a score --------------------------
# Verdicts are reported per sub-principle. A summary number would hide
# the weakest one inside an average.

_SCORED = (
    re.compile(r"FAIR\s+(score|percentage|rating)", re.I),
    re.compile(r"(score|rating)\s*[:=]\s*\d", re.I),
    re.compile(r"\b\d{1,2}\s*/\s*15\b"),
    re.compile(r"\b\d{1,3}\s?%\s*FAIR", re.I),
    re.compile(r"maturity\s+score", re.I),
    re.compile(r"\b(overall|aggregate|total)\s+(score|rating)\b", re.I),
)

_ASSESSMENTS = ("FAIR-ASSESSMENT.md", "REPRODUCIBILITY.md")


@pytest.mark.parametrize("name", _ASSESSMENTS)
def test_assessment_files_report_no_score(name: str):
    path = REPO_ROOT / name
    if not path.is_file():
        pytest.skip(f"{name} not present")
    offenders = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        # A line that forbids a score is not a score.
        if re.search(r"\bno\b[^.]{0,40}\b(score|percentage|tally)\b", line, re.I):
            continue
        for pattern in _SCORED:
            if pattern.search(line):
                offenders.append(f"{name}:{n}: {line.strip()[:110]}")
                break
    assert not offenders, (
        "an assessment file reports a score:\n  " + "\n  ".join(offenders)
    )


@pytest.mark.parametrize("name", _ASSESSMENTS)
def test_assessment_files_exist_and_are_substantive(name: str):
    """Guard the guard: an empty file would pass every check above."""
    path = REPO_ROOT / name
    assert path.is_file(), f"{name} is referenced by README.md but missing"
    assert len(path.read_text(encoding="utf-8")) > 4000, (
        f"{name} is too short to be the assessment it claims to be"
    )


def test_all_fifteen_fair_sub_principles_are_assessed():
    """All fifteen, not the twelve that were easy."""
    text = (REPO_ROOT / "FAIR-ASSESSMENT.md").read_text(encoding="utf-8")
    codes = ["F1", "F2", "F3", "F4", "A1", "A1.1", "A1.2", "A2",
             "I1", "I2", "I3", "R1", "R1.1", "R1.2", "R1.3"]
    missing = [c for c in codes if f"| **{c}** |" not in text]
    assert not missing, (
        "FAIR-ASSESSMENT.md has no verdict row for: " + ", ".join(missing)
    )


# The gate must fire on a score and stay quiet on ordinary sentences.
_SCORE_GATE_CASES = (
    (True, "Overall FAIR score: 11 of 15 sub-principles pass."),
    (True, "FAIR percentage: 73%"),
    (True, "Verdicts: 10/15 pass."),
    (True, "Maturity score: 4 of 5."),
    (True, "rating = 3 out of 5 for this artifact"),
    (True, "aggregate score across the fifteen"),
    (False, "There is no score in this file, and no percentage."),
    (False, "For the same reason there is no tally of how many verdicts are passes."),
    (False, "mean preservation 97.6% (AgrospAI) against 0.0% for the baseline"),
    (False, "A single number hides the weakest part inside an average."),
    (False, "**There is no overall maturity score here**, for the same reason."),
)


@pytest.mark.parametrize("should_fire,line", _SCORE_GATE_CASES)
def test_score_gate_catches_the_shapes_a_score_takes(should_fire: bool, line: str):
    exempt = bool(re.search(r"\bno\b[^.]{0,40}\b(score|percentage|tally)\b", line, re.I))
    fired = (not exempt) and any(pat.search(line) for pat in _SCORED)
    assert fired is should_fire, (
        f"the no-score gate {'missed' if should_fire else 'wrongly flagged'}: {line!r}"
    )


# --- the paper's numbering is cited in one place -------------------------
# A table number belongs to the manuscript's layout and moves when the
# paper is revised. Files here name experiments (E1 to E4), and
# REPRODUCIBILITY.md alone maps them to the paper's tables.

_PAPER_POINTER = (
    re.compile(r"→\s*(?:Table|Figure)s?\s*\d"),
    re.compile(r"(?:the paper's|reported|backing|combined)\s+(?:Table|Figure)s?\s*\d", re.I),
    re.compile(r"\bTables\s*\d\s*[-–]\s*\d"),
    re.compile(r"\bFigure\s*\d\s*panel\b", re.I),
    re.compile(r"(?:Table|Figure)s?\s*\d[^\n]{0,10}[&+]\s*(?:Table|Figure)s?\s*\d"),
    re.compile(r"(?:\|\s*\*\*|—\s+|\s{4,})(?:Table|Figure)s?\s*\d\b"),
)

#: REPRODUCIBILITY.md states the mapping, and the changelog describes
#: past releases. This file is exempt because its own cases below are
#: written in the shapes it forbids.
_POINTER_EXEMPT = {"REPRODUCIBILITY.md", "CHANGELOG.md", "test_release_metadata.py"}


def _pointer_scope() -> list[Path]:
    """Everything a reader or a maintainer follows a pointer out of."""
    extra = [
        REPO_ROOT / "DEPOSIT.md",
        REPO_ROOT / "Makefile",
        REPO_ROOT / ".zenodo.json",
        REPO_ROOT / "codemeta.json",
        REPO_ROOT / "ro-crate-metadata.json",
        REPO_ROOT / "eval" / "results" / "DICTIONARY.md",
        REPO_ROOT / "eval" / "corpus" / "manifest.dictionary.md",
    ]
    extra += sorted((REPO_ROOT / "eval").glob("*.py"))
    extra += sorted((REPO_ROOT / "tests").glob("*.py"))
    paths = _text_files() + [p for p in extra if p.is_file()]
    return [p for p in paths if p.name not in _POINTER_EXEMPT]


def test_nothing_points_at_the_papers_table_numbers():
    offenders = []
    for path in _pointer_scope():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if any(p.search(line) for p in _PAPER_POINTER):
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{n}: {line.strip()[:100]}")
    assert not offenders, (
        "these point at the paper's own numbering, which moves when the "
        "paper is revised. Name the experiment (E1-E4) and let "
        "REPRODUCIBILITY.md carry the mapping:\n  " + "\n  ".join(offenders)
    )


def test_the_paper_numbering_is_actually_mapped():
    """A reader holding the paper must be able to get from a table
    number to a file."""
    text = (REPO_ROOT / "REPRODUCIBILITY.md").read_text(encoding="utf-8")
    for experiment in ("E1", "E2", "E3", "E4"):
        assert experiment in text, f"{experiment} is not mapped"
    assert re.search(r"\bTable\s*\d", text), "no table number is given anywhere"
    assert "Section 7" in text, "the section the paper reports it in is not named"


#: (fires?, line)
_POINTER_CASES = (
    (True, "## Task 3 — E1 SHACL conformance (→ Table 1)"),
    (True, "- `eval/results/e1_conformance.csv` — Table 1: aggregated by"),
    (True, "matching the paper's Table 1; two further records are written as"),
    (True, "pre-computed tables backing Tables 1&ndash;3 and Figure 1 of the paper."),
    (True, "### `e4_augment_cost.csv` — Figure 1 panel (b) (8 rows)"),
    (True, "├── run_e1_conformance.py        Table 1"),
    (True, "| **Table 1** — SHACL conformance per source | `e1_conformance.csv` |"),
    (True, "augmentation pipeline. Backs Section 7 (Tables 1 & 2 + Figure 1) of the"),
    (True, '"title": "E1 conformance aggregate row (reported Table 1)",'),
    (False, "E1 is Table 2, E2 is Table 3, and E3 and E4 are reported in prose."),
    (False, "| `fig1a_latency.pdf` | `e4_latency.csv` | Panel (a). Not regenerable here. |"),
    (False, "Use a **stub segmentation backend** for panel (a) — leave"),
    (False, "- `eval/results/e1_conformance.csv` — the reported aggregate: by"),
)


@pytest.mark.parametrize("should_fire,line", _POINTER_CASES)
def test_pointer_gate_separates_pointing_from_explaining(should_fire: bool, line: str):
    fired = any(p.search(line) for p in _PAPER_POINTER)
    assert fired is should_fire, (
        f"the pointer gate {'missed' if should_fire else 'wrongly flagged'}: {line!r}"
    )
