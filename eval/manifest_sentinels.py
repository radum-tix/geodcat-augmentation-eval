"""The vocabulary for "this cell has no value, and here is why".

An empty cell is ambiguous: it can mean the field does not apply, that
the source stated nothing, or that nobody looked. A reader cannot tell
which, and neither can a script. These four tokens remove the ambiguity
by writing the absence down.

    not applicable   The field cannot apply to this row. A generated
                     record has no retrieval URL and no retrieval time.
    none observed    We looked and found nothing. No input defects were
                     detected at harvest.
    none stated      The source provided no value. Used where upstream
                     left a field empty, as distinct from us not looking.
    not found        We looked for a value we expected and it was absent.

They are bare, lowercase and fixed, so they are a closed set a consumer
can test against rather than prose it has to parse.

`source_url` is the dedupe key in every harvester, so a sentinel must
never be mistaken for a URL already seen. `absent()` is the predicate
those harvesters use; it treats both the empty string and any sentinel
as "no value here".
"""

from __future__ import annotations

NOT_APPLICABLE = "not applicable"
NONE_OBSERVED = "none observed"
NONE_STATED = "none stated"
NOT_FOUND = "not found"

SENTINELS: frozenset[str] = frozenset(
    {NOT_APPLICABLE, NONE_OBSERVED, NONE_STATED, NOT_FOUND}
)


def is_sentinel(value: str | None) -> bool:
    """True if `value` is one of the four absence tokens."""
    return (value or "").strip() in SENTINELS


def absent(value: str | None) -> bool:
    """True if `value` carries no usable content.

    Covers the empty string as well as the sentinels, so code that
    predates the sentinels keeps working and code written after them
    does not have to special-case the empty string.
    """
    return not (value or "").strip() or is_sentinel(value)


def present(value: str | None) -> bool:
    """True if `value` is real content rather than an absence token."""
    return not absent(value)
