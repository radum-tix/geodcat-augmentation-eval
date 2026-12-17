"""Do the committed result tables still fall out of the committed code?

`python -m eval.provenance --verify` asks a different question: are the
files on disk still the bytes some past run produced? It re-hashes and
compares, so it catches a CSV edited by hand. What it cannot catch is
code that has since changed and no longer produces those bytes at all —
the committed table and the committed code drifting apart silently.

This module closes that gap. It re-runs the deterministic experiment
runners and compares what they write against what is committed:

    python -m eval.check_regeneration

Exit 0 means every gated file came back byte-identical. Exit 1 names
the files that did not, which is a genuine finding: either the code
changed meaning, or an input changed, or the committed table was never
produced by this code.

## What is gated, and what is not

Coverage comes from the provenance records themselves, not from a list
kept here. Every record under `eval/results/provenance/` declaring
`reproducibility: deterministic` is gated on each of its outputs. Those
declaring `stochastic-timing` or `not-reproducible-here` are reported
and skipped, with the reason the record itself gives. A results file no
deterministic record claims is listed as ungated rather than quietly
passing, so the gap is visible.

E4 is the whole of the ungated part. Panel (b) is wall-clock timing and
moves between runs by design; panel (a) is measured against an HTTP
service this repository deliberately does not contain. Neither can be
byte-compared, and pretending otherwise would make this check fail for
a reason that is not a defect.

## Why provenance files are compared field-wise, not byte-wise

A provenance record carries `generated_at`, so re-running changes it in
every case, including the case where nothing is wrong. Byte-comparing
these files would therefore report a failure on every single run. What
*is* stable across runs of a deterministic runner is the part that
describes the data: the output hash list, the input hashes, and the
input-set digest. Those are compared. `generated_at`, `code` and
`environment` are expected to differ and are not.

## The working tree is left as it was

A check that found nothing wrong should change nothing. Two things are
put back on the way out:

* **Provenance records.** Re-running rewrites them with a fresh
  timestamp even when every result is identical, which would dirty the
  tree. The committed ones are restored, modification times included.
  Pass `--keep-provenance` to keep the new ones instead — appropriate
  after a run you intend to commit, not when checking.
* **Modification times of identical outputs.** The runners rewrite each
  CSV whether or not its contents change, so every gated file comes out
  with a new mtime. For files that came back byte-identical the old
  mtime is restored, which is what lets `make verify` run twice and do
  no work the second time.

A file that did **not** come back identical is left as the re-run wrote
it, so `git diff` shows you what changed. That case is a finding, and
the evidence is more useful than a clean tree.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from eval import provenance

REPO_ROOT = provenance.REPO_ROOT
RESULTS_DIR = provenance.RESULTS_DIR
PROV_DIR = provenance.PROV_DIR

#: Which module to invoke to reproduce each provenance record. Keyed by
#: the record's `runner` field so the gate cannot drift from the record.
RUNNER_MODULES = {
    "e1_conformance": "eval.run_e1_conformance",
    "e2_zeroloss": "eval.run_e2_zeroloss",
    "e3_coco": "eval.run_e3_coco",
    "e4_perf": "eval.run_e4_perf",
}

#: Fields of a provenance record that must survive a re-run unchanged.
#: Everything else (`generated_at`, `code`, `environment`) is expected
#: to differ and comparing it would make this check useless.
_STABLE_FIELDS = ("reproducibility", "inputs", "input_set", "outputs")


def _load_records() -> list[dict]:
    if not PROV_DIR.exists():
        return []
    out = []
    for path in sorted(PROV_DIR.glob("*.prov.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        rec["_path"] = path
        out.append(rec)
    return out


def _output_paths(rec: dict) -> list[Path]:
    return [
        REPO_ROOT / entry["path"]
        for entry in rec.get("outputs", [])
        if entry.get("exists")
    ]


def _hashes(paths: list[Path]) -> dict[str, str | None]:
    return {
        p.relative_to(REPO_ROOT).as_posix(): (
            provenance.sha256(p) if p.is_file() else None
        )
        for p in paths
    }


def _stable_part(rec: dict) -> dict:
    return {k: rec.get(k) for k in _STABLE_FIELDS}


def _ungated(records: list[dict]) -> list[str]:
    """Results files that no deterministic record claims as an output."""
    claimed = set()
    for rec in records:
        if rec.get("reproducibility") == provenance.DETERMINISTIC:
            for entry in rec.get("outputs", []):
                claimed.add(entry["path"])
    present = {
        p.relative_to(REPO_ROOT).as_posix()
        for p in sorted(RESULTS_DIR.iterdir())
        if p.is_file() and p.suffix in {".csv", ".png", ".pdf"}
    }
    return sorted(present - claimed)


def run(*, keep_provenance: bool = False, only: str | None = None) -> int:
    records = _load_records()
    if not records:
        print(
            "no provenance records under eval/results/provenance/.\n"
            "Run the experiment runners first; there is nothing to check "
            "the committed results against.",
            file=sys.stderr,
        )
        return 1

    def is_gated(rec: dict) -> bool:
        return rec.get("reproducibility") == provenance.DETERMINISTIC

    gated = [r for r in records if is_gated(r)]
    skipped = [r for r in records if not is_gated(r)]
    if only:
        gated = [r for r in gated if r.get("runner") == only]
        if not gated:
            print(f"no deterministic record named {only!r}", file=sys.stderr)
            return 1

    for rec in skipped:
        print(
            f"skip  {rec.get('runner')}: {rec.get('reproducibility')}\n"
            f"      {(rec.get('notes') or 'no reason recorded').split('. ')[0]}."
        )

    missing_module = [
        r["runner"] for r in gated if r.get("runner") not in RUNNER_MODULES
    ]
    if missing_module:
        print(
            "cannot check: no module registered for "
            f"{', '.join(missing_module)}. Add it to RUNNER_MODULES in "
            "eval/check_regeneration.py.",
            file=sys.stderr,
        )
        return 1

    # --- snapshot ---------------------------------------------------
    snapshot_dir = Path(tempfile.mkdtemp(prefix="regen-prov-"))
    before: dict[str, dict] = {}
    for rec in gated:
        runner = rec["runner"]
        outs = _output_paths(rec)
        before[runner] = {
            "hashes": _hashes(outs),
            "mtimes": {
                p.relative_to(REPO_ROOT).as_posix(): p.stat().st_mtime_ns
                for p in outs if p.is_file()
            },
            "stable": _stable_part(rec),
        }
        shutil.copy2(rec["_path"], snapshot_dir / rec["_path"].name)

    problems: list[str] = []
    try:
        # --- re-run -------------------------------------------------
        for rec in gated:
            runner = rec["runner"]
            module = RUNNER_MODULES[runner]
            # flush: stdout is block-buffered into a pipe, and this
            # gate takes minutes. A CI log that shows nothing until
            # the end looks like a hang.
            print(f"\nrun   python -m {module}", flush=True)
            started = time.monotonic()
            proc = subprocess.run(
                [sys.executable, "-m", module],
                cwd=REPO_ROOT, capture_output=True, text=True,
            )
            took = time.monotonic() - started
            if proc.returncode != 0:
                tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-8:]
                problems.append(
                    f"{runner}: runner exited {proc.returncode}\n      "
                    + "\n      ".join(tail)
                )
                print(f"      FAILED after {took:.1f}s", flush=True)
                continue
            print(f"      finished in {took:.1f}s", flush=True)

            # --- compare outputs ------------------------------------
            after_hashes = _hashes(_output_paths(rec))
            old_hashes = before[runner]["hashes"]
            for rel in sorted(set(old_hashes) | set(after_hashes)):
                was, now = old_hashes.get(rel), after_hashes.get(rel)
                if was is None:
                    problems.append(f"{runner}: {rel} was not committed but was written")
                elif now is None:
                    problems.append(f"{runner}: {rel} was committed but was not written")
                elif was != now:
                    problems.append(
                        f"{runner}: {rel} did not come back identical\n"
                        f"      committed {was[:16]}…  regenerated {now[:16]}…"
                    )
                else:
                    # Byte-identical, so put the modification time back.
                    # A check that found nothing wrong should leave the
                    # tree exactly as it was, mtimes included: that is
                    # what keeps `make verify` idempotent instead of
                    # invalidating every stamp that depends on a
                    # results file.
                    stamp = before[runner]["mtimes"].get(rel)
                    if stamp is not None:
                        os.utime(REPO_ROOT / rel, ns=(stamp, stamp))
                    print(f"      same  {rel}")

            # --- compare the stable part of the record --------------
            fresh = json.loads(rec["_path"].read_text(encoding="utf-8"))
            old_stable = before[runner]["stable"]
            new_stable = _stable_part(fresh)
            for field in _STABLE_FIELDS:
                if old_stable.get(field) != new_stable.get(field):
                    problems.append(
                        f"{runner}: provenance field {field!r} changed across "
                        "the re-run, which it should not for a deterministic "
                        "runner"
                    )
    finally:
        if keep_provenance:
            print(f"\nkept the regenerated provenance records "
                  f"(snapshot of the originals: {snapshot_dir})")
        else:
            for src in snapshot_dir.glob("*.prov.json"):
                shutil.copy2(src, PROV_DIR / src.name)
            shutil.rmtree(snapshot_dir, ignore_errors=True)
            print("\nrestored the provenance records to their committed state "
                  "(their timestamps change on every run)")

    ungated = _ungated(records)
    if ungated:
        print(f"\nnot gated by this check ({len(ungated)} files):")
        for rel in ungated:
            print(f"  {rel}")
        print("  See the module docstring: these are the E4 timing and "
              "service-dependent outputs.")

    print()
    if problems:
        print(f"{len(problems)} problem(s):")
        for p in problems:
            print(f"  {p}")
        print(
            "\nA difference here is a finding, not a build error. Either "
            "the code changed what it means, or an input changed, or the "
            "committed table was produced by code that no longer exists. "
            "Work out which before regenerating over it."
        )
        return 1

    n_files = sum(len(before[r["runner"]]["hashes"]) for r in gated)
    print(
        f"all {n_files} gated files regenerated byte-identical "
        f"from {len(gated)} runner(s)"
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--keep-provenance", action="store_true",
        help="keep the provenance records the re-run wrote instead of "
             "restoring the committed ones",
    )
    ap.add_argument(
        "--only", metavar="RUNNER",
        help="check one runner by its provenance `runner` name, "
             "e.g. e1_conformance",
    )
    args = ap.parse_args()
    return run(keep_provenance=args.keep_provenance, only=args.only)


if __name__ == "__main__":
    sys.exit(main())
