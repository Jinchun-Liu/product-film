"""Generate a local, read-only view of an animation library snapshot."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

_TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "library.html"
_MARK = b"<!-- product-film:library-view -->"


def _payload(rows: list) -> str:
    # JSON is stored in a non-executable script node. The HTML parser must never
    # interpret a closing tag or comment embedded in an imported title.
    raw = json.dumps(rows, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return raw.translate({ord(c): f"\\u{ord(c):04x}" for c in "<>&\u2028\u2029"})


def render(records: list[dict], output: Path) -> None:
    """Write one HTML file. Reuse image URIs without copying or fetching media."""
    output = Path(output).absolute()
    if output.suffix.lower() != ".html" or output.is_symlink():
        raise ValueError("请指定普通 .html 文件")
    template = _TEMPLATE.read_text("utf-8-sig")
    if any(template.count(key) != 1 for key in ("/*LIBRARY_DATA*/[]", "/*TERM_FIXES*/[{}]")):
        raise ValueError("素材库模板缺少数据入口")
    if output.resolve() == _TEMPLATE.resolve():
        raise ValueError("请另选路径，保留素材库模板")
    if output.exists():
        with output.open("rb") as existing:
            if _MARK not in existing.read(128):
                raise FileExistsError(f"请保留原页面或另选文件名 {output}")
    terms = _TEMPLATE.parents[1] / "references" / "terms.json"
    fixes = json.loads(terms.read_text("utf-8-sig")).get("corrections", {}) if terms.is_file() else {}
    html = template.replace("/*TERM_FIXES*/[{}]", _payload([fixes]), 1)
    html = html.replace("/*LIBRARY_DATA*/[]", _payload(list(records)), 1)
    if (output.parent / "示例/低频延迟跟踪.html").is_file():
        html = html.replace("<body>", '<body data-tracker="yes">', 1)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".tmp", delete=False) as tmp:
        path = Path(tmp.name)
    try:
        path.write_text(html, encoding="utf-8", newline="\n")
        os.replace(path, output)
    finally:
        path.unlink(missing_ok=True)
