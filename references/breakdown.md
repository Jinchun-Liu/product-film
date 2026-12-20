# 收录一条动作

执行[入库规范](library-intake.md)。先确定要解决的制作问题，再选择原片中的最小有效范围。不要因格式完整就把教程参数、推断或自动检测当成已验证结论。

## 从原片取得候选

```powershell
python -B -X utf8 scripts/library.py scan "素材/原片.mp4" --start 21 --end 24.5 --out scan.json
python -B -X utf8 scripts/library.py inbox "素材收件箱" --out queue.json
python -B -X utf8 scripts/library.py ingest queue.json --scan --dry-run
python -B -X utf8 scripts/library.py ingest scan.json --dry-run
```

收件箱命令只读指定目录下的“正常素材”文件夹，枚举本地视频，筛选后再入库。对未拆解的本地文件清单用 `--scan`。已经拆好的清单保留原始字段，直接补充审核描述。时间用原视频的秒数，序号从 0 开始，区间含入点不含出点。镜头边界按图像变化估算，连续运镜中的焦点接力按动作峰值检查。自动颜色、屏幕运动和重复帧候选独立于导演判断。低纹理、闪白和快速推近需回看。急促的反相跨切点可能只有一个完整效果。

## 补充审核

一个 UTF-8 JSON 文件可含一个对象或对象数组。下例是字段示范，入库前替换成真实来源和观察。外部链接用 url，原件用 path，保留作者或项目标识和版本。时间段可以直接放在 shots，也可以放于 sections 数组里的各段落，段落含 title、start、end、shots。动作、关键帧、画面层分别为 beats、keyframes、layers。

```json
{
  "title": "旋钮反馈",
  "path": "素材/旋钮.mp4",
  "source_id": "controller-dial",
  "version": "v2",
  "kind": "原创",
  "facets": {"product":["控制器"],"style":["暗场"],"purpose":["动作反馈"],"cost":["低"],"software":["Blender"]},
  "shots": [{
    "title":"转向时框稍后追上","start":1.2,"end":2.9,
    "aliases":["框慢半拍"],"tags":["追踪","微距"],
    "purpose":"看清旋钮急停","observation":"旋钮已停，框仍在追赶，连线末端贴到框心",
    "method":"低频延迟跟踪","reason":"不同步的位移使回弹可见",
    "conditions":"目标持续可定位，偏移不越过相邻旋钮",
    "reuse":"用编码器角度驱动框心，检查反转瞬间",
    "delta":"增加相邻双旋钮误认边界",
    "beats":[{"start":1.2,"end":2.9,"title":"反转与收束"}],
    "keyframes":[{"time":2.4,"role":"停止"}],
    "layers":[{"title":"识别层","summary":"投影、采样、缓动、框心连线"}]
  }]
}
```

审核四项是来源、可观察性、复用价值、知识增量。只想收藏可设置 bookmark，缺证据进入 review，明确无价值时设置 skip 并说明 reason。失败记录用 failure、problem、evidence、correction。未核实入点、理由或技法差异时不要编造内容填满字段。检测器的三帧指纹只用于筛查。相同来源同时段合并用途、别名和链接。不同片的相似三帧或高度重叠时段先列冲突。查明同一内容后用 duplicate 关联已审核代表项。变体用 variant 关联同技法的旧例，并记录 difference。不同配音有独立价值时，写出声音变化及适用节奏。

```powershell
python -B -X utf8 scripts/library.py ingest reviewed.json
python -B -X utf8 scripts/library.py find --status review --kind shot
python -B -X utf8 scripts/library.py show "条目ID"
python -B -X utf8 scripts/library.py review "条目ID" accepted --evidence "逐格检查了起点、停顿与换向" --detail detail.json
python -B -X utf8 scripts/library.py review "候选ID" duplicate --other "代表ID" --evidence "已逐一核对画面与音轨"
python -B -X utf8 scripts/library.py browse
```

detail.json 是镜头内的审核字段对象。用户认可需 approval 原话或记录位置；跨项目验证需 projects 数组中的两个不同项目及实验证据。已观察、已分析、已复现、已应用、用户认可、跨项目验证可用 `--stage` 指定。身份、审核意见、作品版本和证据状态分开维护。先用 `--dry-run` 查看决定，统计按输入条目计，changes 给出含子项与关系的实际写入量。

## 短动作逐帧取证

```powershell
python -B -X utf8 scripts/library.py sheet transition:r6-1296 --start 1292/60 --end 1300/60 --columns 4 --why "确认转机位发生在负片中间还是恢复常色后"
```

只有本地原片、通过审核的动作和确有必要的时序问题才使用接触表。以显示 PTS 逐格回读，记录全局帧号、区间编号、重复与闪光候选。保留全部黑白闪和重复帧。R6 示例 8 格，F1293–1298 反相，F1296 切机位。已有图直接复用。超出单图可读性预算、时间不明或原件不可用时保留文字和待复核原因。不要用连续多张图代替整部视频。

## 已有条目复看后更新

先保留库的元数据快照。用 `library.py decisions 审片.json` 处理自动候选，用 `library.py study 复看.json` 给已有镜头挂接逐帧证据。第一次先在复制出的临时库试导入，把同一份再导入一次，确认记录摘要、格数、关联与图片数均不变，再用于正式库。运行 `check`，最后执行 `browse` 刷新静态页。

- decisions 读数组。每条列 id、kind、source（作品 ID）、source_sha256、frames（实看原片帧号）、observation、reason、links（已存在的关联 ID）和 status。保留查重与定位依据用 skipped。进入检索用 accepted，同时补 title、method、purpose、delta、reuse、conditions 和可选 params。已人工复核的旧 ID 不允许被新批次直接覆盖。
- study 读格式为 `reviewed-shots/1` 的对象。works 按作品 ID 索引，列 url、sha256、version、scope、duration、frame_count，另存所见分 P、CID、分辨率和时基。shots 按既有镜头 ID 索引，含 study 和 anchors。study 逐条写 art、camera、rhythm、fx、steps、check、frames，区分观察、复现建议与依据。anchors 记录半开原帧区间 range、实看帧号 anchors、三帧索引 indices 与 hashes。links 以源 ID、关系和目标 ID 三元组提供。
- 可选 sheet 采用 pf_sheet 制作时的完整回执，另附同目录 WebP 文件名 filename、shot、source_sha256、reason 和每格的动作短句 cue。审核起点、终点、帧序和每格摘要后只登记一次。核对过的公开播放器版本可以内存解码，原片、临时签名 URL、浏览器凭据和散帧不进库。只拿到低频预览的项目保留文本。检查临时文件归属后清理。
- 重新读取已审核的相同输入要保留人工决定。出现来源版本变化、跨镜头覆盖、同区间不同图或复核意见冲突时，先对照证据再新建版本。

## 沉淀制作经验

独立资产、技法、组件、验证、失败案例可独立输入。使用 `record: true`，kind 取 asset、method、component、validation、failure 等。提供 title、source、version、summary、evidence，选填稳定 source_id、stage、tags、domains、aliases、facets、params、links 和 parent。links 为库内已有 ID 数组。失败案例另写 problem、correction。举例时以可运行组件的这次测试为依据，未来不同版本分开留存。

```json
{"record":true,"kind":"validation","title":"框心连线同步","version":"1","source":"scripts/track_boxes.py","stage":"已复现","summary":"合成双链的线段端点随延迟框心移动","evidence":"assets/track-demo.json，120 帧、2400 个端点","params":{"fps":60,"sample_hz":5,"transition_frames":5},"links":["component:track_boxes","method:delayed-tracking"]}
```

记录时同时写适用范围和未通过条件。可参照[内置复盘清单](../assets/impulse-studies.json)。日常用 `library.py case impulse-a` 只读查询。明确委托入库时，先用 `python -B -X utf8 scripts/library.py ingest assets/impulse-studies.json --dry-run` 检查父作品和关联 ID。核对同一来源、时段、技法和版本，按需只取有新增价值的记录，在隔离库复验幂等与人工修订保护，再按正常流程入库。反查路径优先用 `show ID --history`，复用前核对资产是否仍在、组件版本是否相同以及证据适用于什么。
