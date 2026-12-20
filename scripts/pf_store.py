"""Versioned local catalogue. Source media are always external."""

import collections
import hashlib
import json
import math
import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = Path(os.environ.get("ANIMATION_LIBRARY") or Path.home() / "AnimationLibrary")
STAGES = ("待复核", "已观察", "已分析", "已复现", "已应用", "用户认可", "跨项目验证")
STATUS = ("accepted", "review", "skipped", "failed", "bookmark")
KINDS = "work section shot beat keyframe layer method asset component validation failure transition note".split()
SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
 id TEXT PRIMARY KEY,kind TEXT NOT NULL,rev INTEGER NOT NULL,doc TEXT NOT NULL CHECK(json_valid(doc))
);
CREATE TABLE IF NOT EXISTS facets (
 entry TEXT REFERENCES records(id),axis TEXT,value TEXT,PRIMARY KEY(entry,axis,value)
);
CREATE INDEX IF NOT EXISTS by_tag ON facets(axis,value,entry);
CREATE TABLE IF NOT EXISTS edges (
 src TEXT REFERENCES records(id) DEFERRABLE INITIALLY DEFERRED,
 rel TEXT, dst TEXT REFERENCES records(id) DEFERRABLE INITIALLY DEFERRED,
 PRIMARY KEY(src,rel,dst)
);
CREATE INDEX IF NOT EXISTS reverse_edge ON edges(dst,rel,src);
CREATE TABLE IF NOT EXISTS history (
 entry TEXT REFERENCES records(id),rev INTEGER NOT NULL,doc TEXT NOT NULL,PRIMARY KEY(entry,rev)
);
PRAGMA user_version=1;
"""


def dump(o):
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def ident(kind, *keys):
    return kind + ":" + hashlib.sha256(dump(keys).encode()).hexdigest()[:24]


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def uniq(values):
    return list(dict.fromkeys(x.strip() for x in values if isinstance(x, str) and x.strip()))


def textpath(p, home):
    if not p:
        return None
    for marker, root in [("@/", ROOT), ("library/", home)]:
        if p.startswith(marker):
            path = (root / p[len(marker) :]).resolve()
            if not path.is_relative_to(root.resolve()):
                raise ValueError("索引路径超出目录")
            return path
    if p.startswith(("https://", "http://")):
        return None
    return Path(p)


def play(url, sec):
    if not url or sec is None:
        return url
    if "bilibili.com/video/" in url:
        return url + ("&" if "?" in url else "?") + "t=" + str(int(sec))
    return url.partition("#")[0] + "#t=" + str(round(sec, 6))


def node(key, kind, title, **kw):
    r = dict(
        id=key,
        kind=kind,
        title=title,
        summary="",
        work_id="",
        parent="",
        start=None,
        end=None,
        status="accepted",
        stage="已分析",
        tags=[],
        domains=[],
        aliases=[],
        data={},
        facets={},
        image="",
        url="",
        play_url="",
        quality=3,
    )
    r.update(kw)
    return r


def validate(r):
    if (
        not isinstance(r, dict)
        or r.get("kind") not in KINDS
        or not re.fullmatch(r"[\w:@./-]{1,220}", r.get("id", ""))
        or not r.get("title", "").strip()
    ):
        raise ValueError("记录 ID、类型或标题无效")
    if r.get("status") not in STATUS or r.get("stage") not in STAGES:
        raise ValueError("审核状态无效")
    for k in ("tags", "domains", "aliases"):
        if not isinstance(r[k], list) or not all(isinstance(a, str) for a in r[k]):
            raise ValueError(k + " 需为字符串数组")
    a, b = r["start"], r["end"]
    if (a is None) != (b is None) or (a is not None and (not math.isfinite(a + b) or a < 0 or b < a)):
        raise ValueError("无效时间段")
    if r["kind"] == "failure" and r["status"] != "failed":
        raise ValueError("失败记录只能进入失败集")
    if (
        not isinstance(r["data"], dict)
        or not isinstance(r["facets"], dict)
        or not all(
            isinstance(v, list) and all(isinstance(x, str) for x in v) for v in r["facets"].values()
        )
    ):
        raise ValueError("分类格式无效")
    if not 0 <= r["quality"] <= 5:
        raise ValueError("证据优先级需为 0–5")
    for k in ("url", "play_url"):
        if r.get(k) and urlsplit(r[k]).scheme not in ("http", "https", "file"):
            raise ValueError("链接协议无效")
    if r.get("image") and not re.fullmatch(
        r"(?:@/assets/(?:cuts|r6)/[0-9]{3}\.jpg|library/sheets/[a-f0-9]+\.webp)", r["image"]
    ):
        raise ValueError("只允许原有样帧引用或库内接触表")


def safe_output(path, text, overwrite=False):
    path = Path(path)
    if path.is_symlink() or path.exists() and not overwrite:
        raise ValueError(f"已存在，选择其他输出位置 {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w" if overwrite else "x", encoding="utf8") as f:
        f.write(text)


class Library:
    def __init__(self, home=DEFAULT, write=False, create=False):
        self.home = Path(home).expanduser().resolve()
        self.path = self.home / "library.sqlite3"
        if create:
            self.home.mkdir(parents=True, exist_ok=True)
        if not self.path.is_file() and not create:
            raise ValueError("尚无库，请先运行 library.py migrate")
        if self.path.is_symlink():
            raise ValueError("库文件不能是符号链接")
        self.db = sqlite3.connect(
            self.path.as_uri() + "?mode=" + ("rwc" if create else "rw" if write else "ro"),
            uri=True,
            timeout=12,
        )
        self.db.execute("PRAGMA foreign_keys=ON")
        if self.db.execute("PRAGMA user_version").fetchone()[0] not in ([0, 1] if create else [1]):
            raise ValueError("库结构版本不同")
        if create:
            self.db.executescript(SCHEMA)
        if write or create:
            self.db.execute("BEGIN IMMEDIATE")
        self.counts = collections.Counter()
        self.newfiles = []

    def __enter__(self):
        return self

    def __exit__(self, t, v, b):
        done = False
        try:
            if t is None:
                self.db.commit()
                done = True
        finally:
            self.db.close()
            if not done:
                for file in self.newfiles:
                    file.unlink(missing_ok=True)

    def get(self, key):
        a = self.db.execute("SELECT doc FROM records WHERE id=?", (key,)).fetchone()
        return json.loads(a[0]) if a else None

    def require(self, key):
        x = self.get(key)
        if not x:
            raise ValueError("找不到条目 " + key)
        return x

    def rows(self, kind=None):
        q = "SELECT doc FROM records" + (" WHERE kind=?" if kind else "") + " ORDER BY id"
        return [json.loads(s) for (s,) in self.db.execute(q, (kind,) if kind else ())]

    def link(self, a, rel, b):
        if not a or not b or a == b:
            return
        n = self.db.execute("INSERT OR IGNORE INTO edges VALUES(?,?,?)", (a, rel, b)).rowcount
        self.counts["edges"] += n

    def put(self, r, *, replace=False):
        validate(r)
        doc = dump(r)
        key = r["id"]
        old = self.db.execute("SELECT rev,doc FROM records WHERE id=?", (key,)).fetchone()
        if old and doc == old[1]:
            return False
        if old and not replace:
            raise ValueError("该 ID 有其他内容，请使用新版本或复核后更新 " + key)
        if old:
            self.db.execute("INSERT INTO history VALUES(?,?,?)", (key, *old))
            self.db.execute("DELETE FROM facets WHERE entry=?", (key,))
            self.db.execute("DELETE FROM edges WHERE src=? AND rel IN ('parent','work')", (key,))
        self.db.execute(
            "INSERT INTO records VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET doc=excluded.doc,rev=excluded.rev",
            (key, r["kind"], old[0] + 1 if old else 1, doc),
        )
        for k, vs in {
            **r["facets"],
            "tag": r["tags"],
            "domain": r["domains"],
            "alias": r["aliases"],
            "status": [r["status"]],
            "stage": [r["stage"]],
        }.items():
            self.db.executemany(
                "INSERT OR IGNORE INTO facets VALUES(?,?,?)", [(key, k, v) for v in uniq(vs)]
            )
        self.link(key, "parent", r["parent"])
        self.link(key, "work", r["work_id"])
        self.counts["updated" if old else "added"] += 1
        return True

    def snapshot(self):
        return {
            "schema": 1,
            "records": self.rows(),
            "edges": [list(t) for t in self.db.execute("SELECT * FROM edges ORDER BY 1,2,3")],
            "history": [
                [k, v, json.loads(s)] for k, v, s in self.db.execute("SELECT * FROM history ORDER BY 1,2")
            ],
        }

    def restore(self, obj):
        if obj.get("schema") != 1:
            raise ValueError("仅支持版本 1 的元数据快照")
        for r in obj["records"]:
            self.put(r)
        for a, rel, b in obj["edges"]:
            self.link(a, rel, b)
        for key, rev, r in obj["history"]:
            validate(r)
            if r["id"] != key:
                raise ValueError("历史记录 ID 不同")
            old = self.db.execute(
                "SELECT doc FROM history WHERE entry=? AND rev=?", (key, rev)
            ).fetchone()
            if old and old[0] != dump(r):
                raise ValueError("版本冲突 " + key)
            self.db.execute("INSERT OR IGNORE INTO history VALUES(?,?,?)", (key, rev, dump(r)))
            self.db.execute("UPDATE records SET rev=max(rev,?) WHERE id=?", (rev + 1, key))

    def related(self, key):
        return [
            (rel, b)
            for rel, b in self.db.execute(
                "SELECT rel,dst FROM edges WHERE src=? UNION SELECT rel,src FROM edges WHERE dst=? ORDER BY 1,2",
                (key, key),
            )
        ]

    def catalog(self):
        rows = self.rows()
        idx = {r["id"]: r for r in rows}
        edges = collections.defaultdict(list)
        for a, rel, b in self.db.execute("SELECT * FROM edges ORDER BY 1,2,3"):
            edges[a].append(b)
            if rel != "work":
                edges[b].append(a)
        for r in rows:
            r["links"] = uniq(edges[r["id"]])
            w = idx.get(r["work_id"], {})
            r["work"] = w.get("title", r["title"] if r["kind"] == "work" else "")
            r["facets"] = {**w.get("facets", {}), **r["facets"]}
            if w.get("data", {}).get("version"):
                r["data"].setdefault("version", w["data"]["version"])
            r["url"] = r["url"] or w.get("url", "")
            r["play_url"] = r["play_url"] or play(r["url"], r["start"])
            p = textpath(r["image"], self.home)
            r["image"] = p.as_uri() if p and p.is_file() else ""
        return rows

    def stats(self):
        stats = dict(self.db.execute("SELECT kind,count(*) FROM records GROUP BY kind"))
        return dict(
            kinds=stats,
            total=sum(stats.values()),
            status=dict(
                self.db.execute("SELECT value,count(*) FROM facets WHERE axis='status' GROUP BY value")
            ),
            edges=self.db.execute("SELECT count(*) FROM edges").fetchone()[0],
            history=self.db.execute("SELECT count(*) FROM history").fetchone()[0],
            db_bytes=self.path.stat().st_size,
            sheet_bytes=sum(x.stat().st_size for x in (self.home / "sheets").glob("*.webp")),
        )
