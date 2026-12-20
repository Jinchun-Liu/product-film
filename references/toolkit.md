# 分镜与工具

## 选择交付物

先沿用[导演访谈](director-session.md)确定的路线。直接制作可从无图分镜板开始，先看方向时用[选定参考](look-development.md)编排分镜。用[时长与切换检查](screening.md)核对计划，再单独制作可播放的动态预演。已有分段小样时嵌入样图。已有成片时按帧提取并回读。工具只在本机处理文件。使用 Python 3.11 以上版本，脚本可从任意工作目录运行。只做计划或使用已有样图时只需 Python 标准库。解码视频时按 `--ffmpeg`、系统 PATH、已安装的 imageio_ffmpeg 的顺序寻找 FFmpeg。

## 一段动作一行

复制 `assets/starter.csv` 到项目目录再改。使用 UTF-8 编码，含英文逗号的单元格用双引号包围。保持以下 11 列。若没有图形，明确写“净画面”。若静音，写“静音”和视觉节拍依据。

| 列名 | 填法 |
|---|---|
| section | 章节名，首次出现顺序决定导航，同一章的行相邻 |
| take | 镜头或连续表演组编号，运动连续、仅改变焦点时沿用同号 |
| start / end | 从第 0 帧开始，包括 start，排除 end。下一行的 start 等于上一行 end |
| sample | 选取一帧最能看清动作和光位的画面，满足 start ≤ sample < end |
| focus / action | 此刻看什么，画面发生什么变化 |
| camera / graphics | 镜头与主体如何相对运动，图形何时因何事出现和退出 |
| sound / check | 声音落点，判断这个动作拍对了的可见或可听条件 |

用 `round(累计秒数 × 帧率)` 换算各段边界，别把取整后的各段时长连加。对变帧率录屏，先统一到项目帧率再按帧编号。相邻画面叠化也在主时间线上只占一段真实时长。分镜表有空档、重叠、空值、样帧越界或总长不符时，生成器会退出并说明原因。

## 生成自己的离线分镜板

回看内置案例时，在技能目录运行 `python -B -X utf8 scripts/library.py case impulse-a --out "$env:TEMP/IMPULSE-A-board.html"`。输出名需尚未使用。这份复盘板固定使用原时基。选中动作，展开“复盘”可见依据帧、建议和迁移方法。原片另由用户本地选择，页面不嵌入视频。用 `case r6-50 --out` 配合新的 HTML 文件名可查看五十米版与专属转场。旧版 `assets/r6.csv` 使用 60 fps、5520 帧，14 组转场也只对应旧版。按口语和帧号回查见[案例入口](impulse-a.md)。

以下为 PowerShell。先在新项目工作目录执行，后续命令沿用两个变量。安装在不同目录时只需修改第一行。为保留已经审过的版本，输出使用尚未占用的文件名。

```powershell
$skill = Join-Path $HOME '.codex\skills\product-film'
$job = (Get-Location).Path
[System.IO.File]::Copy("$skill\assets\starter.csv", "$job\lamp-plan.csv", $false)
python -X utf8 "$skill\scripts\board.py" "$job\lamp-plan.csv" --fps 30 --frames 450 --title "折叠台灯" --out "$job\lamp-board.html"
```

`starter.csv` 为 15 秒台灯创意示范。拍摄前先复核实物确有相应动作和控制方式。竖屏示例 `assets/vertical.csv` 用五个镜头展示单手取相机，拉开、换握和取机沿用同一机位。用 `--aspect` 指定预演画幅，不改变源图和视频的比例。无图时会以焦点词和侧栏模拟时间分配。

```powershell
python -X utf8 "$skill\scripts\board.py" "$skill\assets\vertical.csv" --fps 25 --frames 450 --aspect 9:16 --title "单手取机" --out "$job\camera-board.html"
```

素材就绪后按实际项目修改路径、帧率与总帧数。下例会将 JPEG 编入 HTML，同时另存样图方便排版。已有样图时用 `--stills 目录` 替换 `--movie 文件 --save-stills 目录`，文件从 `001.jpg` 起按行顺排。

```powershell
python -X utf8 "$skill\scripts\board.py" "$job\lamp-plan.csv" --fps 30 --frames 450 --movie "$job\lamp.mp4" --save-stills "$job\stills-01" --out "$job\review-01.html"
python -X utf8 "$skill\scripts\audit.py" "$job\lamp.mp4" --size 1920x1080 --fps 30 --frames 450 --require-audio --out "$job\review-01.json"
```

## 查看 R6 案例

```powershell
python -X utf8 "$skill\scripts\board.py" "$skill\assets\r6.csv" --fps 60 --frames 5520 --handbook --title "R6 / 双足机械腿" --out "$job\R6-handbook.html"
```

打开 HTML，点“预演”按实际时长自动换段。点击章节、时间条或样图，或用左右方向键切换。通过“载入本地视频”选择同版本原片，播放器按分镜起点跳转，播放时旁栏自动更新。返回样帧即可解除视频。页面自身保存样帧和文本，可离线读。外部参考链接只在点击时访问，原视频不嵌入页面。“转场拆帧”中的 14 组按母版帧号排列，见 `assets/cuts.csv`，每组标出切前、切点、切后的帧号。可自行在 `assets/cuts` 按顺序放入 001.jpg 至 042.jpg。`--handbook` 加入全套导演手册与这些 R6 示例，给客户发单个项目的精简分镜时省略。

## 检索参考片

手册点击“参考片库”进入。输入多个关键词取交集，也可指定片名和效果。选中结果以后，方向键上下切换。点“加入选片”可跨片收集，用“仅看已选”复核，按加入顺序导出 Markdown。选片暂存在当前页面，刷新或关闭前先导出。起播链接指向原片的起始秒，观看时按标出的结束时间停下。回看区间可以重叠，例如关注叠窗与关注转场时，同一个切点需要保留不同的前后画面。数字以原片时间为准。页面内写的是发布账号，转载视频的原作归属以视频说明为准。

```powershell
python -X utf8 "$skill\scripts\shots.py" --tags
python -X utf8 "$skill\scripts\shots.py" --tag 速度线 --max-seconds 6
python -X utf8 "$skill\scripts\shots.py" 玻璃 传动 --limit 3
python -X utf8 "$skill\scripts\shots.py" --bv BV1rrpBzEEMh --brief
```

`--json` 便于把选中片段带入制片脚本。每段的 `art`、`camera`、`fx` 分别写构图、可见视角变化和处理方法，`use` 写可用于其他产品的拍法，`evidence` 记录可回看的具体画面。可选的 `keywords` 保存该段的检索别名。按需更新 [片段数据](clips.json)，再带 `--handbook` 重新生成 HTML。新增一部作品时保存 BV、标题、发布账号、片长、用途、核验方式和分段数组。只写确认过的画面，保留教程与成片的区别，时间码切勿挪用本项目的成片时钟。

## 读出片报告

`audit.py` 对输入文件生成 SHA-256，调用 FFmpeg 解码主画面和第一条可用音轨，按指定条件核对画幅、帧率、帧数和音轨。`--fps 30000/1001` 等分数可用。支持 loudnorm 的 FFmpeg 会报告综合响度和真峰值，缺少读数时查看日志和音轨。`ok` 表示所列技术条件的结果，`errors` 提供错误明细。返回码非零时保留上次通过的母版。

再人工复查高光、色彩标签、变帧率素材的时间戳、首尾帧、转场、实物动作、错字、口型或落点、版权和发布版本。若外发，逐项查看样图中的账号、文件名、品牌素材和 JSON 中的本机路径。
