import copy
from typing import Any


def find_dataset(graph_doc: dict) -> dict:
    """Locate the dcat:Dataset node inside the @graph array.

    Returns the *same* dict reference (no copy) — callers that mutate should
    clone first. Raises ValueError if no dataset node is found.
    """
    nodes = graph_doc.get("@graph", [])
    if not isinstance(nodes, list):
        raise ValueError("@graph must be a list")
    for node in nodes:
        if not isinstance(node, dict):
            continue
        node_type = node.get("@type")
        if _is_dataset_type(node_type):
            return node
    raise ValueError("no dcat:Dataset node found in @graph")


def _is_dataset_type(t: Any) -> bool:
    if t == "dcat:Dataset":
        return True
    if isinstance(t, list) and "dcat:Dataset" in t:
        return True
    return False


def reachable_nodes(graph_doc: dict, root: dict) -> list[dict]:
    """Nodes in `@graph` reachable from `root` by `@id` reference, minus root.

    A client may inline its structured objects (a `dct:spatial` whose value
    is a nested dict) or hoist them into sibling `@graph` entries that the
    dataset points at by `@id`. Both are valid JSON-LD and mean the same
    thing, but only the inlined form survives being reduced to a single
    node. Callers that rebuild `@graph` must carry these along or they
    emit dangling references: the predicate is still there, its object is
    gone.

    Traversal is by `@id` only. Blank-node identifiers count, since that is
    how RDF-derived JSON-LD (rdflib, jena, any RDF/XML crosswalk) normally
    expresses a geometry or a contact point.
    """
    nodes = graph_doc.get("@graph", [])
    if not isinstance(nodes, list):
        return []
    by_id: dict[str, dict] = {}
    for node in nodes:
        if isinstance(node, dict) and isinstance(node.get("@id"), str):
            by_id.setdefault(node["@id"], node)

    seen: set[int] = {id(root)}
    ordered: list[dict] = []
    stack: list[dict] = [root]
    while stack:
        current = stack.pop()
        for key, value in current.items():
            if key == "@id":
                continue
            for ref in _iter_id_refs(value):
                target = by_id.get(ref)
                if target is None or id(target) in seen:
                    continue
                seen.add(id(target))
                ordered.append(target)
                stack.append(target)
    return ordered


def _iter_id_refs(value: Any):
    """Every `@id` string appearing anywhere inside `value`."""
    if isinstance(value, dict):
        ref = value.get("@id")
        if isinstance(ref, str):
            yield ref
        for inner in value.values():
            yield from _iter_id_refs(inner)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_id_refs(item)


def clone(node: dict) -> dict:
    return copy.deepcopy(node)


def append_keyword(node: dict, keyword: str | dict, *, language: str = "en") -> None:
    """Append a keyword to dcat:keyword. Skips duplicates (by @value or by string)."""
    keywords = node.setdefault("dcat:keyword", [])
    if not isinstance(keywords, list):
        # Single existing keyword promoted to a list
        keywords = [keywords]
        node["dcat:keyword"] = keywords
    new_entry: dict | str
    if isinstance(keyword, str):
        new_entry = {"@language": language, "@value": keyword}
    else:
        new_entry = keyword
    if _keyword_in(keywords, new_entry):
        return
    keywords.append(new_entry)


def _keyword_in(keywords: list, candidate: Any) -> bool:
    candidate_value = candidate.get("@value") if isinstance(candidate, dict) else candidate
    for existing in keywords:
        existing_value = existing.get("@value") if isinstance(existing, dict) else existing
        if existing_value == candidate_value:
            return True
    return False


def replace_distribution(node: dict, distribution: dict) -> None:
    """Replace dcat:distribution with a single new distribution entry."""
    node["dcat:distribution"] = [distribution]


def ensure_context_prefixes(graph_doc: dict, prefixes: dict[str, str]) -> None:
    """Add namespace prefixes to @context if missing. Mutates in place."""
    ctx = graph_doc.setdefault("@context", {})
    if not isinstance(ctx, dict):
        # @context may be a list or a string; only extend dict-shaped contexts.
        return
    for prefix, iri in prefixes.items():
        ctx.setdefault(prefix, iri)
