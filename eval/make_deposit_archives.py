"""Build the deposit archives: corpus and results, separately downloadable.

Why separate archives rather than the one source zipball GitHub
produces: so a reader who wants only the corpus, or only the result
tables, does not have to take the code with it.

Three archives, each self-contained for licensing. Every one carries
`LICENSE-DATA` and `NOTICE`, because a corpus archive downloaded on its
own must still tell the reader that no licence is asserted over the
harvested records.

**The archives are byte-reproducible.** Zip stores a modification time
per member, so an ordinary `zip` run produces a different file every
time and the archive you verify is not the archive you upload. Here
every member is written with a fixed timestamp and fixed permissions,
in sorted order, so the SHA-256 printed below is stable: build it
twice, get the same bytes, and the hash you publish is one a verifier
can reproduce.

The fixed timestamp is 1980-01-01, the zero of the DOS date format zip
uses. It is not a claim about when anything was written — the real
timestamps are in `eval/corpus/manifest.csv` (`retrieved_at`) and in the
provenance records (`generated_at`), which is where a reader should look
and where they are accurate.

Nothing here uploads anything. See `DEPOSIT.md` for the manual steps.

Usage:
    python -m eval.make_deposit_archives
    python -m eval.make_deposit_archives --out-dir dist
"""

from __future__ import annotations

import argparse
import hashlib
import re
import zipfile
from pathlib import Path

from eval.make_deposit_metadata import REPO_ROOT, read_version

#: The DOS epoch zip uses. Fixed so archives are byte-reproducible.
FIXED_TIME = (1980, 1, 1, 0, 0, 0)

#: Licensing travels with every archive. A reader who downloads one
#: piece must not have to guess what they may do with it.
ALWAYS = ("LICENSE", "LICENSE-DATA", "NOTICE", "CITATION.cff")


def _walk(root: Path, *, skip_dirs: frozenset[str] = frozenset()) -> list[Path]:
    out = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in skip_dirs or part.startswith(".") for part in path.parts):
            continue
        out.append(path)
    return out


def _members(kind: str) -> list[tuple[Path, str]]:
    """(absolute path, name inside the archive) pairs, sorted."""
    pairs: list[tuple[Path, str]] = []

    if kind == "corpus":
        base = REPO_ROOT / "eval" / "corpus"
        for path in _walk(base):
            pairs.append((path, f"corpus/{path.relative_to(base).as_posix()}"))
        pairs.append(
            (REPO_ROOT / "eval" / "README.md", "docs/eval-README.md")
        )
    elif kind == "results":
        base = REPO_ROOT / "eval" / "results"
        for path in _walk(base):
            pairs.append((path, f"results/{path.relative_to(base).as_posix()}"))
        for name in ("REPRODUCIBILITY.md", "DECISIONS.md", "FAIR-ASSESSMENT.md"):
            pairs.append((REPO_ROOT / name, f"docs/{name}"))
    else:
        raise ValueError(f"unknown archive kind: {kind}")

    for name in ALWAYS:
        path = REPO_ROOT / name
        if path.is_file():
            pairs.append((path, name))
    pairs.append((REPO_ROOT / "README.md", "README.md"))
    return sorted(set(pairs), key=lambda pair: pair[1])


#: A credential that is still live, as opposed to a redacted one. The
#: corpus legitimately contains the *names* of AWS signing parameters
#: and their non-secret values (algorithm, date, expiry), because one
#: CEADS record was served as a presigned URL and the record is kept as
#: it arrived apart from the three secret values, which the harvester
#: replaced with REDACTED-BY-HARVESTER. So the check cannot look for
#: `X-Amz-Credential`; it has to look for a value that is not the
#: redaction marker.
_LIVE_CREDENTIAL = (
    (
        "AWS signing value",
        re.compile(
            rb"X-Amz-(?:Signature|Credential|Security-Token)=(?!REDACTED)"
            rb"[A-Za-z0-9%/+_-]{16,}"
        ),
    ),
    ("AWS access key id", re.compile(rb"AKIA[0-9A-Z]{16}")),
    ("bearer token", re.compile(rb"(?i)bearer\s+[A-Za-z0-9._-]{24,}")),
    (
        "private key",
        re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    ),
)


def _refuse_live_credentials(members: list[tuple[Path, str]]) -> None:
    """Abort the build rather than package a secret.

    `tests/test_corpus_hygiene.py` already gates the corpus, but this
    builder reads the working tree rather than git, so a file that was
    never committed would still reach an archive that gets uploaded.
    A deposit is published once and cached by others; a credential that
    goes out in one cannot be recalled by deleting the file. The check
    is cheap and the failure it prevents is not reversible, which is
    the whole argument for duplicating it here.
    """
    found: list[str] = []
    for path, name in members:
        data = path.read_bytes()
        for label, pattern in _LIVE_CREDENTIAL:
            match = pattern.search(data)
            if match:
                found.append(f"{name}: {label} ({match.group(0)[:40]!r}...)")
    if found:
        raise SystemExit(
            "refusing to build: these files look like they carry a live "
            "credential.\n  " + "\n  ".join(found) + "\n\nRedact the value "
            "(the harvester writes REDACTED-BY-HARVESTER) before depositing "
            "anything. Nothing has been written."
        )


def build(kind: str, out_dir: Path, version: str) -> tuple[Path, str, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"geodcat-augmentation-eval-v{version}-{kind}.zip"
    members = _members(kind)
    _refuse_live_credentials(members)

    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, name in members:
            info = zipfile.ZipInfo(filename=name, date_time=FIXED_TIME)
            # Fixed mode too: whatever the umask was when the file was
            # checked out must not reach the archive.
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, path.read_bytes())

    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    return target, digest, len(members)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build byte-reproducible corpus and results archives."
    )
    parser.add_argument(
        "--out-dir",
        default="dist",
        help="where to write the archives (default: dist, which is ignored by git)",
    )
    args = parser.parse_args(argv)

    version = read_version()
    out_dir = (REPO_ROOT / args.out_dir).resolve()

    print(f"building deposit archives for v{version}\n")
    for kind in ("corpus", "results"):
        target, digest, count = build(kind, out_dir, version)
        size = target.stat().st_size
        print(f"  {target.name}")
        print(f"    {count} files, {size:,} bytes")
        print(f"    sha256 {digest}")
    print(
        "\nThe source archive is the one GitHub attaches to the release;\n"
        "Zenodo picks it up automatically. These two are uploaded by hand.\n"
        "See DEPOSIT.md. Nothing has been uploaded by this command."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
