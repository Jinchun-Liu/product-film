# Product Film 1.0

从“帮我拍一段产品片”开始，先聊清楚观众该记住什么。你可以直接开工，也可以先看四种视觉方向，选好构图、材质和灯光，再看它们动起来的效果。最后把选定参考和真正导出的画面放在一起审。

## 第一次使用

把整个 `product-film` 目录放入支持 Skills 的助手的技能目录，保留 [SKILL.md](SKILL.md) 和它旁边的子目录。也可以让助手直接阅读入口文件。在新对话里试试这句话。

> 用 $product-film 给金属键盘做一段八秒开场。我希望看起来像奢侈品广告，最多切两次。先聊拍法，让我看几种方向再选。

助手会按[导演访谈](references/director-session.md)逐项问真正影响成片的问题，并给出自己的判断。可以在副对话里只谈创意。支持跨对话发送的宿主上，在副对话明确选择“确认并发送到主对话执行”即可回传。其他环境可以复制导演意图书。访谈方法已内置。

| 路线 | 适用情况 | 你会看到什么 |
|---|---|---|
| A 直接制作 | 已有明确参考、现成工程，或想让导演自行判断 | 已知要求先锁定，再用已有素材、模型和分镜进入预演 |
| B 先看方向 | 还在找感觉，希望自己选 | 同一轮默认四张独立参考。可以混选不同画面的构图、灯光、材质和排版 |

选 B 时由宿主的生图工具生成图片。选定后按[视觉拆解](references/look-development.md)匹配真实机位、布光和结构，用可动工程还原。正式制作默认追求可用的最高有效质量。先用[动态预演](references/screening.md)判断节奏，再检查正式帧与最终编码。用户给出的格式、资产和执行范围始终优先。

## 做完一段，先看一段

每段可播放文件导出成功时，助手提交后台审片任务，随即开始下一段。你可以先看 720p、最高 15 fps 的快速版。运镜、粒子和转场会另出一份原帧率运动版，方便区分动作问题和抽帧。两份都保持原速，有声音的片段保留首条音轨。

[异步分段审片说明](references/async-review.md)包含通知、通用反馈、版本锁定和改稿流程。下面也可以单独运行。先装好支持 libx264 和 AAC 的 FFmpeg，路径不在 PATH 时给 `add` 追加 `--ffmpeg` 和可执行文件路径。审片目录请放在项目工作区，独立于下载的技能目录。

```sh
python -B -X utf8 scripts/review.py --root "../reviews" add intro v01 "../intro-v01.mp4" --motion
python -B -X utf8 scripts/review.py --root "../reviews" status
```

`add` 提交后就返回。`status` 的 `ready` 列出已完成解码检查的文件，`unreported` 列出还没发给用户的版本。通知由运行中的助手在检查进度时发送。独立运行脚本只生成本地文件。用 `python -B -X utf8 scripts/check_review.py` 可在临时目录测试后台任务和改稿保护。

## 离线选图与审片

以下命令在技能目录运行，Python 3.11 或以上即可。替换为自己的本地图片，输出使用新文件名。选片页可放大图片、混选不同方案的属性，复制反馈到聊天。审片页把参考和输出帧并排展示。图片内嵌在本地 HTML 中。

```sh
python -B -X utf8 scripts/selection.py --image "金属暗场" A.png --image "印刷跨页" B.png --image "工艺剖面" C.png --image "空间叙事" D.png --out directions.html
python -B -X utf8 scripts/selection.py --review --image "参考" B.png --image "成片第 90 帧" render.png --out review.html
```

## 检查分镜节奏

下面用内置台灯分镜演示。六段动作共四个连续镜头，切换三次。可以复制 [starter.csv](assets/starter.csv) 到项目目录，按[分镜工具说明](references/toolkit.md)填写自己的计划。

```sh
python -B -X utf8 scripts/timing.py assets/starter.csv --fps 30 --frames 450 --max-cuts 3
python -B -X utf8 scripts/director_board.py assets/starter.csv --fps 30 --frames 450 --handbook --out lamp.html
```

## 用口语找拍法

[十五部样片选镜表](references/sample-direction.md) 收录了装配、金属质感、图形转场等拍法。[101 段镜头拆解](references/studies.json) 记录了画面、机位、节奏、特效、复现建议、验收方法和依据帧号。另有 35 张方法卡，以及两部机械腿短片的制作复盘。

在这个目录打开终端，使用 Python 3.11 或更高版本。文字检索和分镜导出只需标准库。

```sh
python -B -X utf8 scripts/library.py migrate
python -B -X utf8 scripts/library.py find "样片 多窗" --kind shot --limit 1
python -B -X utf8 scripts/library.py browse
```

第一条命令在用户主目录的 `AnimationLibrary` 新建或更新个人索引。最后一条会打印离线网页的位置。打开网页，选中镜头，点“加入分镜”，再到“我的分镜”调整顺序并导出。外部作品通过作者、链接和起播时间定位。

比如 [Into Clarity 的第 6 秒](https://www.bilibili.com/video/BV1rrpBzEEMh/?t=6)，四个窗口相隔约 0.1 秒依次出现。换成 60 fps 的键盘短片，可以每隔 6 帧依次展示外壳、轴体、键帽和整机。

## 继续用自己的素材练习

- 复盘动作可以运行 `python -B -X utf8 scripts/library.py case impulse-a 脚尖特写`。
- 用[拆片示例](references/breakdown.md)写下来源、动作、效果和适用场景。先用 `ingest 清单.json --dry-run` 查看查重结果，确认后再写入。用 [检索与复用](references/catalog.md) 里的命令导出分镜和备份。
- 扫描本地视频和生成逐帧接触表时安装 `python -m pip install av Pillow numpy`。[成片检查和分镜抽帧](references/toolkit.md) 另用 FFmpeg。
- 检查索引可运行 `python -B -X utf8 scripts/library.py check`。想把项目分开存放，在子命令前加 `--home 路径` 或设 `ANIMATION_LIBRARY`。
