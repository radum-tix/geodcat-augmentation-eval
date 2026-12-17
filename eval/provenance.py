"""Per-run provenance records: what produced each file in `eval/results/`.

A reported number is only a result if you can say what produced it. The
chain is `A = T(I)` in environment `E`: the artefact `A`, the transform
`T` that made it, the inputs `I` it consumed, and the environment `E` it
ran in. Miss any of the three and `A` is an assertion.

This module records all four for every run:

    eval/results/provenance/<runner>.prov.json

Call `record_run()` at the end of a runner, after its outputs are on
disk, so their hashes are the hashes of what was actually written.

    python -m eval.provenance --verify   # do committed results still
                                         # match their recorded hashes?

## Why one record per runner, not per output file

A run is the unit that actually happened: one invocation consumed one
set of inputs in one environment and wrote several files. A record per
output file would repeat the same commit, environment and input hashes
once per file and invite them to drift apart. Each record therefore
lists every output it wrote **with that file's own SHA-256**, so any
single file remains traceable, and `--verify` checks each one
individually.

## What counts as an input

`input_set` is a digest over the corpus *data*: the records, the
manifest and the raw catalogue envelopes. Files under `eval/corpus/`
that describe the data rather than being it — the data dictionary, the
generated JSON Schema — are excluded, because editing a sentence of
documentation is not a change to the input of an experiment. See
`is_corpus_input`.

## Why `generated_at` does not break the regeneration check

These records change on every run, because the timestamp changes and
sometimes the commit does. A byte-comparison of provenance files across
runs is therefore meaningless and must not be used as a gate. What is
stable, and what a gate should compare, is the `outputs` hash list:
re-run a deterministic runner on unchanged inputs and every output hash
must be identical. `verify()` checks exactly that, and
`reproducibility` below says which runners the check applies to.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = REPO_ROOT / "eval" / "results"
PROV_DIR = RESULTS_DIR / "provenance"

# Distributions whose versions decide what the runners produce. Recorded
# per run so a later mismatch is visible rather than guessed at.
_TRACKED_PACKAGES = (
    "pyshacl", "rdflib", "PyLD", "httpx", "pytest",
    "pycocotools", "torchvision", "locust", "matplotlib",
)

#: What re-running a runner can be expected to reproduce.
DETERMINISTIC = "deterministic"
"""Byte-identical outputs from unchanged inputs. Gate on the hashes."""

STOCHASTIC_TIMING = "stochastic-timing"
"""Outputs are wall-clock measurements. Values move between runs by
design, so hashes will differ and must not be gated on."""

NOT_REPRODUCIBLE_HERE = "not-reproducible-here"
"""Needs something this repository does not contain, such as a running
service. Reported as measured; a verifier cannot regenerate it."""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_digest(paths: list[Path]) -> dict:
    """One hash over a set of input files, path and content together.

    Hashing `manifest.csv` alone is not enough. The manifest lists record
    paths, so editing a record's *content* leaves the manifest hash
    untouched while changing every result derived from it. This folds each
    file's relative path and its bytes into a single digest, in sorted
    path order, so the whole input set gets one comparable value.
    """
    h = hashlib.sha256()
    rels = sorted(p.relative_to(REPO_ROOT).as_posix() for p in paths if p.is_file())
    for rel in rels:
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        h.update((REPO_ROOT / rel).read_bytes())
        h.update(b"\0")
    return {"n_files": len(rels), "sha256": h.hexdigest()}


def is_corpus_input(path: Path) -> bool:
    """Is this file something a runner reads, or something about it?

    `eval/corpus/` holds two kinds of file. The records, the manifest
    and the raw catalogue envelopes are inputs: change one and every
    result derived from it should change. `manifest.dictionary.md` and
    `manifest.schema.json` describe those inputs; no runner opens
    either.

    The distinction is not cosmetic. Folding the documentation into the
    digest means correcting a sentence in a data dictionary makes all
    four experiments' recorded input sets disagree with the corpus, and
    the regeneration gate reports a change in the data when the data
    did not change.

    `.md` is excluded, and so is any `*.schema.json`, which is
    generated by `eval.make_dictionaries` from a declaration in that
    module rather than being data in its own right.
    """
    if path.suffix == ".md":
        return False
    if path.name.endswith(".schema.json"):
        return False
    return path.is_file()


def corpus_digest() -> dict:
    """`tree_digest` over every corpus record and the manifest.

    Documentation under `eval/corpus/` is left out; see
    `is_corpus_input`.
    """
    corpus = REPO_ROOT / "eval" / "corpus"
    files = [p for p in sorted(corpus.rglob("*")) if is_corpus_input(p)]
    return tree_digest(files)


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(
            ("git", *args), cwd=REPO_ROOT, capture_output=True, text=True, timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    # rstrip only. `strip()` would eat the leading space of the first
    # line, and `git status --porcelain` encodes status in the first two
    # columns, so " M path" became "M path" and the path lost a
    # character. Callers that expect a single value strip it themselves.
    return out.stdout.rstrip("\n")


#: Provenance records are outputs of a run and never an input to one.
#: Each runner rewrites its own record, so they are left out of the
#: dirty check: otherwise the second runner of one `make results` would
#: report the first runner's record as an uncommitted change.
_RECORDS_PREFIX = PROV_DIR.relative_to(REPO_ROOT).as_posix() + "/"


def code_state() -> dict:
    """The `T` of `A = T(I)`: which code produced this.

    `dirty` is the honest part. A result produced from a working tree
    with uncommitted changes is not reproducible from the named commit,
    and saying so is more useful than recording the commit alone.
    """
    commit = (_git("rev-parse", "HEAD") or "").strip() or None
    status = _git("status", "--porcelain")
    if status is not None:
        status = "\n".join(
            ln for ln in status.splitlines()
            if not ln[3:].startswith(_RECORDS_PREFIX)
        )
    return {
        "commit": commit,
        "commit_short": commit[:12] if commit else None,
        "dirty": bool(status) if status is not None else None,
        "dirty_paths": sorted(
            ln[3:] for ln in (status or "").splitlines() if ln[3:]
        )[:40] or None,
        "branch": (_git("rev-parse", "--abbrev-ref", "HEAD") or "").strip() or None,
        "note": (
            None if not status else
            "Working tree had uncommitted changes when this ran, so these "
            "outputs are not reproducible from `commit` alone."
        ),
    }


def environment() -> dict:
    """The `E` of `A = T(I)` in `E`."""
    packages = {}
    for name in _TRACKED_PACKAGES:
        try:
            packages[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            packages[name] = None  # not installed; absence is recorded
    return {
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "packages": packages,
        "randomness": (
            "No RNG is used in anything that produces a reported number, "
            "so there is no seed to fix: determinism follows from the "
            "absence of randomness rather than from seeding. The one "
            "exception is eval/locustfile.py, which mints a uuid4 per "
            "request so the service under test cannot deduplicate them; "
            "it affects only E4 panel (a), which is already recorded as "
            "not reproducible here. See REPRODUCIBILITY.md."
        ),
    }


def _file_record(path: Path) -> dict:
    rel = path.relative_to(REPO_ROOT).as_posix()
    if not path.exists():
        return {"path": rel, "exists": False, "sha256": None, "bytes": None}
    return {
        "path": rel,
        "exists": True,
        "sha256": sha256(path),
        "bytes": path.stat().st_size,
    }


def record_run(
    runner: str,
    *,
    command: str,
    inputs: list[Path],
    outputs: list[Path],
    reproducibility: str = DETERMINISTIC,
    notes: str | None = None,
    input_set: dict | None = None,
) -> Path:
    """Write the provenance record for one run. Returns its path."""
    PROV_DIR.mkdir(parents=True, exist_ok=True)
    record = {
        "runner": runner,
        "command": command,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "reproducibility": reproducibility,
        "code": code_state(),
        "environment": environment(),
        "inputs": [_file_record(p) for p in inputs],
        "input_set": input_set if input_set is not None else corpus_digest(),
        "outputs": [_file_record(p) for p in outputs],
        "notes": notes,
        "schema": {
            "about": "A = T(I) in E. See eval/provenance.py.",
            "verify": "python -m eval.provenance --verify",
        },
    }
    target = PROV_DIR / f"{runner}.prov.json"
    target.write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return target


def verify(*, strict: bool = False) -> int:
    """Re-hash every recorded output and compare against the record.

    This asks one question: are the committed results still the bytes
    that the recorded run produced? It catches a results file edited by
    hand after the fact, which no amount of re-running would reveal.

    It does **not** re-run anything, so it cannot tell you whether the
    code still produces those bytes. That is the regeneration check, and
    it is a separate thing.
    """
    if not PROV_DIR.exists():
        print("no provenance records found; run the experiment runners first")
        return 1

    records = sorted(PROV_DIR.glob("*.prov.json"))
    if not records:
        print("no provenance records found")
        return 1

    problems: list[str] = []
    checked = skipped = 0
    for rec_path in records:
        rec = json.loads(rec_path.read_text(encoding="utf-8"))
        runner = rec.get("runner", rec_path.stem)
        repro = rec.get("reproducibility", DETERMINISTIC)
        for entry in rec.get("inputs", []) + rec.get("outputs", []):
            path = REPO_ROOT / entry["path"]
            if not entry.get("exists"):
                skipped += 1
                continue
            if not path.exists():
                problems.append(f"{runner}: {entry['path']} recorded but now missing")
                continue
            actual = sha256(path)
            if actual != entry["sha256"]:
                checked += 1
                msg = (
                    f"{runner}: {entry['path']} changed since the run\n"
                    f"      recorded {entry['sha256'][:16]}…  now {actual[:16]}…"
                )
                if repro == DETERMINISTIC or strict:
                    problems.append(msg)
                else:
                    print(f"  note  {msg}\n      ({repro}; not treated as a failure)")
            else:
                checked += 1

    print()
    if problems:
        print(f"{len(problems)} problem(s) across {len(records)} record(s):")
        for p in problems:
            print(f"  {p}")
        return 1
    print(
        f"all {checked} recorded file hashes still match "
        f"({len(records)} run records, {skipped} entries absent at record time)"
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Inspect or verify run provenance.")
    ap.add_argument("--verify", action="store_true",
                    help="re-hash recorded files and compare")
    ap.add_argument("--strict", action="store_true",
                    help="treat a changed hash as a failure even for "
                         "runners whose outputs are timing measurements")
    args = ap.parse_args()
    if args.verify:
        return verify(strict=args.strict)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
