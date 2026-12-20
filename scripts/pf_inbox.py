"""List local video candidates in 正常素材 without changing the inbox or its workflow.

An inbox status grants no quality or reuse verdict. The caller must review the
source, action and evidence separately before admitting any candidate.
"""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

_VIDEO = frozenset(
    {
        ".mp4",
        ".m4v",
        ".mov",
        ".webm",
        ".mkv",
        ".avi",
        ".mxf",
        ".mpg",
        ".mpeg",
        ".wmv",
        ".flv",
        ".ts",
        ".mts",
        ".m2ts",
        ".3gp",
        ".ogv",
    }
)
_RESTRICTED = frozenset(
    {
        "待审核",
        "待复核",
        "审核中",
        "已拒绝",
        "隔离",
        "私人",
        "隐私",
        "系统数据",
        "程序",
        "pending",
        "review",
        "quarantine",
        "private",
        "rejected",
        "metadata",
    }
)


def _linked(st: os.stat_result) -> bool:
    return bool(
        stat.S_ISLNK(st.st_mode)
        or getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _approved(root: Path) -> Path:
    if ".." in root.parts or any(part.casefold() in _RESTRICTED for part in root.parts):
        raise ValueError("请指定收件箱根目录或其中的正常素材目录。")
    base = root.absolute()
    if base.name != "正常素材":
        base = base / "正常素材"
    # Never call resolve() on an untrusted parent or silently follow junctions.
    for parent in (*reversed(base.parents), base):
        st = parent.lstat()
        if _linked(st) or not stat.S_ISDIR(st.st_mode):
            raise ValueError("正常素材及其上级路径必须是普通目录。")
    return base


def _fingerprint(path: Path, before: os.stat_result) -> str | None:
    """Ignore unfinished uploads, replaced files and links to other locations."""

    def snapshot(s):
        return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_nlink

    if before.st_size == 0 or before.st_nlink != 1:
        return None
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    digest = hashlib.sha256()
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if snapshot(os.fstat(stream.fileno())) != snapshot(before):
            return None
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    after = path.lstat()
    if _linked(after) or snapshot(after) != snapshot(before):
        return None
    return digest.hexdigest()


def discover(root: str | os.PathLike) -> list[dict]:
    """Return read-only, local video candidates, retaining paths for identical copies.

    The same bytes keep one source_id across moves. A replacement receives a new
    version hash. Only path contains local filenames. Keep this field local.
    """
    todo = [_approved(Path(root))]
    candidates = []
    while todo:
        directory = todo.pop()
        if _linked(directory.lstat()):
            continue
        for path in directory.iterdir():
            if path.name.startswith((".", "~")) or path.name.casefold() in _RESTRICTED:
                continue
            try:
                st = path.lstat()
                if _linked(st):
                    continue
                if stat.S_ISDIR(st.st_mode):
                    todo.append(path)
                    continue
                if not stat.S_ISREG(st.st_mode) or path.suffix.lower() not in _VIDEO:
                    continue
                digest = _fingerprint(path, st)
            except FileNotFoundError:
                continue  # A file was removed by the inbox while enumerating.
            if digest:
                candidates.append(
                    {
                        "title": "收件素材 · " + digest[:10],
                        "path": str(path),
                        "source_id": "inbox:" + digest,
                        "version": "sha256:" + digest,
                        "kind": "素材",
                    }
                )
    return sorted(candidates, key=lambda item: item["path"].casefold())
