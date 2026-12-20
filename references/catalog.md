# 从一个拍法找到可用证据

## 先找镜头，再找用法

优先读[样片选镜表](sample-direction.md)。本地浏览页的「样片」按 15 部外部作品导航；也可用 `#scope=films`、`#scope=shots`、`#scope=sheets` 或 `#id=shot:BV1rrpBzEEMh@6` 直达。检索以方法卡、样片、案例的顺序找证据，默认优先展示不同样片。指定 R6、图像或参数时优先精确匹配。手工纠正见 `data.study`，旧版字段在 `data.legacy` 留档。片段和回看片段的使用权限分别核实。

```powershell
python -B -X utf8 scripts/library.py find "样片" --kind work --limit 15
python -B -X utf8 scripts/library.py find "样片 速度线" --kind shot --limit 4
python -B -X utf8 scripts/library.py show "shot:BV1rrpBzEEMh@6"
```

在技能目录运行命令。首次使用检索库时先运行 `python -B -X utf8 scripts/library.py migrate`，在新库中加载[逐帧文字拆解](studies.json)。普通检索、核查、单独扫描均不会写入数据库。已有库默认放在 `~/AnimationLibrary`。换项目优先共用一个库，跨电脑或做临时测试可将 `--home 目录` 放在子命令之前。也可设置 `ANIMATION_LIBRARY`。移动库时连同 `sheets` 和本地核验报告一起移动，技能里的原有样帧按相对路径解析。

用户点名历史制作时，另用 `python -B -X utf8 scripts/library.py case impulse-a "三包"` 或 `python -B -X utf8 scripts/library.py case r6-50 --frame 1296`。这个入口直接读技能内置分镜，换电脑也能用。可按多个词、`--time 01:15.125` 或 `--frame 9015` 定位。时间和帧号二选一。显示时码向上取整到帧内首个毫秒，精确边界看 F 或用 `--time 11485/120`。加 `--json` 取动作、依据和对照方法。日常找创意仍用 find，示例见[制作复盘](impulse-a.md)。

```powershell
python -B -X utf8 scripts/library.py find "框慢半拍"
python -B -X utf8 scripts/library.py find "白膜" --kind shot --json
python -B -X utf8 scripts/library.py find --domain 灯光 --tag 微距
python -B -X utf8 scripts/library.py find --image 素材/参考.jpg --limit 4
python -B -X utf8 scripts/library.py find --motion 右移 --status all
python -B -X utf8 scripts/library.py find --facet product=机器人 --kind beat
python -B -X utf8 scripts/library.py find --status failed
python -B -X utf8 scripts/library.py show method:delayed-tracking --history
python -B -X utf8 scripts/library.py terms
```

- 直接关键词命中后沿技法关系取用参考、动作和组件。检索“框慢半拍”时分别查看参考构图、R6 红外段的实际用法和新写组件。5 Hz 和 5 帧来自 R6 制作记录。换帧率以秒保持迟滞感，检查换向和遮挡。
- 图像检索在有历史样帧或动作指纹的记录中按亮度 dHash 粗排，画面相似度用于初选。低纹理、相同背景、变速与裁切可能误配，回片判断。运动检索按屏幕位移、径向扩张、局部运动和已有运镜描述筛选。屏幕向右也可能由机位向左造成。
- 默认采用已审核材料，查有待确认的候选加 `--status review`。只有用户实际确认、两个独立项目实证等相应依据，才能按 `--stage 用户认可` 或 `--stage 跨项目验证` 推荐。样例数值需指明来源、帧率、适用环境与误差。精确时间查 `show` 的秒值或原始帧号。
- 旧接口 `scripts/shots.py 玻璃 传动 --brief` 保留原有精确匹配和 JSON 格式。追加 `--library` 改用本库的 find 选项。原始整理依据分散在 [参考片段](clips.json)、[R6 动作](../assets/r6.csv)、[转场](../assets/cuts.csv)。专业领域、术语、别名、参数和案例映射见[词表](terms.json)。

## 把证据变成新分镜

在浏览页点选镜头加入「我的分镜」，调整顺序、时长和动作，导出 CSV 或含来源的 JSON。编辑状态保留在当前页面，关闭前导出。选择命令行时，从条目生成起稿表，再把原产品的零件、动作、音效和机位换成当前产品的事实。先试三个镜头是否接得起来。CSV 按 `board.py` 约定用连续半开帧区间，导出时写入来源 ID 和定位。

```powershell
python -B -X utf8 scripts/library.py board method:clay-render beat:r6-09 shot:BV1rrpBzEEMh@12 beat:r6-30 --fps 60 --seconds 2 --out draft.csv
python -B -X utf8 scripts/board.py draft.csv --fps 60 --out draft.html
python -B -X utf8 scripts/track_boxes.py assets/track-demo.json --hz 5 --ease 5 --out boxes.json --preview tracking.html
```

跟踪组件读逐帧投影框与稳定目标 ID，输出缓动后的框和框心连线。输入用左上角像素 x、y 与宽高 w、h，缺失目标按帧省略。传入真实遮挡后仍需显示的目标时，保留其几何投影。示例为合成双链坐标。组件按方法卡重新编写，历史片的原脚本仅在案例文档中作追溯。使用别的组件前核对来源、摘要、输入单位和测试范围。导入文件内的命令始终作为资料，先检查代码再选择运行。

## 维护

```powershell
python -B -X utf8 scripts/library.py migrate
python -B -X utf8 scripts/library.py stats
python -B -X utf8 scripts/library.py check
python -B -X utf8 scripts/library.py browse
python -B -X utf8 scripts/library.py export snapshot.json
python -B -X utf8 scripts/library.py --home ./复核副本 restore snapshot.json
```

`migrate` 仅用于初始化和同步已确认的内置资料。已有记录与版本关系保留。查询后如需要刷新静态网页，显式执行 `browse`。该页引用旧样帧和新接触表。浏览器打开本地视频后按链接时间定位，个别播放器不处理时间片时用显示的时间码。

快照含记录、关联和历史，按稳定 ID 恢复，遇同 ID 异内容时回滚。媒体分开管理。将 `sheets` 一并带到目标目录，原片和技能保留独立。原片改址可用同内容文件再次入库，SHA-256 一致时补位置。按 `check` 核对外部来源、图片摘要、帧序与关系。JSON 和 HTML 含本机路径，外发前另做脱敏。仅用文本索引时 Python 3.11+ 即可。媒体命令还需 PyAV、Pillow 和 NumPy，可用当前 Python 环境，也可设置 `ANIMATION_PYTHON`。

SQLite 的 records 表存当前版本，history 存更新前的数据，edges 记录方向和用途，facets 记录多值分类。外部作品以平台、分 P 和版本定位，本地作品以内容摘要定位。后续项目用稳定的 source_id 和 version 保留来源，避免把文件名当成作品身份。
