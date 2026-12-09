"""Passage splitting and BM25 retrieval. Every retrieved passage keeps its document id and offsets."""
from __future__ import annotations

import math
from collections import Counter, defaultdict

from .models import Document, Passage
from .textutil import sentences, tokens


def split_passages(doc: Document) -> list[Passage]:
    out = []
    for i, (s, e, t) in enumerate(sentences(doc.text)):
        out.append(Passage(f"{doc.doc_id}#p{i+1}", doc.doc_id, s, e, t))
    if not out and doc.text.strip():
        out.append(Passage(f"{doc.doc_id}#p1", doc.doc_id, 0, len(doc.text), doc.text.strip()))
    return out


class BM25:
    def __init__(self, passages: list[Passage], k1: float = 1.4, b: float = 0.75):
        self.passages = passages
        self.k1, self.b = k1, b
        self.tf = [Counter(tokens(p.text)) for p in passages]
        self.lens = [sum(c.values()) for c in self.tf]
        self.avg = (sum(self.lens) / len(self.lens)) if self.lens else 0.0
        df: dict[str, int] = defaultdict(int)
        for c in self.tf:
            for t in c:
                df[t] += 1
        n = len(passages)
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}
        self.post: dict[str, list[int]] = defaultdict(list)
        for i, c in enumerate(self.tf):
            for t in c:
                self.post[t].append(i)

    def search(self, query: str, k: int = 5, allowed: set[int] | None = None) -> list[tuple[Passage, float]]:
        q = tokens(query)
        scores: dict[int, float] = defaultdict(float)
        for t in q:
            if t not in self.idf:
                continue
            for i in self.post[t]:
                if allowed is not None and i not in allowed:
                    continue
                f = self.tf[i][t]
                denom = f + self.k1 * (1 - self.b + self.b * self.lens[i] / (self.avg or 1))
                scores[i] += self.idf[t] * f * (self.k1 + 1) / denom
        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], self.passages[kv[0]].passage_id))
        return [(self.passages[i], s) for i, s in ranked[:k]]
