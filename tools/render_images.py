"""Renders the app's icon.png and logo.png from the icon geometry (128-unit grid)."""

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ACCENT = (10, 106, 168, 255)
WHITE = (255, 255, 255, 255)
TEXT = (27, 31, 36, 255)
MUTED = (91, 98, 112, 255)
SS = 8  # supersampling


def curve(
    start: tuple[float, float], control: tuple[float, float], end: tuple[float, float]
) -> list[tuple[float, float]]:
    """A rounded corner of the socket: a quadratic Bezier curve as points."""
    points = []
    for step in range(9):
        t = step / 8
        x, y = (
            (1 - t) ** 2 * a + 2 * (1 - t) * t * b + t**2 * c
            for a, b, c in zip(start, control, end, strict=True)
        )
        points.append((x, y))
    return points


def draw_icon(size: int) -> Image.Image:
    big = size * SS
    k = big / 128
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, big - 1, big - 1), radius=28 * k, fill=ACCENT)
    w = 7.5 * k

    def line(points: list[tuple[float, float]]) -> None:
        pts = [(x * k, y * k) for x, y in points]
        d.line(pts, fill=WHITE, width=round(w))
        for x, y in pts:
            d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=WHITE)

    def dot(x: float, y: float, r: float) -> None:
        d.ellipse(((x - r) * k, (y - r) * k, (x + r) * k, (y + r) * k), fill=WHITE)

    socket = (
        curve((18.6, 49), (18, 45), (22, 45))
        + curve((66, 45), (70, 45), (69.4, 49))
        + curve((65.1, 79), (64.5, 83), (60.5, 83))
        + curve((27.5, 83), (23.5, 83), (22.9, 79))
    )
    line([*socket, socket[0]])
    line([(67.3, 64), (103, 64)])
    line([(98, 36), (79, 64), (98, 92)])
    for x, y in [(98, 36), (103.5, 64), (98, 92)]:
        dot(x, y, 9.5)
    for x, y in [(31, 57.5), (44, 57.5), (57, 57.5), (37.5, 70.5), (50.5, 70.5)]:
        dot(x, y, 4)
    return img.resize((size, size), Image.LANCZOS)


def bold_font(px: int) -> ImageFont.FreeTypeFont:
    path = "/System/Library/Fonts/HelveticaNeue.ttc"
    for index in range(16):
        try:
            font = ImageFont.truetype(path, px, index=index)
        except OSError:
            break
        if font.getname()[1] == "Bold":
            return font
    return ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", px)


def medium_font(px: int) -> ImageFont.FreeTypeFont:
    path = "/System/Library/Fonts/HelveticaNeue.ttc"
    for index in range(16):
        try:
            font = ImageFont.truetype(path, px, index=index)
        except OSError:
            break
        if font.getname()[1] == "Medium":
            return font
    return bold_font(px)


def draw_logo(width: int, height: int) -> Image.Image:
    scale = SS
    W, H = width * scale, height * scale
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    icon_px = round(height * 0.72)
    icon = draw_icon(icon_px * scale)
    top = (H - icon.height) // 2
    img.alpha_composite(icon, (0, top))
    d = ImageDraw.Draw(img)
    left = icon.width + round(height * 0.14 * scale)
    room = W - left - scale * 4
    word_px, sub_px = round(height * 0.34 * scale), round(height * 0.12 * scale)
    while bold_font(word_px).getlength("DeviceProxy") > room:
        word_px -= scale
    while medium_font(sub_px).getlength("SERIAL · MODBUS · NETWORK") > room:
        sub_px -= scale
    word = bold_font(word_px)
    sub = medium_font(sub_px)
    asc = word.getbbox("S")[3]
    y = top + round(icon.height * 0.18)
    x: float = left
    for part, color in (("Device", TEXT), ("Proxy", ACCENT)):
        d.text((x, y), part, font=word, fill=color)
        x += d.textlength(part, font=word)
    d.text(
        (left, y + asc + round(height * 0.08 * scale)),
        "SERIAL · MODBUS · NETWORK",
        font=sub,
        fill=MUTED,
    )
    return img.resize((width, height), Image.LANCZOS)


if __name__ == "__main__":
    # python3 tools/render_images.py device_proxy  (needs Pillow; fonts from macOS)
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    draw_icon(256).save(out / "icon.png")
    draw_logo(500, 200).save(out / "logo.png")
