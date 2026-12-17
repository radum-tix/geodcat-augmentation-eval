"""Resolve `requirements*.txt` to a fully pinned `requirements.lock`.

`requirements-dev.txt` pins ten packages. Installing it pulls in 55 more
that it never names, and those 55 decide the output just as much: a
different `rdflib` changes how JSON-LD expands, a different `numpy`
changes what `pycocotools` returns. A reader handed only the ten cannot
rebuild the environment the results were produced in.

This module walks the installed distributions from the declared roots
and writes every package in the transitive closure with its exact
version, so `pip install -r requirements.lock` reproduces the whole set
and not just the named part of it.

    python -m eval.lock_requirements            # write requirements.lock
    python -m eval.lock_requirements --check    # does it still match?

## Why the closure, and not `pip freeze`

`pip freeze` reports whatever is installed, which is not the same thing.
This project's development virtualenv is shared and carries 27
distributions — `fastapi`, `google-cloud-storage`, `uvicorn`,
`cryptography` among them — that nothing in `requirements-dev.txt`
depends on, left over from other work on the same machine. Freezing it
would pin those into the lock and tell a reader that this experiment
needs Google Cloud credentials to run. Walking the dependency graph from
the declared roots reports what the experiment actually needs.

One consequence worth stating: a root may request another package's
*extras*, and those count. `pyshacl` asks for `rdflib[html]`, so
`html5rdf` is in the closure even though no requirements file mentions
either. A hand-written closure that ignores extras comes out one package
short; this one evaluates markers under every extra actually requested.

The cost of this choice is that the lock describes the closure *as
resolved on the machine that wrote it*. It is not a solver: it reads the
versions already installed rather than computing what a fresh resolve
would pick.

## What this lock does not do

It carries versions, not hashes. `--require-hashes` would additionally
pin the exact artefact bytes per package and per platform, which defends
against a release being replaced upstream. Producing that needs every
candidate wheel and sdist hash for every pinned version, which is a
`pip-compile --generate-hashes` job and a dependency this repository
does not have. The gap is recorded in `FAIR-ASSESSMENT.md` rather than
left implied.

## The lock is platform-specific, and `--check` says so out loud

A version lock cannot be platform-universal. `torch==2.5.1` on macOS
arm64 needs nothing further; the same version on Linux x86-64 pulls a
dozen `nvidia-*` CUDA runtime packages that do not exist on macOS at
all. A lock written on one platform is therefore necessarily short on
the other, and a gate that demanded an exact set would fail on CI for a
reason that is not a defect.

So `--check` asks the two questions that are platform-independent:

* every package the lock pins is installed, at exactly that version —
  a mismatch or an absence is a failure;
* anything the closure needs that the lock does not pin is reported as
  a **platform addition**, named, and is a failure only under
  `--strict`.

This lock was written on the machine that produced the committed
results: macOS arm64, Python 3.11.7. That is the environment the
numbers in `eval/results/` came out of, and it is recorded per run in
`eval/results/provenance/`. The additions CI reports are the difference
between that machine and the runner, which is worth seeing rather than
hiding.
"""

from __future__ import annotations

import argparse
import re
import sys
from importlib import metadata
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

REPO_ROOT = Path(__file__).resolve().parents[1]
ROOT_FILES = (REPO_ROOT / "requirements.txt", REPO_ROOT / "requirements-dev.txt")
LOCK_PATH = REPO_ROOT / "requirements.lock"

_INCLUDE_RE = re.compile(r"^-r\s+(\S+)")


def read_roots(paths: tuple[Path, ...] = ROOT_FILES) -> list[Requirement]:
    """Every requirement named directly, following `-r` includes once."""
    seen_files: set[Path] = set()
    reqs: dict[str, Requirement] = {}

    def walk(path: Path) -> None:
        path = path.resolve()
        if path in seen_files:
            return
        seen_files.add(path)
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            include = _INCLUDE_RE.match(line)
            if include:
                walk(path.parent / include.group(1))
                continue
            req = Requirement(line)
            reqs[canonicalize_name(req.name)] = req

    for p in paths:
        walk(p)
    return [reqs[k] for k in sorted(reqs)]


def closure(roots: list[Requirement]) -> tuple[dict[str, str], list[str]]:
    """Pinned versions for the roots and everything they need.

    Returns `(pins, missing)`. `missing` names anything a requirement
    asked for that is not installed, so an incomplete environment is
    reported rather than silently producing a short lock.
    """
    env = default_environment()
    pins: dict[str, str] = {}
    missing: list[str] = []
    # (distribution name, extras requested of it)
    stack: list[tuple[str, frozenset[str]]] = [
        (r.name, frozenset(r.extras)) for r in roots
    ]
    done: set[tuple[str, frozenset[str]]] = set()

    while stack:
        name, extras = stack.pop()
        key = (canonicalize_name(name), extras)
        if key in done:
            continue
        done.add(key)
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            missing.append(name)
            continue
        pins[canonicalize_name(name)] = dist.version
        for raw in dist.requires or []:
            req = Requirement(raw)
            if req.marker is not None:
                # A dependency is in the closure if it applies with no
                # extra requested, or under any extra we asked for.
                contexts = [{**env, "extra": ""}]
                contexts += [{**env, "extra": e} for e in sorted(extras)]
                if not any(req.marker.evaluate(c) for c in contexts):
                    continue
            stack.append((req.name, frozenset(req.extras)))

    return pins, missing


def check_roots(roots: list[Requirement], pins: dict[str, str]) -> list[str]:
    """Report any root whose declared pin is not what is installed."""
    problems = []
    for req in roots:
        key = canonicalize_name(req.name)
        installed = pins.get(key)
        if installed is None:
            continue
        if req.specifier and not req.specifier.contains(installed, prereleases=True):
            problems.append(
                f"{req.name}: requirements pin {req.specifier}, "
                f"installed {installed}"
            )
    return problems


def render(pins: dict[str, str], roots: list[Requirement]) -> str:
    root_keys = {canonicalize_name(r.name) for r in roots}
    direct = sorted(k for k in pins if k in root_keys)
    indirect = sorted(k for k in pins if k not in root_keys)

    lines = [
        "# Fully resolved environment for geodcat-augmentation-eval.",
        "#",
        "# Generated — do not edit by hand:",
        "#     python -m eval.lock_requirements",
        "#     python -m eval.lock_requirements --check   # CI gate",
        "#",
        "# Install the whole closure, which is what the results were",
        "# produced in:",
        "#     python -m pip install -r requirements.lock",
        "#",
        f"# Written under Python {'.'.join(map(str, sys.version_info[:3]))}. "
        "Supported range: pyproject.toml.",
        "# Exact interpreter version: .python-version.",
        f"# {len(direct)} declared in requirements*.txt, "
        f"{len(indirect)} pulled in transitively, {len(pins)} in total.",
        "#",
        "# Versions only, no artefact hashes. See the module docstring of",
        "# eval/lock_requirements.py for what that does and does not buy.",
        "",
        "# --- declared in requirements.txt / requirements-dev.txt ---",
    ]
    lines += [f"{k}=={pins[k]}" for k in direct]
    lines += [
        "",
        "# --- pulled in transitively (not named by any requirements file) ---",
    ]
    lines += [f"{k}=={pins[k]}" for k in indirect]
    lines.append("")
    return "\n".join(lines)


def parse_lock(text: str) -> dict[str, str]:
    """The pins a lock file declares, keyed by canonical name."""
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if "==" not in line:
            continue
        name, _, version = line.partition("==")
        out[canonicalize_name(name)] = version.strip()
    return out


def check(pins: dict[str, str], rendered: str, *, strict: bool = False) -> int:
    """Compare the lock against the installed closure. See the docstring."""
    if not LOCK_PATH.exists():
        print(
            f"{LOCK_PATH.name} does not exist; run "
            "`python -m eval.lock_requirements`",
            file=sys.stderr,
        )
        return 1

    current = LOCK_PATH.read_text(encoding="utf-8")
    locked = parse_lock(current)

    mismatched = [
        (name, locked[name], pins[name])
        for name in sorted(locked)
        if name in pins and locked[name] != pins[name]
    ]
    absent = sorted(name for name in locked if name not in pins)
    additions = sorted(name for name in pins if name not in locked)

    for name, want, got in mismatched:
        print(f"  version  {name}: lock pins {want}, installed {got}",
              file=sys.stderr)
    for name in absent:
        print(f"  missing  {name}=={locked[name]}: pinned but not installed",
              file=sys.stderr)
    for name in additions:
        stream = sys.stderr if strict else sys.stdout
        print(f"  platform {name}=={pins[name]}: needed here, not in the lock",
              file=stream)

    failed = bool(mismatched or absent) or (strict and bool(additions))
    if failed:
        print(
            f"\n{LOCK_PATH.name} does not describe this environment.\n"
            "  If the environment is the one you want, regenerate:\n"
            "    python -m eval.lock_requirements\n"
            "  If the lock is the one you want, install it:\n"
            "    python -m pip install -r requirements.lock",
            file=sys.stderr,
        )
        return 1

    print(
        f"{LOCK_PATH.name}: all {len(locked)} pinned packages installed at "
        f"the locked version"
    )
    if additions:
        print(
            f"  plus {len(additions)} package(s) this platform needs that the "
            "lock does not pin, listed above.\n"
            "  The lock was written on macOS arm64, the machine that produced "
            "the committed results;\n"
            "  a version lock cannot be platform-universal. Pass --strict to "
            "treat this as a failure."
        )
    elif current != rendered:
        print(
            "  note: the pins agree but the file's text differs from what "
            "would be generated now.\n"
            "  Regenerate to normalise it: python -m eval.lock_requirements"
        )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--check", action="store_true",
        help="exit non-zero if any package the lock pins is missing or "
             "installed at a different version",
    )
    ap.add_argument(
        "--strict", action="store_true",
        help="with --check, also fail when this platform needs a package "
             "the lock does not pin (CUDA runtime wheels on Linux, for "
             "instance)",
    )
    args = ap.parse_args()

    roots = read_roots()
    pins, missing = closure(roots)

    if missing:
        print(
            "cannot resolve the closure: "
            f"{len(missing)} requirement(s) not installed",
            file=sys.stderr,
        )
        for name in sorted(set(missing)):
            print(f"  {name}", file=sys.stderr)
        print(
            "  install the dev requirements first:\n"
            "    python -m pip install -r requirements-dev.txt",
            file=sys.stderr,
        )
        return 1

    drift = check_roots(roots, pins)
    if drift:
        print("declared pins do not match the installed versions:", file=sys.stderr)
        for line in drift:
            print(f"  {line}", file=sys.stderr)
        return 1

    rendered = render(pins, roots)

    if args.check:
        return check(pins, rendered, strict=args.strict)

    LOCK_PATH.write_text(rendered, encoding="utf-8")
    print(
        f"wrote {LOCK_PATH.relative_to(REPO_ROOT)}: {len(pins)} packages "
        f"({len(roots)} declared, {len(pins) - len(roots)} transitive)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
