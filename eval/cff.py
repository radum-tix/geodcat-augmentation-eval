"""A reader for the YAML subset that CITATION.cff uses.

Why not PyYAML. PyYAML happens to be importable in the development
virtualenv this repository was built in, but it is **not** in
`requirements.lock` and not a dependency of anything this repository
declares. A generator that imported it would work here and fail in CI
and in any environment built from the lock, which is the worst
combination: it would pass for the author and break for the verifier.

So this module reads the subset of YAML that `CITATION.cff` actually
contains, and nothing else:

- nested block mappings (`key: value`, `key:` + indented block)
- block sequences of scalars (`- GeoDCAT-AP`) and of mappings
  (`- family-names: Marin` + indented siblings)
- plain, single-quoted and double-quoted scalars
- folded block scalars (`>-`, `>`) and literal ones (`|`, `|-`)
- `#` comments on their own line or after a plain scalar

It deliberately does **not** implement flow collections (`[a, b]`,
`{a: 1}`), anchors, aliases, tags, multiple documents, or complex keys.
Any of those raises `CffError` rather than being silently mis-read: a
parser that guesses is worse than one that stops, because the output
here becomes deposit metadata that nobody re-reads.

`tests/test_deposit_metadata.py` cross-checks every value this module
returns against PyYAML whenever PyYAML is importable, so the subset
stays honest in development even though it is not relied on at run
time.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

__all__ = ["CffError", "load", "loads"]


class CffError(ValueError):
    """The file used a YAML construct this reader does not implement."""


def _strip_comment(text: str) -> str:
    """Drop a trailing `#` comment from a plain scalar.

    A `#` only starts a comment when preceded by whitespace or at the
    start, which is what keeps `https://orcid.org/...#frag` intact.
    """
    out = []
    quote: str | None = None
    for i, ch in enumerate(text):
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
            out.append(ch)
            continue
        if ch == "#" and (i == 0 or text[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _scalar(text: str) -> Any:
    """Convert a plain or quoted scalar to a Python value."""
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        body = text[1:-1]
        if text[0] == '"':
            # Only the escapes CFF realistically carries.
            body = body.replace('\\"', '"').replace("\\\\", "\\")
        else:
            body = body.replace("''", "'")
        return body
    if text in ("true", "True"):
        return True
    if text in ("false", "False"):
        return False
    if text in ("null", "~", ""):
        return None
    for cast in (int, float):
        try:
            return cast(text)
        except ValueError:
            pass
    for bad, what in (("[", "flow sequence"), ("{", "flow mapping"),
                      ("&", "anchor"), ("*", "alias"), ("!", "tag")):
        if text.startswith(bad):
            raise CffError(f"{what} is not supported by this reader: {text!r}")
    return text


class _Reader:
    def __init__(self, text: str) -> None:
        # Keep every line: a `#` inside a block scalar is content, so
        # comments cannot be filtered out up front.
        self.lines = text.splitlines()
        self.n = len(self.lines)

    def _indent(self, i: int) -> int:
        line = self.lines[i]
        return len(line) - len(line.lstrip(" "))

    def _structural(self, i: int) -> bool:
        """True if line i carries structure rather than blank or comment."""
        stripped = self.lines[i].strip()
        return bool(stripped) and not stripped.startswith("#")

    def _next(self, i: int) -> int:
        while i < self.n and not self._structural(i):
            i += 1
        return i

    def _block_scalar(self, i: int, header: str, parent_indent: int) -> tuple[str, int]:
        """Read a `>`/`|` block starting after line i."""
        fold = header[0] == ">"
        chomp = "-" if "-" in header else ("+" if "+" in header else "")
        body: list[str] = []
        i += 1
        content_indent: int | None = None
        while i < self.n:
            raw = self.lines[i]
            if raw.strip():
                ind = len(raw) - len(raw.lstrip(" "))
                if ind <= parent_indent:
                    break
                if content_indent is None:
                    content_indent = ind
                body.append(raw[content_indent:] if ind >= content_indent else raw.strip())
            else:
                body.append("")
            i += 1
        while body and not body[-1]:
            body.pop()
        if fold:
            # Fold: blank lines become one newline, others join with a space.
            out_parts: list[str] = []
            run: list[str] = []
            for line in body:
                if line:
                    run.append(line)
                else:
                    out_parts.append(" ".join(run))
                    run = []
            out_parts.append(" ".join(run))
            text = "\n".join(p for p in out_parts)
        else:
            text = "\n".join(body)
        if chomp != "-":
            text += "\n"
        return text, i

    def parse(self, i: int, indent: int) -> tuple[Any, int]:
        i = self._next(i)
        if i >= self.n or self._indent(i) < indent:
            return None, i
        if self.lines[i].lstrip().startswith("- "):
            return self._sequence(i, self._indent(i))
        return self._mapping(i, self._indent(i))

    def _sequence(self, i: int, indent: int) -> tuple[list[Any], int]:
        items: list[Any] = []
        while True:
            i = self._next(i)
            if i >= self.n or self._indent(i) != indent:
                break
            stripped = self.lines[i].lstrip()
            if not stripped.startswith("-"):
                break
            after = stripped[1:]
            if after.strip() == "":
                value, i = self.parse(i + 1, indent + 1)
                items.append(value)
                continue
            if not after.startswith(" "):
                raise CffError(f"line {i + 1}: expected a space after '-'")
            inline = after[1:]
            item_indent = indent + 2 + (len(inline) - len(inline.lstrip(" ")))
            inline = inline.lstrip(" ")
            if ":" in inline and not inline.split(":", 1)[0].strip().startswith(("\"", "'")):
                # A mapping whose first key sits on the dash line.
                key, _, rest = inline.partition(":")
                sub, i = self._mapping_from(i, item_indent, key.strip(), rest)
                items.append(sub)
            else:
                items.append(_scalar(_strip_comment(inline)))
                i += 1
        return items, i

    def _mapping(self, i: int, indent: int) -> tuple[dict[str, Any], int]:
        out: dict[str, Any] = {}
        while True:
            i = self._next(i)
            if i >= self.n or self._indent(i) != indent:
                break
            stripped = self.lines[i].lstrip()
            if stripped.startswith("- "):
                break
            if ":" not in stripped:
                raise CffError(f"line {i + 1}: not a mapping entry: {stripped!r}")
            key, _, rest = stripped.partition(":")
            value, i = self._value(i, indent, rest)
            out[key.strip()] = value
        return out, i

    def _mapping_from(
        self, i: int, indent: int, first_key: str, first_rest: str
    ) -> tuple[dict[str, Any], int]:
        """A mapping whose first key was on a sequence dash line."""
        value, i = self._value(i, indent, first_rest)
        out = {first_key: value}
        rest, i = self._mapping(i, indent) if self._continues(i, indent) else ({}, i)
        out.update(rest)
        return out, i

    def _continues(self, i: int, indent: int) -> bool:
        i = self._next(i)
        return (
            i < self.n
            and self._indent(i) == indent
            and not self.lines[i].lstrip().startswith("- ")
        )

    def _value(self, i: int, indent: int, rest: str) -> tuple[Any, int]:
        rest_stripped = rest.strip()
        if rest_stripped[:1] in (">", "|") and (
            len(rest_stripped) == 1 or rest_stripped[1] in "-+"
        ):
            return self._block_scalar(i, rest_stripped, indent)
        if rest_stripped == "" or rest_stripped.startswith("#"):
            nxt = self._next(i + 1)
            if nxt < self.n and self._indent(nxt) > indent:
                return self.parse(i + 1, indent + 1)
            return None, i + 1
        return _scalar(_strip_comment(rest_stripped)), i + 1


def loads(text: str) -> dict[str, Any]:
    reader = _Reader(text)
    if any(line.strip() in ("---", "...") for line in reader.lines):
        # One document is all CFF allows; a separator means something
        # unexpected, so stop rather than read half the file.
        raise CffError("document separators are not supported by this reader")
    value, _ = reader.parse(0, 0)
    if not isinstance(value, dict):
        raise CffError("the top level of a CITATION.cff must be a mapping")
    return value


def load(path: str | Path) -> dict[str, Any]:
    return loads(Path(path).read_text(encoding="utf-8"))
