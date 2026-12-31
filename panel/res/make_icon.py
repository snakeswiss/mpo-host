#!/usr/bin/env python3
"""Draws res/app.ico: the little host screen of MGO1 Host's icon in SaveMPO's reds, with "MPO" on it.

    python3 res/make_icon.py [out.ico]

Needs Pillow. Every size is drawn by itself (from 24 pixels down only the M fits).
"""
import io
import os
import struct
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONT = os.path.join(HERE, "..", "fonts", "FiraSansCondensed-Bold.ttf")
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
THEME = {"body": (38, 14, 17), "bar": (176, 92, 94), "led": (255, 51, 51), "screen": (214, 40, 44), "text": (255, 236, 232)}


def draw(size, t=THEME):
    k = 8 if size <= 64 else 4
    n = size * k
    im = Image.new("RGBA", (n, n), t["body"] + (0,))
    d = ImageDraw.Draw(im)

    def box(x0, y0, x1, y1):    # in 256ths, on whole pixels of the size
        return [round(v * size / 256) * k - (i > 1) for i, v in enumerate((x0, y0, x1, y1))]

    d.rounded_rectangle([0, 0, n - 1, n - 1], round(n * 40 / 256), fill=t["body"] + (255,))
    bar = box(18, 31, 158, 48)
    bar[3] = max(bar[3], bar[1] + k - 1)
    d.rectangle(bar, fill=t["bar"] + (255,))
    c, r = (204.5 * n / 256, 39.5 * n / 256), 26 * n / 256
    d.ellipse([c[0] - r, c[1] - r, c[0] + r, c[1] + r], fill=t["led"] + (255,))
    s = box(18, 77, 238, 220)
    d.rounded_rectangle(s, round(n * 20 / 256), fill=t["screen"] + (255,))
    text = "MPO" if size > 24 else "M"
    w, h = (s[2] - s[0]) * .86, (s[3] - s[1]) * (.60 if len(text) > 1 else .72)
    px = 10
    while True:
        b = ImageFont.truetype(FONT, px + 1).getbbox(text)
        if b[2] - b[0] > w or b[3] - b[1] > h:
            break
        px += 1
    f = ImageFont.truetype(FONT, px)
    b = f.getbbox(text)
    d.text(((s[0] + s[2] - b[0] - b[2]) / 2, (s[1] + s[3] - b[1] - b[3]) / 2), text, font=f, fill=t["text"] + (255,))
    return im.resize((size, size), Image.LANCZOS)


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "app.ico")
    pics = []
    for s in SIZES:
        b = io.BytesIO()
        draw(s).save(b, "PNG", optimize=True)
        pics.append(b.getvalue())
    off = 6 + 16 * len(pics)
    head = struct.pack("<HHH", 0, 1, len(pics))
    for s, p in zip(SIZES, pics):
        head += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(p), off)
        off += len(p)
    open(out, "wb").write(head + b"".join(pics))


if __name__ == "__main__":
    main()
