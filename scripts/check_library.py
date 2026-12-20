"""Outcome checks. Only temporary libraries are changed. No remote access."""

import csv
import hashlib
import json
import tempfile
from pathlib import Path

import board
import pf_case
import production_metrics
from pf_intake import intake
from pf_ops import check, review
from pf_query import search, storyboard
from pf_seed import migrate, validate_seed
from pf_store import DEFAULT, ROOT, Library, dump
from track_boxes import track


def demo_check():
    out = track(json.loads((ROOT / "assets/track-demo.json").read_text("utf8")))
    assert [f["frame"] for f in out["frames"] if f["sampled"]] == list(range(0, 120, 12))
    n = 0
    for frame in out["frames"]:
        boxes = {b["id"]: (b["x"] + b["w"] / 2, b["y"] + b["h"] / 2) for b in frame["boxes"]}
        for line in frame["links"]:
            for i, k in [(1, "source"), (2, "target")]:
                assert max(abs(x - line[a + str(i)]) for a, x in zip("xy", boxes[line[k]])) < 1e-5
                n += 1
    assert n == 2400
    return dict(frames=120, samples=10, targets=10, link_endpoints=n)


def test_intake(lib):
    docs = dict(
        url="https://example.org/film?t=8&utm_source=test",
        version="demo",
        title="旋钮转向",
        author="测试",
        aliases=["掌上控制器"],
        facets={"product": ["控制器"]},
    )
    row = dict(
        title="手指离开再追赶",
        method="框慢半拍",
        start=1,
        end=2.5,
        observation="换向时有一圈迟滞",
        purpose="强调换向",
        reason="错开两层的时间",
        conditions="轮廓完整",
        reuse="旋钮急停后收框",
        delta="相邻旋钮的边界",
        layers=[dict(title="框心")],
    )
    docs["sections"] = [dict(start=0, end=3, title="换向", shots=[row])]
    e = intake(lib, docs)["items"][0]
    assert e["status"] == "accepted"
    snap = lib.snapshot()
    assert intake(lib, docs)["counts"]["merged"] == 1 and snap == lib.snapshot()
    assert search(lib, "掌上控制器", kind="shot")["results"][0]["id"] == e["id"]
    review(lib, e["id"], "accepted", "重验延迟", detail={"reuse": "确保反转时不串号"})
    assert lib.get(e["id"])["summary"] == "确保反转时不串号"
    overlap = intake(lib, {**docs, "sections": [], "shots": [dict(row, start=1.05)]})["items"][0]
    assert overlap["status"] == "review" and overlap["overlap"] == [e["id"]]
    fingerprints = ["1c3c6c03a1c2bf84", "1c4c6c03a1c2bf04", "d314d71455766563"]
    a = intake(
        lib,
        {
            **docs,
            "sections": [],
            "url": "https://example.org/a",
            "shots": [dict(row, hashes=fingerprints)],
        },
    )["items"][0]
    b = intake(
        lib,
        {
            **docs,
            "sections": [],
            "url": "https://example.org/b",
            "shots": [dict(row, hashes=fingerprints)],
        },
    )["items"][0]
    assert a["action"] == "variant" and b["status"] == "review" and a["id"] in b["visual"]
    review(lib, b["id"], "duplicate", "核实画面与声轨一致", a["id"])
    assert lib.get(b["id"])["status"] == "skipped"
    assert intake(lib, {"skip": True})["counts"]["skipped"] == 1
    assert not search(lib, "白膜 机械臂")["total"]
    standalone = dict(
        record=True,
        kind="method",
        source="dial",
        version="1",
        title="框心响应",
        evidence="反向定位已核对",
        summary="框心错开",
    )
    sid = intake(lib, standalone)["items"][0]["id"]
    review(
        lib,
        sid,
        "accepted",
        "两个来源复核通过",
        stage="跨项目验证",
        detail={"projects": ["旋钮", "手表"]},
    )
    after = lib.snapshot()
    assert intake(lib, standalone)["counts"]["merged"] == 1 and lib.snapshot() == after
    for bad in ["旋钮", ["R6", " r6 "], ["R6", ""]]:
        try:
            intake(lib, dict(standalone, title="虚假跨项目", stage="跨项目验证", projects=bad))
        except ValueError as err:
            assert "独立项目" in str(err)
        else:
            raise AssertionError("单项目不应升级为跨项目验证")
    return "same-time, overlap, visual, method, variant, editorial-update, skip, preserve-review, cross-project-gate"


def test_cases(lib, tmp):
    """Verify the two separate clocks and round-trip the optional studies in a scratch DB."""
    for project, (filename, fps, frames) in pf_case.PLANS.items():
        result = pf_case.search(project)
        assert result["total"] == (36 if project == "impulse-a" else 44)
        for row in result["results"]:
            start = row["timecode"].split("–")[0]
            assert pf_case.frame_at(start, fps) == row["start"]
            assert all(row["start"] <= p["frame"] < row["end"] for p in row["cues"])
        assert pf_case.search(project, frame=frames - 1)["results"][0]["end"] == frames
        try:
            pf_case.search(project, frame=frames)
        except ValueError:
            pass
        else:
            raise AssertionError("出点不能作为显示帧")
        pf_case.write_board(result, tmp / (project + ".html"))
    for q, group in [("装配慢", "board"), ("跑步镜头像卡了一下", "phase"),
                     ("音乐别跟着变快", "toe"), ("三个包", "cargo")]:
        assert list(pf_case.search("impulse-a", q)["studies"]) == ["impulse-a-" + group]
    assert pf_case.search("impulse-a", time="01:15.125")["results"][0]["start"] == 9015
    assert not pf_case.search("impulse-a", frame=1969)["studies"]
    assert pf_case.search("impulse-a", "F1970")["studies"]
    assert pf_case.search("impulse-a", frame=10175)["results"][0]["take"] == "10c"
    assert not pf_case.search("r6-50", "三包")["total"]
    cards = list(pf_case.load_studies(120, 15360).values())
    assert len(cards) == 9
    assert sum(len(x["keyframes"]) for x in cards) == 78
    added = intake(lib, cards)
    assert added["counts"]["added"] == len(cards)
    review(lib, added["items"][0]["id"], "accepted", "隔离库复核测试")
    previous = dump(lib.snapshot())
    assert intake(lib, cards)["counts"]["merged"] == len(cards)
    assert dump(lib.snapshot()) == previous
    hits = search(lib, "样片 多窗", kind="shot")["results"]
    assert hits and all(r["work_id"].startswith("work:BV") for r in hits)
    assert search(lib, "IMPULSE 脚尖特写", kind="beat")["results"][0]["work_id"] == "work:impulse-a"
    return dict(projects=2, studies=len(cards), cues=sum(len(x["keyframes"]) for x in cards))


def run(home=DEFAULT):
    result = dict(tracker=demo_check())
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        with Library(tmp / "test", create=True) as lib:
            migrate(lib)
            result["legacy"] = validate_seed(lib)
            prior = dump(lib.snapshot())
            migrate(lib)
            assert dump(lib.snapshot()) == prior
            result["intake"] = test_intake(lib)
            result["cases"] = test_cases(lib, tmp)
            assert not check(lib)["errors"]
        with Library(home) as original:
            snap = original.snapshot()
            result["check"] = check(original)
            assert not result["check"]["errors"] and result["check"]["integrity"] == "ok"
            for query, target in [
                ("框慢半拍", "method:delayed-tracking"),
                ("白膜", "method:clay-render"),
            ]:
                hits = search(original, query)["results"]
                assert hits[0]["id"] == target and any(
                    h["id"].startswith("shot:BV") and "?t=" in h["play_url"] for h in hits
                )
                first_example = next(h for h in hits if h["kind"] == "shot")
                assert first_example["work_id"].startswith("work:BV")
                assert any(
                    h["id"].startswith("beat:r6")
                    for h in search(original, "R6 " + query, kind="beat")["results"]
                )
                if query == "框慢半拍":
                    assert (
                        hits[0]["params"]["sample_hz"] == 5
                        and hits[0]["params"]["transition_frames"] == 5
                    )
                result[query] = [h["id"] for h in hits[:6]]
            assert all(r["status"] == "failed" for r in search(original, status="failed")["results"])
            still = ROOT / "assets/r6/030.jpg"
            if still.is_file():
                found = search(original, image=still, limit=1)["results"][0]
                assert found["id"] == "beat:r6-30" and found["hash_similarity"] == 1.0
                result["image"] = found["id"]
            else:
                result["image"] = "未提供可选 R6 样图"
            example = original.require("shot:BV1rrpBzEEMh@6")
            assert "F203" in example["data"]["study"]["frames"]
            sample_list = [
                r
                for r in original.rows("shot")
                if r["work_id"].startswith("work:BV") and "legacy" in r["data"]
            ]
            if any(s["data"].get("study") for s in sample_list):
                from pf_store import textpath
                from pf_study import FIELDS, verify

                sheets = [
                    r
                    for r in original.rows("asset")
                    if r["data"].get("sheet") and r["work_id"].startswith("work:BV")
                ]
                for r in sheets:
                    verify(r["data"], textpath(r["image"], original.home))
                reviewed = [
                    r for r in sample_list if all(r["data"].get("study", {}).get(k) for k in FIELDS)
                ]
                assert len(reviewed) == 101
                inspected = [r for r in original.rows() if r["data"].get("inspection")]
                result["sample_evidence"] = dict(
                    complete_studies=len(reviewed),
                    works=len({r["work_id"] for r in reviewed}),
                    sheets=len(sheets),
                    sheet_sources=len({r["work_id"] for r in sheets}),
                    cells=sum(r["data"]["count"] for r in sheets),
                    cues=sum(bool(f.get("cue")) for r in sheets for f in r["data"]["frames"]),
                    reviewed_candidates=len(inspected),
                    accepted=sum(r["status"] == "accepted" for r in inspected),
                    skipped=sum(r["status"] == "skipped" for r in inspected),
                )
            out = tmp / "test.csv"
            result["board_frames"] = storyboard(
                original,
                ["method:clay-render", "beat:r6-09", "shot:BV1rrpBzEEMh@12", "beat:r6-30"],
                out,
                60,
                2,
            )["frames"]
            assert (
                len(board.load_plan(out)) == 4
                and b"\r\r\n" not in out.read_bytes()
                and result["board_frames"] == 480
            )
        with Library(tmp / "recovered", create=True) as restored:
            restored.restore(json.loads(dump(snap)))
            restored.restore(snap)
            assert dump(restored.snapshot()) == dump(snap)
            assert not list(restored.db.execute("pragma foreign_key_check"))
            result["roundtrip_sha256"] = hashlib.sha256(dump(snap).encode()).hexdigest()
            real = Path(home) / "核验/R6自动拆片.json"
            if real.is_file():
                doc = json.loads(real.read_text("utf8"))
                receipt = intake(restored, doc)
                assert receipt["counts"]["merged"] == len(doc["shots"]) and dump(
                    restored.snapshot()
                ) == dump(snap)
                result["idempotent_scan"] = receipt["counts"]
                result["motion"] = search(restored, motion="右移")["results"][0]["id"]
                with (ROOT / "assets/cuts.csv").open(encoding="utf-8-sig") as fp:
                    planned = {int(r["frame"]) for r in csv.DictReader(fp)}
                detected = {round(r["start"] * doc["fps"]) for r in doc["shots"][1:]}
                result["edit_points"] = dict(
                    source_id=doc["source_id"],
                    frames=doc["frame_count"],
                    scan_version=doc.get("algorithm_sha"),
                    shots=len(doc["shots"]),
                    beats=sum(len(r["beats"]) for r in doc["shots"]),
                    exact_frames=sorted(planned & detected),
                    nearest_for_missed={
                        str(f): min(detected, key=lambda x: abs(x - f))
                        for f in sorted(planned - detected)
                    },
                    additional_candidates=sorted(detected - planned),
                )
                assert doc["source_id"] == "sha256:" + restored.require("work:r6-50")["data"]["sha256"]
                result["sheet_cells"] = {
                    a["id"]: a["data"]["verified_cells"]
                    for a in restored.rows("asset")
                    if a["data"].get("sheet")
                }
        data = production_metrics.summarize(
            dict(
                started="2026-01-01T00:00:00Z",
                checked="2026-01-01T00:01:00Z",
                ranges=[["A", 1, 2]],
                accepted=[dict(shot="A", frame=1, sha256="a" * 64)] * 2,
            )
        )
        assert data["duplicate_records"] == 1 and data["unapproved"] == 1 and data["approved"] == 1
        result["metrics_synthetic_test"] = "故意提供重复和缺失帧各 1 个，已检出"
    return result


if __name__ == "__main__":
    import sys

    if not __debug__:
        raise SystemExit("请使用启用断言的 Python 运行核验")
    print(
        json.dumps(run(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT), ensure_ascii=False, indent=2)
    )
