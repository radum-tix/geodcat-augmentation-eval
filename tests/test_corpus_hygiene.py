"""Repo invariant: no committed corpus or sample file carries a live credential.

One CEADS asset's `edc:baseUrl` carries a presigned S3 URL.
`eval/harvest_dataspace` blanks its signing values before writing anything
to disk (`_redact_signing_params`), and `NOTICE` records the redaction.

That harvester-side guard is only as good as the next harvest. This test
is the repo-side one: it reads what is actually committed, so a new source,
a re-harvest, or a hand-edited snapshot cannot quietly reintroduce a bearer
credential. It is deliberately a check on *files*, not on the harvester's
code path.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

# Trees whose contents are committed verbatim-ish from third-party catalogues
# or generated from them. `eval/_probe/` is untracked scratch and excluded by
# not being listed.
SCANNED_DIRS = (
    REPO_ROOT / "eval" / "corpus",
    REPO_ROOT / "eval" / "samples",
    REPO_ROOT / "eval" / "results",
)

# A value that authenticates the bearer. Matched on the query-string form,
# which is how every one of these arrives. Kept in step with
# `eval.harvest_dataspace._SIGNING_PARAMS`; the placeholder it substitutes
# is excluded below rather than by a negative lookahead, so a failure
# message can show what was found.
_SIGNING_PARAM_RE = re.compile(
    r"(?:X-Amz-Credential|X-Amz-Security-Token|X-Amz-Signature"
    r"|X-Goog-Credential|X-Goog-Signature)=([^&\"\s]+)",
    re.IGNORECASE,
)

_REDACTED = "REDACTED-BY-HARVESTER"

# Long bearer-ish tokens that are not query parameters. `eyJ` is base64 for
# `{"`, so a three-segment dotted run starting there is a JWT.
_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")

_TEXT_SUFFIXES = {".json", ".jsonld", ".csv", ".md", ".ttl", ".xml", ".txt"}


def _scanned_files() -> list[Path]:
    files: list[Path] = []
    for d in SCANNED_DIRS:
        if not d.exists():
            continue
        files.extend(
            p for p in d.rglob("*") if p.is_file() and p.suffix.lower() in _TEXT_SUFFIXES
        )
    return sorted(files)


def test_scan_covers_the_corpus() -> None:
    """Guard the guard: an empty scan would pass every assertion below."""
    files = _scanned_files()
    assert len(files) > 100, f"expected the committed corpus, found {len(files)} file(s)"


@pytest.mark.parametrize("path", _scanned_files(), ids=lambda p: p.name)
def test_no_live_signing_credential(path: Path) -> None:
    text = path.read_text(encoding="utf-8", errors="replace")

    live = [v for v in _SIGNING_PARAM_RE.findall(text) if v != _REDACTED]
    assert not live, (
        f"{path.relative_to(REPO_ROOT)} carries {len(live)} unredacted "
        f"presigned-URL signing value(s). Re-run the harvester, or apply "
        f"eval.harvest_dataspace._redact_signing_params, before committing."
    )

    jwts = _JWT_RE.findall(text)
    assert not jwts, (
        f"{path.relative_to(REPO_ROOT)} carries {len(jwts)} JWT-shaped "
        f"token(s), e.g. {jwts[0][:24]}…"
    )
