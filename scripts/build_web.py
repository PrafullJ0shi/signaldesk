"""Copy the Python package, the synthetic sample data and fonts into web/ for GitHub Pages."""
from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def copy_tree(src: Path, dst: Path, skip_suffixes=(".pyc",)) -> list[str]:
    files = []
    for p in sorted(src.rglob("*")):
        if p.is_file() and not p.name.endswith(skip_suffixes) and "__pycache__" not in p.parts:
            rel = p.relative_to(src)
            (dst / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst / rel)
            files.append(rel.as_posix())
    return files


def main() -> None:
    pkg_dst = WEB / "py" / "signaldesk"
    if pkg_dst.exists():
        shutil.rmtree(pkg_dst)
    files = copy_tree(ROOT / "src" / "signaldesk", pkg_dst)
    (pkg_dst / "manifest.txt").write_text("\n".join(files) + "\n", encoding="utf-8")

    data_dst = WEB / "data" / "sample"
    if data_dst.exists():
        shutil.rmtree(data_dst)
    files = copy_tree(ROOT / "data" / "sample", data_dst)
    (data_dst / "manifest.txt").write_text("\n".join(files) + "\n", encoding="utf-8")

    fonts = WEB / "fonts"
    fonts.mkdir(exist_ok=True)
    for name in ["Gabarito/Gabarito-VariableFont_wght.ttf", "Atkinson Hyperlegible/AtkinsonHyperlegible-Regular.ttf",
                 "Atkinson Hyperlegible/AtkinsonHyperlegible-Bold.ttf"]:
        src = Path("/usr/share/fonts/truetype/sand-box/google") / name
        if src.exists():
            shutil.copy2(src, fonts / src.name)
    print("web build ok:", len(files), "data files")


if __name__ == "__main__":
    main()
