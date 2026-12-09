"""给有声书画一张简单的封面：米棕色底、内框、书名大字、底部一行小字。"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SIZE = 1200
BG = (138, 90, 43)  # 米棕，和页面同色系
FG = (255, 253, 248)

# 常见的中文字体，按顺序找
FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",  # 微软雅黑
    r"C:\Windows\Fonts\simhei.ttf",  # 黑体
    r"C:\Windows\Fonts\simsun.ttc",  # 宋体
]


def _font(size: int):
    """优先用系统里现成的中文字体；都没有就用 Pillow 的默认字体。"""
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _wrap(draw, text: str, font, max_width: int, max_lines: int = 3) -> list[str]:
    """书名按宽度折行，最多 max_lines 行。"""
    lines: list[str] = []
    cur = ""
    for ch in text:
        if draw.textlength(cur + ch, font=font) > max_width and cur:
            lines.append(cur)
            cur = ch
            if len(lines) == max_lines - 1:
                break
        else:
            cur += ch
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:  # 太长就截断加省略号
        lines = lines[:max_lines]
        lines[-1] = lines[-1][:-1] + "…"
    return lines


def make_cover(title: str, out_path: str | Path) -> Path:
    img = Image.new("RGB", (SIZE, SIZE), BG)
    draw = ImageDraw.Draw(img)
    draw.rectangle([36, 36, SIZE - 36, SIZE - 36], outline=FG, width=6)

    font_big = _font(110)
    lines = _wrap(draw, title, font_big, SIZE - 200)
    line_h = 150
    total_h = len(lines) * line_h
    y = (SIZE - total_h) // 2 - 40
    for line in lines:
        w = draw.textlength(line, font=font_big)
        draw.text(((SIZE - w) // 2, y), line, font=font_big, fill=FG)
        y += line_h

    small = "音频说书 · 制作"
    font_small = _font(40)
    w = draw.textlength(small, font=font_small)
    draw.text(((SIZE - w) // 2, SIZE - 140), small, font=font_small, fill=(255, 253, 248, 200))

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=90)
    return out
