"""Pack local images into a self-contained, offline selection or review sheet."""
import argparse
import base64
import html
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "selection.html"


def encode(path):
    raw = path.read_bytes()
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "png"
    elif raw.startswith(b"\xff\xd8\xff"):
        mime = "jpeg"
    elif raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        mime = "webp"
    else:
        raise ValueError(f"请使用 PNG、JPEG 或 WebP 图片。无法识别 {path.name}")
    return "data:image/" + mime + ";base64," + base64.b64encode(raw).decode("ascii")


def build(images, out, review=False, title=None):
    if not 2 <= len(images) <= 26:
        raise ValueError("请提供 2 到 26 张图片")
    if out.suffix.lower() != ".html":
        raise ValueError("请指定一个新的 .html 文件")
    heading = title or ("参考与成片" if review else "选择视觉方向")
    cards = []
    for i, (label, path) in enumerate(images):
        label = html.escape(label.strip())
        if not label:
            raise ValueError("请填写图片名")
        letter = chr(65 + i)
        data = encode(Path(path))
        button = "" if review else '<button class="pick">用作主方案</button>'
        cards.append(
            f'<article><button class="photo" aria-label="放大 {label}">'
            f'<img alt="{label}" src="{data}"></button>'
            f'<div class="cap"><b>{letter}</b><span>{label}</span>{button}</div></article>'
        )
    page = TEMPLATE.read_text("utf-8")
    page = page.replace('data-mode="select"', 'data-mode="review"' if review else 'data-mode="select"')
    page = page.replace("<!--heading-->", html.escape(heading))
    page = page.replace("<!--cards-->", "".join(cards))
    with out.open("x", encoding="utf-8") as f:
        f.write(page)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--image", nargs=2, metavar=("标题", "路径"), action="append", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--title")
    p.add_argument("--review", action="store_true", help="并排审片，整理差距和修改建议")
    args = p.parse_args()
    try:
        build(args.image, args.out, args.review, args.title)
    except (OSError, ValueError) as e:
        p.error(str(e))
    print(args.out)


if __name__ == "__main__":
    main()
