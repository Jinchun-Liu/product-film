"""Low-frequency screen-space box motion. New, independent example from the R6 notes.

Input: {"fps":60,"size":[960,540],"links":[["A","B"]],
        "frames":[{"boxes":[{"id":"A","x":80,"y":90,"w":42,"h":50}]}]}
One entry per output frame in display order from zero. Use projected *box* bounds
in pixels, origin top left. Keep sending an occluded target to keep it visible.
Absence breaks the track immediately. The next observation starts a fresh track.
This component takes measured or animated boxes, not video pixels or a detector.
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import json
import math
from pathlib import Path

VERSION = "track-boxes/1"


def rate(value):
    try:
        v = Fraction(str(value))
    except ZeroDivisionError as exc:
        raise ValueError("帧率分母不能为零") from exc
    if not 0 < v <= 10000:
        raise ValueError("帧率与采样率须为 0 至 10000 之间的正数")
    return v


def parse(data):
    if not isinstance(data, dict):
        raise ValueError("顶层须为对象")
    fps = rate(data["fps"])
    size = data["size"]
    if not isinstance(size, list) or len(size) != 2 or not all(type(n) is int and n > 0 for n in size):
        raise ValueError("size 需为 [画面宽,画面高] 正整数")
    frames = data["frames"]
    if not isinstance(frames, list) or not frames:
        raise ValueError("frames 需要包含至少一帧")
    samples, ids = [], set()
    for i, frame in enumerate(frames):
        if not isinstance(frame, dict) or frame.get("frame", i) != i or not isinstance(frame.get("boxes"), list):
            raise ValueError(f"第 {i} 帧需要连续帧号和 boxes 数组")
        boxes = {}
        for b in frame["boxes"]:
            name = b["id"]
            if not isinstance(name, str) or not name.strip() or name in boxes:
                raise ValueError(f"第 {i} 帧 ID 必须是非空、不重复的字符串")
            x, y, w, h = (b[k] for k in ("x", "y", "w", "h"))
            if not all(type(n) in (int, float) and math.isfinite(n) for n in (x, y, w, h)) or w <= 0 or h <= 0:
                raise ValueError(f"第 {i} 帧 {name} 的 xywh 无效")
            boxes[name] = (x + w / 2, y + h / 2, w, h)
            ids.add(name)
        samples.append(boxes)
    edges = data.get("links", [])
    if not isinstance(edges, list) or not all(
        isinstance(e, list) and len(e) == 2 and e[0] != e[1] and
        all(isinstance(v, str) and v in ids for v in e) for e in edges
    ):
        raise ValueError("links 每条边须引用两个不同且出现过的 ID")
    return fps, samples, edges


def track(data, *, hz=5, ease=None, lag_limit=.31):
    """Sample on an exact clock. Arrive at the latest sample on easing frame N.

    The centre clamp is evaluated every frame. Set lag_limit=0 for an unclamped
    centre sample-and-hold comparison. Width and height stay within ±7%.
    """
    fps, samples, edges = parse(data)
    hz = rate(hz)
    step = hz / fps
    if step > 1 or not math.isfinite(lag_limit) or lag_limit < 0:
        raise ValueError("采样不能快于片源，偏差系数须为非负有限数")
    period = int(fps // hz)
    if ease is None:
        ease = max(1, min(period, int(fps / 12 + Fraction(1, 2))))
    if type(ease) is not int or not 1 <= ease <= period:
        raise ValueError(f"缓动帧数须在 1 至 {period} 之间")
    output = dict(component=VERSION, fps=float(fps), rate=str(fps), size=data["size"],
                  hz=float(hz), ease=ease, lag_limit=lag_limit, frames=[])
    states = {}
    phase = -1
    for i, current in enumerate(samples):
        tick = i * step.numerator // step.denominator
        sampled = tick != phase
        if sampled:
            phase, last = tick, i
        states = {k: v for k, v in states.items() if k in current}
        u = min(1, (i - last + 1) / ease)
        smooth = u * u * (3 - 2 * u)
        boxes, centres = [], {}
        for key, truth in current.items():
            if key not in states:
                states[key] = (truth, truth)
            elif sampled:
                states[key] = (states[key][1], truth)
            old, new = states[key]
            cx, cy, w, h = (a + (b - a) * smooth for a, b in zip(old, new))
            tx, ty, tw, th = truth
            w, h = (min(1.07 * v, max(.93 * v, val)) for val, v in ((w, tw), (h, th)))
            dist = math.hypot(cx - tx, cy - ty)
            # Use the smaller of current and displayed half-sides for the cap.
            limit = lag_limit * min(w, h, tw, th) / 2
            if limit and dist > limit:
                cx, cy = tx + (cx - tx) * limit / dist, ty + (cy - ty) * limit / dist
            centres[key] = (cx, cy)
            boxes.append(dict(id=key, x=cx-w/2, y=cy-h/2, w=w, h=h))
        lines = []
        for a, b in edges:
            if a in centres and b in centres:
                (x1, y1), (x2, y2) = centres[a], centres[b]
                lines.append(dict(source=a, target=b, x1=x1, y1=y1, x2=x2, y2=y2))
        output["frames"].append(dict(frame=i, sampled=sampled, sample_frame=last,
                                     boxes=boxes, links=lines))
    return output


def preview(data, out):
    payload = json.dumps([data["frames"], out], ensure_ascii=False, separators=(",", ":"),
                         allow_nan=False).replace("<", "\\u003c")
    return PAGE.replace("__PAYLOAD__", payload)


PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>低频延迟跟踪 · 动效预览</title>
<style>
*{box-sizing:border-box}body{margin:auto;background:#080e10;color:#dcf4f0;max-width:1130px;padding:3vh 4vw;font:14px/1.5 system-ui,sans-serif}
header,footer,nav,.row{display:flex;align-items:center;gap:18px;flex-wrap:wrap;justify-content:space-between}
b,output,small{font:13px/1.5 ui-monospace,Consolas,monospace;letter-spacing:.03em;color:#77efe0}
h1{margin:.4rem 0;font-size:clamp(22px,3vw,32px);font-weight:620;letter-spacing:.04em}
svg{display:block;background:#010303;max-height:64vh;width:100%;margin:18px auto;border:1px solid #273f41}
button{background:#1c3132;border:1px solid #335151;padding:9px 12px;color:#d6fffb;border-radius:4px;cursor:pointer}
button:hover,button:focus-visible{border-color:#61ead1}#toggle{background:#73eddc;color:#0a2520}
input{accent-color:#62e7ce}input[type=range]{flex:1;min-width:100px}
footer{margin-top:14px;color:#9cb8ba}small{color:#87a3a5}#t{color:#ffc570}
</style></head><body>
<header><div><b>MOTION STUDY　/　01</b><h1>低频延迟跟踪</h1></div><output id="config"></output></header>
<svg id="stage" xmlns="http://www.w3.org/2000/svg" aria-label="原始目标和延迟追踪框">
<defs><radialGradient id="hot"><stop stop-color="#fff8c9"/><stop offset=".14" stop-color="#ffd068"/>
<stop offset=".36" stop-color="#fa652d" stop-opacity=".86"/><stop offset=".66" stop-color="#ce1846" stop-opacity=".33"/>
<stop offset="1" stop-color="#4821ac" stop-opacity="0"/></radialGradient></defs>
<g id="dots"></g><g id="lines" stroke="#7de3e1" fill="none"></g><g id="labels"></g></svg>
<nav><div><button id="prev" aria-label="上一帧">−1</button> <button id="toggle">暂停</button>
<button id="next" aria-label="下一帧">+1</button></div>
<input type="range" id="seek" min="0" value="0" aria-label="逐帧查看"><output id="index"></output></nav>
<footer><div class="row"><label><input id="truth" type="checkbox" checked> 原始目标</label>
<label><input id="visible" type="checkbox" checked> 延迟框和连线</label>
<label>速度 <select id="speed"><option value="0.25" selected>¼</option><option value=".5">½</option><option>1</option></select></label></div>
<output id="t"></output></footer>
<p><small>新编示例组件　/　橙色为输入框心。青色框逐次采样，中心偏差达到限幅后随目标移动。</small></p>
<script>
const [src,track]=__PAYLOAD__,{frames,fps,size,hz,ease,lag_limit}=track,N=frames.length,
$=n=>document.getElementById(n),k=Math.max(...size)/960;
$('stage').setAttribute('viewBox','0 0 '+size.join(' '));
$('config').textContent=fps.toFixed(2)+' FPS　/　'+hz+' Hz　/　缓动 '+ease+' 帧　/　'+(lag_limit?(lag_limit*100).toFixed(1)+'% 限幅':'不限幅');
$('seek').max=N-1;
let i=0,playing=!matchMedia('(prefers-reduced-motion: reduce)').matches,clock=null;
function shape(layer,tag,attrs,text){
 const a=document.createElementNS('http://www.w3.org/2000/svg',tag);
 Object.entries(attrs).forEach(([key,v])=>a.setAttribute(key,v));
 if(text!==undefined)a.textContent=text;
 $(layer).append(a);
}
function show(frame){
 i=(frame+N)%N;const f=frames[i];
 ['dots','lines','labels'].forEach(g=>$(g).replaceChildren());
 if($('truth').checked)for(const b of src[i].boxes){
 const cx=b.x+b.w/2,cy=b.y+b.h/2;
 shape('dots','ellipse',{cx,cy,rx:b.w*.55,ry:b.h*.55,fill:'url(#hot)'});
 shape('dots','circle',{cx,cy,r:k*2.1,fill:'#fff'});
 }
 if($('visible').checked){
 for(const line of f.links){const {x1,y1,x2,y2}=line;
 shape('lines','line',{x1,y1,x2,y2,'stroke-width':k*1.2,'stroke-dasharray':[k*4,k*4].join(' ')})}
 for(const b of f.boxes){const {x,y,w,h,id}=b,cx=x+w/2,cy=y+h/2,q=4*k;
 shape('labels','rect',{x,y,width:w,height:h,stroke:'#40ffe2','stroke-width':k*(f.sampled?2.8:1.8),fill:'none'});
 shape('labels','path',{d:'M'+(cx-q)+' '+(cy-q)+'l'+(q*2)+' '+(q*2)+'m0 '+(-2*q)+'l'+(-2*q)+' '+(2*q),stroke:'#b8fffb','stroke-width':k*1.3});
 shape('labels','text',{x,y:y-5*k,fill:'#6ff1e4','font-family':'monospace','font-size':k*11},id);
 }}
 $('seek').value=i;$('index').textContent='F '+i+' / '+(N-1);
 $('t').textContent='采样帧 '+f.sample_frame+'　'+(f.sampled?'采样':i-f.sample_frame<ease&&f.sample_frame?'追赶':'保持');
}
function play(on){playing=on;clock=null;$('toggle').textContent=playing?'暂停':'播放'}
function step(n){play(false);show(n)}
$('toggle').onclick=()=>play(!playing);
$('seek').oninput=()=>step(+$('seek').value);
$('prev').onclick=()=>step(i-1);$('next').onclick=()=>step(i+1);
$('truth').onchange=$('visible').onchange=()=>show(i);
$('speed').onchange=()=>{clock=null};
function animate(ms){if(playing){if(clock===null)clock=ms;
 const period=1000/fps/+$('speed').value,delta=Math.floor((ms-clock)/period);
 if(delta>0){show(i+delta);clock+=delta*period}}requestAnimationFrame(animate)}
play(playing);show(0);requestAnimationFrame(animate);
</script></body></html>"""


def main():
    p = argparse.ArgumentParser(description="从逐帧屏幕框计算低频跟踪图层与中心连线")
    p.add_argument("source", type=Path, help="轨迹 JSON。位置为左上角像素，输入须含每帧的 boxes")
    p.add_argument("--out", type=Path, help="输出逐帧框和连线 JSON")
    p.add_argument("--preview", type=Path, help="生成离线 HTML 帧查看器")
    p.add_argument("--hz", type=rate, default=5, help="采样频率，默认 5 Hz")
    p.add_argument("--ease", type=int, help="追赶帧数，默认按 60 fps 时 5 帧等时换算")
    p.add_argument("--lag-limit", type=float, default=.31, help="中心最大落后距离占较短半边的比例，0 取消中心限幅")
    a = p.parse_args()
    try:
        outputs = [f.resolve() for f in (a.out, a.preview) if f]
        if not outputs or len(set(outputs)) != len(outputs):
            raise ValueError("至少指定一个输出，输出路径须各自独立")
        for f in outputs:
            if f.exists() or f == a.source.resolve():
                raise ValueError(f"输出已存在，请换用新路径 {f}")
        data = json.loads(a.source.read_text("utf-8-sig"))
        result = track(data, hz=a.hz, ease=a.ease, lag_limit=a.lag_limit)
        for target in (a.out, a.preview):
            if target:
                text = preview(data, result) if target == a.preview else json.dumps(
                    result, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("x", encoding="utf-8") as f:
                    f.write(text)
        print(json.dumps(dict(component=VERSION, frames=len(data["frames"]),
                              samples=sum(f["sampled"] for f in result["frames"]),
                              fps=result["fps"], hz=result["hz"], ease=result["ease"],
                              lag_limit=result["lag_limit"]), ensure_ascii=False))
    except (ValueError, OSError, TypeError, OverflowError, ZeroDivisionError, KeyError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
