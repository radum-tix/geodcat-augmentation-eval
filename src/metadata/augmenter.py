from . import jsonld, vocab
from .types import SegmentationType


def augment_ai_ready(
    base_graph: dict,
    *,
    job_id: str,
    segmentation_type: SegmentationType,
    coco_access_url: str,
) -> dict:
    """Augment a client GeoDCAT-AP 3.0 graph (AI-Ready path).

    Zero-loss invariant: every predicate on the input dataset node survives
    on the output, except those explicitly replaced (@id, dct:identifier,
    dct:title, dct:publisher, dcat:distribution). prov:wasDerivedFrom is
    added; processing keywords are appended to dcat:keyword (deduped).
    """
    cloned = jsonld.clone(base_graph)
    dataset = jsonld.find_dataset(cloned)

    original_id = dataset.get("@id")
    original_title = dataset.get("dct:title")
    original_description = dataset.get("dct:description")

    dataset_iri = f"{vocab.TIMEWORX_DATASET_NS}/{job_id}"
    dataset["@id"] = dataset_iri
    dataset["dct:identifier"] = job_id
    dataset["dct:title"] = _augmented_title(original_title, segmentation_type)
    # GeoDCAT-AP 3.0 requires dct:description minCount=1. Carry the
    # original through when present, fall back to a derived description
    # when the input had none — keeps the augmenter conformant on
    # minimal-context inputs without inventing client metadata.
    dataset["dct:description"] = _augmented_description(
        original_description, segmentation_type,
    )
    dataset["dct:publisher"] = vocab.timeworx_publisher()

    for kw in vocab.PROCESSING_KEYWORDS[segmentation_type]:
        jsonld.append_keyword(dataset, kw)

    derived_from: dict = {"@id": original_id}
    if original_title is not None:
        derived_from["dct:title"] = original_title
    if original_description is not None:
        derived_from["dct:type"] = original_description
    # Append rather than assign. A client that already states its own
    # lineage is asserting something we have no licence to overwrite:
    # prov:wasDerivedFrom is in this function's *added* set, not its
    # replaced set, so by the zero-loss invariant above the client's value
    # has to survive alongside ours. Overwriting it destroyed the only
    # provenance two SAGE records carried. The predicate is many-valued in
    # PROV, so a list is the correct shape, and records that assert nothing
    # here — every other record in the corpus — still come out with the
    # single node they did before.
    existing = dataset.get("prov:wasDerivedFrom")
    if existing is None:
        dataset["prov:wasDerivedFrom"] = derived_from
    else:
        prior = existing if isinstance(existing, list) else [existing]
        dataset["prov:wasDerivedFrom"] = [derived_from, *prior]

    jsonld.replace_distribution(dataset, vocab.coco_distribution(dataset_iri, coco_access_url))

    jsonld.ensure_context_prefixes(cloned, vocab.OUTPUT_CONTEXT_PREFIXES)
    # Keep any sibling node the dataset still references. Reducing @graph to
    # the dataset alone silently deletes hoisted objects (geometries,
    # contact points) while leaving the predicate pointing at them, which
    # turns zero-loss output into dangling references. Clients that inline
    # everything are unaffected: there is nothing to carry, and @graph comes
    # out exactly as before.
    carried = jsonld.reachable_nodes(cloned, dataset)
    cloned["@graph"] = [dataset] + carried
    return cloned


def _augmented_title(original_title: str | None, segmentation_type: SegmentationType) -> str:
    base = original_title or "Untitled Dataset"
    return f"{base} — {segmentation_type.pretty} Segmentation"


def _augmented_description(
    original_description: str | None, segmentation_type: SegmentationType,
) -> str:
    if original_description:
        return original_description
    return (
        f"{segmentation_type.pretty} segmentation annotations produced by "
        f"Timeworx.io from client-provided source data."
    )
