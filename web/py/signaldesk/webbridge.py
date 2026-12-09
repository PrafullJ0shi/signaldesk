"""Functions called from the browser app (Pyodide). Keeps session state for added feed items."""
from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

from .compare import compare_runs
from .dataset import load_dataset
from .pipeline import run_desk
from .shocks import sample_shocks

_ADDED: dict[str, list[dict]] = {}
_LAST: dict[str, dict] = {}


def _run(path: str) -> dict:
    ds = load_dataset(path, extra_feed=_ADDED.get(path, []))
    res = run_desk(ds)
    res["added_feed_items"] = list(_ADDED.get(path, []))
    return res


def run(path: str, _unused: str = "[]") -> str:
    res = _run(path)
    _LAST[path] = res
    return json.dumps(res, ensure_ascii=False)


def add_and_rerun(path: str, item_json: str) -> str:
    before = _LAST.get(path) or _run(path)
    item = json.loads(item_json)
    n = len(_ADDED.get(path, [])) + 1
    if not item.get("doc_id") or item.get("doc_id") == "ADDED":
        item["doc_id"] = f"ADDED-{n}"
    _ADDED.setdefault(path, []).append(item)
    after = _run(path)
    _LAST[path] = after
    return json.dumps({"result": after, "comparison": compare_runs(before, after)}, ensure_ascii=False)


def reset(path: str) -> str:
    _ADDED[path] = []
    return run(path)


def shocks(path: str) -> str:
    ds = load_dataset(path)
    return json.dumps({s["id"]: s for s in sample_shocks(ds.cutoff)}, ensure_ascii=False)


def load_zip(zip_path: str) -> str:
    target = Path("/data/uploaded")
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(target)
    key = str(target)
    _ADDED[key] = []
    return run(key)
