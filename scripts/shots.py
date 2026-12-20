"""Search time-coded video references by effect, wording, source or duration."""
from __future__ import annotations
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

LIBRARY = Path(__file__).resolve().parents[1] / "references" / "clips.json"

def stamp(t):
    return f"{t // 60:02d}:{t % 60:02d}"

def clips():
    for film in json.loads(LIBRARY.read_text("utf-8-sig")):
        for c in film["clips"]:
            yield film,c

def find_matches(a):
    terms = [s.casefold() for item in a.words for s in item.split()]
    found=[]
    for film,c in clips():
        bv=film["bv"]
        if a.bv and bv.casefold()!=a.bv.casefold():
            continue
        if a.tag and not set(a.tag).issubset(c["tags"]):
            continue
        if a.max_seconds and c["end"]-c["start"]>a.max_seconds:
            continue
        tags=[x.casefold() for x in c["tags"]+c.get("keywords",[])]
        head=c["focus"].casefold()
        fields=[c[k] for k in ("art","camera","fx","use","evidence")]
        body=" ".join([head,*tags,*fields,stamp(c["start"]),stamp(c["end"])]).casefold()
        text=" ".join([body,bv,film["title"],film["author"],film["role"]]).casefold()
        if not all(term in text for term in terms):
            continue
        score=sum(5*(t in tags)+3*(t in head)+(t in body) for t in terms)
        item=dict(bv=bv,title=film['title'],author=film['author'],**c,
                  url=f"https://www.bilibili.com/video/{bv}/?t={c['start']}")
        found.append((score,item))
    return [row for _,row in sorted(found,key=lambda x:-x[0])]

def positive(value):
    n=int(value)
    if n<=0:
        raise argparse.ArgumentTypeError("需为正整数")
    return n

def main():
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if "--library" in sys.argv[1:]:
        import library
        return library.main(["find",*[v for v in sys.argv[1:] if v!="--library"]])
    p=argparse.ArgumentParser(description="检索参考片库，多个关键词或标签需同时匹配。追加 --library 可按 library.py find 的参数跨项目检索。")
    p.add_argument("words",nargs="*",help="关键词、片名、时间码或 BV 号")
    p.add_argument("--bv",help="只看指定影片")
    p.add_argument("--tag",action="append",help="精确效果标签，可重复")
    p.add_argument("--tags",action="store_true",help="列出标签与片段数")
    p.add_argument("--max-seconds",type=positive,help="最长回看秒数")
    p.add_argument("--limit",type=positive,help="最多返回的片段数")
    p.add_argument("--json",action="store_true",help="按 JSON 输出")
    p.add_argument("--brief",action="store_true",help="仅输出链接与标题")
    a=p.parse_args()
    if a.tags:
        counts=Counter(t for f,c in clips() for t in c["tags"])
        print(json.dumps(counts,ensure_ascii=False) if a.json else "   ".join(f"{t} ×{n}" for t,n in counts.most_common()))
        return
    hits=find_matches(a)
    selected=hits[:a.limit]
    if a.json:
        print(json.dumps(selected,ensure_ascii=False,indent=2))
        return
    print(f"匹配 {len(hits)} 段，显示 {len(selected)} 段。")
    for r in selected:
        name=re.sub(r"[\[\]\r\n]","",r["title"])
        print(f"\n[{name} · {stamp(r['start'])}–{stamp(r['end'])}]({r['url']})  {r['focus']}")
        if not a.brief:
            for k,label in (("art","美术"),("camera","运镜"),("fx","特效"),("use","迁移"),("evidence","复查")):
                print(f"- **{label}**　{r[k]}")

if __name__=="__main__":
    sys.exit(main())
