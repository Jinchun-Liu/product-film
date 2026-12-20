"""Compile a frame-based product-film cue sheet as a portable, offline director's board."""
from __future__ import annotations
import argparse, base64, csv, html, json, re, shutil, subprocess, tempfile
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = "section take start end sample focus action camera graphics sound check".split()
GUIDES = [
    ("导演与流程","references/directing.md"), ("创意与参考","references/creative-direction.md"),
    ("美术与图形","references/art-direction.md"), ("结构与装配","references/mechanisms.md"),
    ("运镜与剪辑","references/cinematography.md"), ("材质与特效","references/materials-and-fx.md"),
    ("声音与交付","references/sound-and-master.md"), ("案例与迁移","references/casebook.md"),
    ("分镜与工具","references/toolkit.md")
]

def load_plan(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or set(reader.fieldnames) != set(FIELDS) or len(reader.fieldnames)!=len(FIELDS):
            raise ValueError("CSV 需要这些列 " + ",".join(FIELDS))
        rows = []
        last = 0
        for i,row in enumerate(reader,2):
            if None in row or not all(isinstance(x,str) and x.strip() for x in row.values()):
                raise ValueError(f"第 {i} 行缺少内容或含未转义的英文逗号")
            row = {k:v.strip() for k,v in row.items()}
            for name in ("start","end","sample"):
                if not re.fullmatch("[0-9]+",row[name]):
                    raise ValueError(f"第 {i} 行的 {name} 应填写非负整数帧号")
                row[name] = int(row[name])
            if row["start"] != last:
                kind = "空档" if row["start"]>last else "重叠"
                raise ValueError(f"第 {i} 行有{kind}，期望从第 {last} 帧开始，实际为 {row['start']}")
            if not row["start"]<=row["sample"]<row["end"]:
                raise ValueError(f"第 {i} 行须满足 start ≤ sample < end")
            rows.append(row)
            last=row["end"]
        if not rows:
            raise ValueError("分镜表没有内容")
        return rows

def get_ffmpeg(override):
    if override: return override
    if shutil.which("ffmpeg"): return "ffmpeg"
    try:
        import imageio_ffmpeg
    except ImportError as e:
        raise ValueError("抽帧需要 FFmpeg，请通过 --ffmpeg 指定本机可执行文件") from e
    return imageio_ffmpeg.get_ffmpeg_exe()

def extract(movie,rows,out,ffmpeg):
    # Font, crop, and timing belong to the master. Sample by decoded frame index.
    if not movie.is_file(): raise ValueError(f"找不到本地视频 {movie}")
    frames = "+".join("eq(n\\,%d)" % r["sample"] for r in rows)
    filters="select="+frames+",scale=960:-2:flags=lanczos,setsar=1"
    cmd=[get_ffmpeg(ffmpeg),"-nostdin","-v","error","-xerror","-protocol_whitelist","file","-i",str(movie.resolve()),
         "-map","0:V:0","-an","-sn","-vf",filters,"-fps_mode","vfr","-frames:v",str(len(rows)),
         "-q:v","3","-start_number","1",str(out/"%03d.jpg")]
    subprocess.run(cmd,check=True)
    if len(list(out.glob("*.jpg"))) != len(rows):
        raise ValueError("未抽到所有分镜，请核对片长和帧号")

def inline(s):
    # Allow only local guide jumps and explicit HTTPS references.
    text=html.escape(s)
    def link(m):
        label,url=m.groups()
        if url.startswith("https://"):
            return '<a target="_blank" rel="noopener noreferrer" href="'+url+'">'+label+'</a>'
        if url=="#references" or url.split("/")[-1]=="clips.json":
            return '<a href="#references">'+label+'</a>'
        for i,(_,rel) in enumerate(GUIDES):
            if url.split("#")[0].split("/")[-1]==rel.split("/")[-1]:
                return f'<a href="#guide-{i}">{label}</a>'
        return label
    text=re.sub(r'\[([^\]]+)\]\(([^)]+)\)',link,text)
    text=re.sub(r'\*\*(.+?)\*\*',r'<strong>\1</strong>',text)
    return re.sub(r'`([^`]+)`',r'<code>\1</code>',text)

def article(source):
    source=re.sub(r"\A---\r?\n.*?\n---\r?\n","",source,flags=re.S)
    source=re.sub(r"<!--.*?-->","",source,flags=re.S)
    parts=[];table=False;code=False
    for s in source.splitlines():
        if s.startswith("```"):
            parts.append("</code></pre>" if code else "<pre><code>")
            code=not code
            continue
        if code:
            parts.append(html.escape(s)+"\n")
            continue
        s=s.strip()
        if not s.startswith("|") and table:
            parts.append("</table></div>");table=False
        if s.startswith("|"):
            if re.fullmatch(r"[|\-: ]+",s):continue
            tag="td" if table else "th"
            if not table:
                parts.append('<div class="scroll"><table>');table=True
            parts.append("<tr>"+"".join(f"<{tag}>{inline(v.strip())}</{tag}>" for v in s.strip("|").split("|"))+"</tr>")
        elif s.startswith("#"):
            n=min(4,len(s)-len(s.lstrip("#")))
            parts.append(f"<h{n}>"+inline(s[n:].strip())+f"</h{n}>")
        elif s:
            if s.startswith("- "):s="• "+s[2:]
            parts.append("<p>"+inline(s)+"</p>")
    if table:parts.append("</table></div>")
    if code:parts.append("</code></pre>")
    return "".join(parts)

def image_url(path):
    return "data:image/jpeg;base64,"+base64.b64encode(path.read_bytes()).decode("ascii")

def load_cuts():
    source=ROOT/"assets"
    with (source/"cuts.csv").open(encoding="utf-8-sig",newline="") as f:
        cues=[]
        for i,r in enumerate(csv.DictReader(f)):
            offsets=[int(r["before"]),0,int(r["after"])]
            cues.append(dict(frame=int(r["frame"]),focus=r["focus"],offsets=offsets,
                        imgs=[image_url(p) if p.is_file() else "" for j in (1,2,3)
                              for p in [source/"cuts"/f"{3*i+j:03d}.jpg"]]))
    return cues

def compile_board(a):
    rows=load_plan(a.plan)
    if not re.fullmatch(r"[1-9][0-9]*:[1-9][0-9]*",a.aspect):
        raise ValueError("--aspect 应为正整数宽高比，如 16:9 或 9:16")
    rate=Fraction(a.fps)
    if rate<=0:raise ValueError("fps 必须为正数")
    last=rows[-1]["end"]
    if a.frames is not None and last!=a.frames:raise ValueError(f"分镜共 {last} 帧，期望 {a.frames} 帧")
    if a.out.suffix.lower()!=".html" or a.out.exists():
        raise ValueError("--out 请指定一个尚未使用的 .html 文件名")
    if a.save_stills and (not a.movie or a.save_stills.exists()):
        raise ValueError("--save-stills 需要 --movie 以及一个未使用的目录名")
    data=dict(aspect=a.aspect,title=a.title or a.plan.stem, fps=float(rate), frames=last, rows=rows, docs=[])
    if a.handbook:
        catalog=ROOT/"references"/"clips.json"
        if catalog.is_file():
            data["catalog"]=json.loads(catalog.read_text("utf-8-sig"))
            if not isinstance(data["catalog"],list):
                raise ValueError("clips.json 顶层应为参考片数组")
        data["docs"]=[(t,article((ROOT/path).read_text("utf-8-sig"))) for t,path in GUIDES]
    with tempfile.TemporaryDirectory() as tmp:
        source=a.stills
        if a.movie:
            source=Path(tmp)
            extract(a.movie,rows,source,a.ffmpeg)
        if source:
            for i,row in enumerate(rows,1):
                pick=source/f"{i:03d}.jpg"
                if not pick.is_file(): raise ValueError(f"缺少样帧 {pick}")
                row["src"]=image_url(pick)
        if a.save_stills:shutil.copytree(source,a.save_stills)
    if a.handbook:
        data["cuts"]=load_cuts()
        data["case"]=bool(rate==60 and last==5520 and "src" in rows[0] and
                         load_plan(ROOT/"assets"/"r6.csv")==[{k:r[k] for k in FIELDS} for r in rows])
    page=(ROOT/"assets"/"board.html").read_text("utf-8-sig")
    payload=json.dumps(data,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:f.write(page.replace("/*DATA*/null",payload,1))
    print(f"{len(rows)} 个动作段，{last} 帧，{last/float(rate):.3f} 秒。已写入 {a.out}")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan",type=Path)
    p.add_argument("--fps",required=True,help="e.g. 60 or 30000/1001")
    p.add_argument("--frames",type=int)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--title")
    p.add_argument("--aspect",default="16:9",help="Storyboard aspect ratio, e.g. 9:16")
    p.add_argument("--handbook",action="store_true",help="包含制作手册、转场拆帧和参考片库")
    group=p.add_mutually_exclusive_group()
    group.add_argument("--movie",type=Path)
    group.add_argument("--stills",type=Path)
    p.add_argument("--save-stills",type=Path)
    p.add_argument("--ffmpeg")
    try:compile_board(p.parse_args())
    except (OSError,ValueError,csv.Error,ZeroDivisionError,subprocess.CalledProcessError) as e:
        p.exit(2,f"分镜构建失败，{e}\n")
if __name__=="__main__":main()

