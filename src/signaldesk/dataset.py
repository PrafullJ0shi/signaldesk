"""Dataset container and loader with a documented, tolerant schema.

Canonical layout (a folder)::

    <root>/
      manifest.json          optional: {"cutoff": "YYYY-MM-DD", "horizon_weeks": 4, "synthetic": true,
                                        "label": "...", "index_name": "INDEX"}
      companies.csv          company_id, name, sector
      prices.csv             long: date, company_id, close, volume   OR wide: date, A01, A02, ...
      index.csv              date, close                             (optional; else equal-weight average)
      documents.csv|jsonl    doc_id, kind, company_id, date, source, source_type, author_id,
                             author_age_days, title, text
      filings/ transcripts/ macro/ feed/ news/ social/    folders of .txt/.md/.json files (one doc each)
      outcomes.csv           optional sealed outcomes: company_id, beat_index (0/1) [, excess_return]

Column names are matched case-insensitively against a list of aliases (see ALIASES), so a dataset
that calls the company column "ticker" or "symbol" still loads. Files are discovered by name.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .models import Company, Document

ALIASES: dict[str, list[str]] = {
    "company_id": ["company_id", "company", "company_code", "code", "ticker", "symbol", "stock", "id"],
    "name": ["name", "company_name", "display_name"],
    "sector": ["sector", "industry", "sector_name"],
    "date": ["date", "timestamp", "datetime", "published", "published_at", "time", "day", "as_of"],
    "close": ["close", "adj_close", "adjusted_close", "price", "close_price", "scaled_close"],
    "volume": ["volume", "vol", "traded_volume", "qty", "quantity"],
    "doc_id": ["doc_id", "document_id", "id", "post_id", "news_id"],
    "kind": ["kind", "type", "doc_type", "document_type", "category", "source_kind"],
    "source": ["source", "publisher", "outlet", "platform", "channel"],
    "source_type": ["source_type", "source_kind", "medium"],
    "author_id": ["author_id", "author", "user", "user_id", "handle", "account"],
    "author_age_days": ["author_age_days", "account_age_days", "account_age", "author_age"],
    "title": ["title", "headline", "subject"],
    "text": ["text", "content", "body", "document", "transcript", "message", "post"],
    "beat_index": ["beat_index", "beat", "outperformed", "label", "outcome", "y"],
    "excess_return": ["excess_return", "excess", "relative_return", "alpha"],
}

FOLDER_KINDS = {
    "filings": "filing",
    "filing": "filing",
    "results": "results",
    "transcripts": "transcript",
    "transcript": "transcript",
    "earnings_calls": "transcript",
    "macro": "macro",
    "feed": "news",
    "news": "news",
    "social": "social",
    "posts": "social",
}

KIND_NORMALISE = {
    "filing": "filing", "filings": "filing", "disclosure": "filing", "exchange_filing": "filing",
    "results": "results", "quarterly_results": "results", "earnings": "results",
    "transcript": "transcript", "earnings_call": "transcript", "call": "transcript",
    "macro": "macro", "policy": "macro", "rbi": "macro",
    "news": "news", "rss": "news", "article": "news",
    "social": "social", "post": "social", "tweet": "social", "social_media": "social",
}

PRIMARY_SOURCE_TYPES = {"exchange", "company", "regulator", "filing", "official"}


def _norm_col(c: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", c.strip().lower()).strip("_")


def resolve_columns(header: Iterable[str]) -> dict[str, str]:
    """Map canonical field -> actual column name present in the header."""
    cols = {_norm_col(h): h for h in header}
    out: dict[str, str] = {}
    for canon, aliases in ALIASES.items():
        for a in aliases:
            if a in cols:
                out[canon] = cols[a]
                break
    return out


def normalise_date(s: str) -> str:
    s = (s or "").strip()
    if not s:
        return ""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return m.group(0)
    m = re.match(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", s)
    if m:  # assume day-first (Indian convention)
        d, mo, y = m.groups()
        return f"{y}-{int(mo):02d}-{int(d):02d}"
    return s[:10]


def normalise_company(s: str) -> str:
    s = (s or "").strip()
    m = re.match(r"(?i)^company[\s_-]*([a-z]?\d+)$", s)
    if m:
        return m.group(1).upper()
    return s


@dataclass
class Dataset:
    companies: dict[str, Company] = field(default_factory=dict)
    prices: dict[str, list[tuple[str, float, float]]] = field(default_factory=dict)  # id -> [(date, close, vol)]
    index: list[tuple[str, float]] = field(default_factory=list)
    documents: list[Document] = field(default_factory=list)
    manifest: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def synthetic(self) -> bool:
        return bool(self.manifest.get("synthetic", False))

    @property
    def label(self) -> str:
        if self.synthetic:
            return self.manifest.get("label", "SYNTHETIC EXAMPLE DATA - not the official dataset")
        return self.manifest.get("label", "provided dataset")

    @property
    def cutoff(self) -> str:
        if self.manifest.get("cutoff"):
            return str(self.manifest["cutoff"])
        dates = [d for series in self.prices.values() for d, _, _ in series]
        dates += [d for d, _ in self.index]
        cutoff = max(dates) if dates else ""
        # never look past the cutoff: drop later price rows (e.g. a sealed future shipped in the same folder)
        for cid, series in self.prices.items():
            self.prices[cid] = [t for t in series if t[0] <= cutoff] if cutoff else series
        return cutoff

    def company_ids(self) -> list[str]:
        return sorted(self.companies)

    def docs_for(self, company_id: str, include_market: bool = True) -> list[Document]:
        out = []
        for d in self.documents:
            if d.company_id == company_id or (include_market and d.company_id in ("", "MARKET")):
                out.append(d)
        return out

    def doc_by_id(self, doc_id: str) -> Document | None:
        for d in self.documents:
            if d.doc_id == doc_id:
                return d
        return None

    def add_document(self, doc: Document) -> None:
        existing = {d.doc_id for d in self.documents}
        base = doc.doc_id or "ADDED"
        i = 1
        while doc.doc_id in existing or not doc.doc_id:
            doc.doc_id = f"{base}-{i}"
            i += 1
        self.documents.append(doc)


# ---------------------------------------------------------------- reading helpers

def _read_rows_text(text: str, name: str) -> list[dict[str, str]]:
    if name.endswith(".jsonl") or name.endswith(".ndjson"):
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    if name.endswith(".json"):
        obj = json.loads(text)
        if isinstance(obj, dict):
            for k in ("data", "rows", "documents", "items", "records"):
                if isinstance(obj.get(k), list):
                    obj = obj[k]
                    break
        return list(obj) if isinstance(obj, list) else [obj]
    delim = "\t" if name.endswith(".tsv") else ","
    return list(csv.DictReader(io.StringIO(text), delimiter=delim))


class _Source:
    """A folder or zip archive, read uniformly."""

    def __init__(self, path: Path):
        self.path = path
        self.zip = zipfile.ZipFile(path) if path.is_file() and path.suffix == ".zip" else None

    def files(self) -> list[str]:
        if self.zip:
            names = [n for n in self.zip.namelist() if not n.endswith("/")]
        else:
            names = [str(p.relative_to(self.path)) for p in self.path.rglob("*") if p.is_file()]
        # drop a single top-level wrapper folder inside zips
        return sorted(n.replace("\\", "/") for n in names if "__MACOSX" not in n)

    def read(self, name: str) -> str:
        if self.zip:
            return self.zip.read(name).decode("utf-8-sig", errors="replace")
        return (self.path / name).read_text(encoding="utf-8-sig", errors="replace")


def _basename(n: str) -> str:
    return n.rsplit("/", 1)[-1].lower()


def _stem(n: str) -> str:
    b = _basename(n)
    return b.rsplit(".", 1)[0]


def _find(files: list[str], stems: list[str], exts=(".csv", ".json", ".jsonl", ".tsv")) -> str | None:
    for s in stems:
        for f in files:
            if _stem(f) == s and f.lower().endswith(exts):
                return f
    for s in stems:
        for f in files:
            if s in _stem(f) and f.lower().endswith(exts):
                return f
    return None


def _get(row: dict, cols: dict[str, str], key: str, default: str = "") -> str:
    col = cols.get(key)
    if col is None:
        return default
    v = row.get(col, default)
    return default if v is None else str(v).strip()


def _to_float(s: str) -> float | None:
    try:
        return float(str(s).replace(",", ""))
    except (TypeError, ValueError):
        return None


FRONT_MATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)


def _parse_front_matter(text: str) -> tuple[dict[str, str], str]:
    m = FRONT_MATTER.match(text)
    if not m:
        return {}, text
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[_norm_col(k)] = v.strip().strip('"').strip("'")
    return meta, text[m.end():]


def _doc_from_record(rec: dict[str, Any], cols: dict[str, str], default_kind: str, fallback_id: str) -> Document:
    rec = {_norm_col(str(k)): v for k, v in rec.items()}
    kind_raw = _get(rec, cols, "kind", default_kind).lower()
    kind = KIND_NORMALISE.get(_norm_col(kind_raw), default_kind)
    age = _to_float(_get(rec, cols, "author_age_days"))
    return Document(
        doc_id=_get(rec, cols, "doc_id", fallback_id) or fallback_id,
        kind=kind,
        date=normalise_date(_get(rec, cols, "date")),
        text=str(_get(rec, cols, "text")),
        company_id=normalise_company(_get(rec, cols, "company_id")),
        source=_get(rec, cols, "source"),
        source_type=_norm_col(_get(rec, cols, "source_type")),
        author_id=_get(rec, cols, "author_id"),
        author_age_days=int(age) if age is not None else None,
        title=_get(rec, cols, "title"),
    )


def load_dataset(path: str | Path, extra_feed: list[dict[str, Any]] | None = None) -> Dataset:
    """Load a dataset folder or .zip into a Dataset. Tolerant to file and column naming."""
    src = _Source(Path(path))
    files = src.files()
    ds = Dataset()

    man = _find(files, ["manifest", "meta", "metadata"], exts=(".json",))
    if man:
        try:
            ds.manifest = json.loads(src.read(man))
        except json.JSONDecodeError:
            ds.warnings.append(f"manifest {man} is not valid JSON")

    # companies
    comp = _find(files, ["companies", "company", "universe", "stocks"])
    if comp:
        rows = _read_rows_text(src.read(comp), comp.lower())
        if rows:
            cols = resolve_columns(rows[0].keys())
            for r in rows:
                cid = normalise_company(_get(r, cols, "company_id"))
                if cid:
                    ds.companies[cid] = Company(cid, _get(r, cols, "name") or f"Company {cid}", _get(r, cols, "sector") or "Unknown")

    # prices
    pr = _find(files, ["prices", "price", "ohlcv", "market_data", "daily_prices"])
    if pr:
        rows = _read_rows_text(src.read(pr), pr.lower())
        if rows:
            cols = resolve_columns(rows[0].keys())
            if "company_id" in cols and "close" in cols:
                for r in rows:
                    cid = normalise_company(_get(r, cols, "company_id"))
                    c = _to_float(_get(r, cols, "close"))
                    v = _to_float(_get(r, cols, "volume")) or 0.0
                    if cid and c is not None:
                        ds.prices.setdefault(cid, []).append((normalise_date(_get(r, cols, "date")), c, v))
            else:  # wide format: date, <company columns...>
                date_col = cols.get("date") or list(rows[0].keys())[0]
                for r in rows:
                    d = normalise_date(str(r.get(date_col, "")))
                    for k, v in r.items():
                        if k == date_col:
                            continue
                        fv = _to_float(v)
                        if fv is not None:
                            ds.prices.setdefault(normalise_company(k), []).append((d, fv, 0.0))
    for cid in ds.prices:
        ds.prices[cid].sort(key=lambda t: t[0])
        if cid not in ds.companies and cid.upper() not in ("INDEX", "NIFTY"):
            ds.companies[cid] = Company(cid, f"Company {cid}", "Unknown")

    # index
    ix = _find(files, ["index", "benchmark", "market_index"])
    if ix:
        rows = _read_rows_text(src.read(ix), ix.lower())
        if rows:
            cols = resolve_columns(rows[0].keys())
            close_col = cols.get("close")
            date_col = cols.get("date") or list(rows[0].keys())[0]
            if close_col is None:
                others = [k for k in rows[0].keys() if k != date_col]
                close_col = others[0] if others else None
            for r in rows:
                c = _to_float(r.get(close_col)) if close_col else None
                if c is not None:
                    ds.index.append((normalise_date(str(r.get(date_col, ""))), c))
            ds.index.sort()
    if not ds.index and ds.prices:
        ds.index = _equal_weight_index(ds.prices)
        ds.warnings.append("no index file found; using an equal-weight average of company prices as the index")

    # documents: tabular files
    seen_files = {x for x in (comp, pr, ix) if x}
    for f in files:
        low = f.lower()
        if f in seen_files or not low.endswith((".csv", ".jsonl", ".ndjson", ".tsv")):
            continue
        parts = low.split("/")
        folder_kind = next((FOLDER_KINDS[p] for p in parts[:-1] if p in FOLDER_KINDS), None)
        stem = _stem(f)
        if folder_kind is None and not any(k in stem for k in ("document", "filing", "transcript", "news", "feed", "social", "macro", "post")):
            continue
        if "outcome" in stem:
            continue
        rows = _read_rows_text(src.read(f), low)
        if not rows:
            continue
        cols = resolve_columns(rows[0].keys())
        if "text" not in cols:
            continue
        for i, r in enumerate(rows):
            ds.documents.append(_doc_from_record(r, cols, folder_kind or "news", f"{stem.upper()}-{i+1:04d}"))

    # documents: per-document text/json files in known folders
    for f in files:
        low = f.lower()
        parts = low.split("/")
        folder_kind = next((FOLDER_KINDS[p] for p in parts[:-1] if p in FOLDER_KINDS), None)
        if folder_kind is None or not low.endswith((".txt", ".md", ".json")):
            continue
        raw = src.read(f)
        stem = _stem(f)
        if low.endswith(".json"):
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            recs = obj if isinstance(obj, list) else [obj]
            for i, rec in enumerate(recs):
                if isinstance(rec, dict):
                    cols = resolve_columns(rec.keys())
                    ds.documents.append(_doc_from_record(rec, cols, folder_kind, f"{stem.upper()}-{i+1:04d}"))
            continue
        meta, body = _parse_front_matter(raw)
        cols = resolve_columns(list(meta.keys()) + ["text"])
        rec = dict(meta)
        rec["text"] = body
        doc = _doc_from_record(rec, cols, folder_kind, stem.upper())
        if not doc.company_id:
            m = re.search(r"(?i)company[\s_-]*([a-z]?\d+)", stem + " " + body[:300])
            if m:
                doc.company_id = m.group(1).upper()
        ds.documents.append(doc)

    # de-duplicate doc ids
    seen: dict[str, int] = {}
    for d in ds.documents:
        if d.doc_id in seen:
            seen[d.doc_id] += 1
            d.doc_id = f"{d.doc_id}-{seen[d.doc_id]}"
        else:
            seen[d.doc_id] = 0

    for item in extra_feed or []:
        ds.add_document(document_from_user_item(item, ds))

    if not ds.companies:
        ds.warnings.append("no companies found")
    return ds


def _equal_weight_index(prices: dict[str, list[tuple[str, float, float]]]) -> list[tuple[str, float]]:
    by_date: dict[str, list[float]] = {}
    for series in prices.values():
        if not series:
            continue
        base = series[0][1]
        for d, c, _ in series:
            by_date.setdefault(d, []).append(c / base if base else 1.0)
    return sorted((d, 100.0 * sum(v) / len(v)) for d, v in by_date.items())


def document_from_user_item(item: dict[str, Any], ds: Dataset | None = None) -> Document:
    """Build a Document from a judge-added feed item (dict with text and optional metadata)."""
    cols = resolve_columns(item.keys())
    doc = _doc_from_record(item, cols, "news", "ADDED")
    doc.origin = "judge_added"
    if not doc.date and ds is not None:
        doc.date = ds.cutoff
    if not doc.source_type:
        doc.source_type = "social" if doc.kind == "social" else ""
    return doc
