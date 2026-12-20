"""Search vocabulary for the animation library. No database writes or network I/O."""

from __future__ import annotations

import json
import re
from pathlib import Path

_DATA = json.loads(
    (Path(__file__).resolve().parents[1] / "references" / "terms.json").read_text("utf-8-sig")
)
DOMAINS: list[str] = list(_DATA["domains"])
METHODS: list[dict] = _DATA["methods"]
FACETS: dict[str, list[str]] = _DATA["facets"]
CORRECTIONS: dict[str, list[str]] = _DATA["corrections"]


def _pattern(words):
    # Match initialisms in Chinese, including FOV角 and 3D建模; avoid matching IK in bike.
    def escape(w):
        a = r"(?<![A-Za-z0-9_])" if w[0].isascii() and w[0].isalnum() else ""
        b = r"(?![A-Za-z0-9_])" if w[-1].isascii() and w[-1].isalnum() else ""
        return a + re.escape(w) + b

    return re.compile(
        "|".join(escape(s) for s in sorted(set(words), key=lambda x: (-len(x), x))), re.I | re.ASCII
    )


_FIXES = {a.casefold(): k for k, al in CORRECTIONS.items() for a in [k, *al]}
_REPLACE = _pattern(_FIXES)


def normalize(text: str) -> str:
    """Expand known variants only. Keep the original text separately when indexing."""
    return _REPLACE.sub(lambda m: _FIXES[m.group(0).casefold()], text or "")


def _index(rows):
    result = {}
    for key, phrases in rows:
        for phrase in phrases:
            normalized = normalize(phrase).casefold().strip()
            if len(normalized) < 2:
                raise ValueError(f"标签过短 {key}: {phrase!r}")
            result.setdefault(normalized, set()).add(key)
    return result, _pattern(result)


_DOMAIN_MAP, _DOMAIN_RE = _index((k, [k, *v]) for k, v in _DATA["domains"].items())
_METHOD_MAP, _METHOD_RE = _index((m["id"], [m["id"], m["title"], *m["aliases"]]) for m in METHODS)
_BY_ID = {m["id"]: m for m in METHODS}
if len(_BY_ID) != len(METHODS):
    raise ValueError("技法 ID 重复")
for _m in METHODS:
    if not set(_m["domains"]).issubset(DOMAINS):
        raise ValueError(f"未知领域 {_m['id']}")


def _find(text, pattern, index):
    hits = set()
    for match in pattern.finditer(text):
        hits.update(index[match.group(0).casefold()])
    return hits


def method_ids(text: str) -> list[str]:
    """Only explicit method terms link to cards. Broad tags stay searchable independently."""
    found = _find(normalize(text), _METHOD_RE, _METHOD_MAP)
    return [m for m in _BY_ID if m in found]


def classify(text: str) -> list[str]:
    """Combine domain keywords and domains of directly named methods. Stable order."""
    value = normalize(text)
    hits = _find(value, _DOMAIN_RE, _DOMAIN_MAP)
    for k in _find(value, _METHOD_RE, _METHOD_MAP):
        hits.update(_BY_ID[k]["domains"])
    return [d for d in DOMAINS if d in hits]
