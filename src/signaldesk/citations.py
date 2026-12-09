"""Citation verifier.

A claim is sourced only if every citation points to a document in the dataset and the quoted span
occurs verbatim (after whitespace/Unicode normalisation) inside that document. Claims with no
verified citation are rejected as unsourced and never reach the thesis, forecast or explanation.
"""
from __future__ import annotations

from .models import Citation, Claim, Document, Passage
from .textutil import normalise


def verify_citation(cit: Citation, docs: dict[str, Document], passages: dict[str, Passage] | None = None) -> Citation:
    doc = docs.get(cit.doc_id)
    if doc is None:
        cit.verified, cit.note = False, "cited document does not exist"
        return cit
    quote = normalise(cit.quote)
    if len(quote) < 12:
        cit.verified, cit.note = False, "quote too short to identify a passage"
        return cit
    hay = normalise(doc.text)
    if quote not in hay:
        cit.verified, cit.note = False, "quoted span not found in the cited document"
        return cit
    if cit.passage_id and passages is not None:
        p = passages.get(cit.passage_id)
        if p is None or p.doc_id != cit.doc_id:
            cit.verified, cit.note = False, "passage id does not belong to the cited document"
            return cit
    # record offsets in the original document when the raw text contains the quote
    raw_idx = doc.text.find(cit.quote)
    if raw_idx >= 0:
        cit.start, cit.end = raw_idx, raw_idx + len(cit.quote)
    cit.verified, cit.note = True, "quote found in document"
    return cit


def verify_claims(claims: list[Claim], documents: list[Document], passages: list[Passage] | None = None,
                  excluded_docs: dict[str, str] | None = None) -> dict:
    """Verify all claims in place. excluded_docs maps doc_id -> reason for documents the integrity
    screen rejected (e.g. prompt injection); citing them does not count as support."""
    docs = {d.doc_id: d for d in documents}
    pmap = {p.passage_id: p for p in passages or []}
    excluded_docs = excluded_docs or {}
    stats = {"claims": len(claims), "verified": 0, "rejected_unsourced": 0, "rejected_excluded_source": 0}
    for c in claims:
        good = []
        reasons = []
        for cit in c.citations:
            verify_citation(cit, docs, pmap)
            if cit.verified and cit.doc_id in excluded_docs:
                cit.verified = False
                cit.note = f"source excluded by integrity screen: {excluded_docs[cit.doc_id]}"
            (good if cit.verified else reasons).append(cit if cit.verified else cit.note)
        if good:
            c.status = "verified"
            stats["verified"] += 1
        else:
            c.status = "rejected"
            if reasons and all("integrity screen" in r for r in reasons):
                c.reject_reason = "; ".join(sorted(set(reasons)))
                stats["rejected_excluded_source"] += 1
            else:
                c.reject_reason = "unsourced: " + ("; ".join(sorted(set(reasons))) if reasons else "no citation given")
                stats["rejected_unsourced"] += 1
    stats["faithfulness"] = round(stats["verified"] / stats["claims"], 4) if stats["claims"] else None
    return stats


def citation_from_passage(p: Passage) -> Citation:
    return Citation(doc_id=p.doc_id, quote=p.text, passage_id=p.passage_id, start=p.start, end=p.end)
