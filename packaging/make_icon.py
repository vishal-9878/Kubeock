"""Draw the DynaKube logo with pycairo (developer tool; the generated files are committed).

    python3 packaging/make_icon.py

The mark: a hexagon split in two - on the left a "C"/container half holding a stack of containers (Docker),
on the right a "K"/"B" half (Kubernetes) - blue on the left, indigo on the right.

Writes
  packaging/icon.png (1024 px app icon), packaging/icons/<size>.png, packaging/dynakube.ico
  src/dynakube/icon.png (app window icon), src/dynakube/web/logo.svg (mark), src/dynakube/web/favicon.svg
"""
import io
import math
import os
import struct

import cairo

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src", "dynakube")

# ---- the mark, in a 750 x 750 box ----
BOX = 750
LEFT_OUTER = [(352, 40), (30, 214), (30, 536), (352, 710), (352, 612), (118, 486), (118, 264), (352, 138)]
RIGHT_OUTER = [(398, 40), (720, 214), (720, 536), (398, 710)]
RIGHT_HOLE = [(486, 182), (622, 254), (500, 375), (622, 496), (486, 568)]
# container stack inside the left half: (x, y, w, h)
BLOCKS = [(240, 272, 50, 46), (302, 272, 50, 46),
          (176, 328, 50, 46), (240, 328, 50, 46), (302, 328, 50, 46)]
HULL = (176, 384, 176, 82)
HULL_LINE = (198, 405, 26, 7)
BLUE = ("#1ea7ff", "#0a6cd6")        # top -> bottom
INDIGO = ("#3f7cf7", "#4b3be6")
ROUND = 14                           # corner softening


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _poly(cr, pts):
    cr.move_to(*pts[0])
    for p in pts[1:]:
        cr.line_to(*p)
    cr.close_path()


def _rrect(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def _grad(c):
    g = cairo.LinearGradient(0, 40, 0, 710)
    g.add_color_stop_rgb(0, *_rgb(c[0]))
    g.add_color_stop_rgb(1, *_rgb(c[1]))
    return g


def draw_mark(cr, x, y, size):
    """The mark scaled into a size x size square at (x, y)."""
    cr.save()
    cr.translate(x, y)
    cr.scale(size / BOX, size / BOX)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_line_width(ROUND)
    # left half (C) - outer outline minus inner, drawn as one closed shape
    _poly(cr, LEFT_OUTER)
    cr.set_source(_grad(BLUE)); cr.fill_preserve(); cr.stroke()
    # containers
    cr.set_source(_grad(BLUE))
    for (bx, by, bw, bh) in BLOCKS:
        _rrect(cr, bx, by, bw, bh, 6)
    _rrect(cr, *HULL, 10)
    cr.fill()
    cr.set_source_rgba(1, 1, 1, 0.95)
    _rrect(cr, *HULL_LINE, 3.5); cr.fill()
    # right half (K / B) with its zig-zag hole
    cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
    _poly(cr, RIGHT_OUTER)
    _poly(cr, RIGHT_HOLE)
    cr.set_source(_grad(INDIGO)); cr.fill()
    # soften the outer corners like the original artwork
    _poly(cr, RIGHT_OUTER)
    cr.set_source(_grad(INDIGO)); cr.set_line_width(ROUND); cr.stroke()
    cr.restore()


def mark_svg():
    pts = lambda p: " ".join(f"{a},{b}" for a, b in p)
    rects = "".join(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6"/>' for x, y, w, h in BLOCKS)
    hx, hy, hw, hh = HULL
    lx, ly, lw, lh = HULL_LINE
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {BOX} {BOX}" role="img" aria-label="DynaKube">
<defs><linearGradient id="dkb" x1="0" y1="40" x2="0" y2="710" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="{BLUE[0]}"/><stop offset="1" stop-color="{BLUE[1]}"/></linearGradient>
<linearGradient id="dki" x1="0" y1="40" x2="0" y2="710" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="{INDIGO[0]}"/><stop offset="1" stop-color="{INDIGO[1]}"/></linearGradient></defs>
<g stroke-linejoin="round" stroke-width="{ROUND}">
<polygon points="{pts(LEFT_OUTER)}" fill="url(#dkb)" stroke="url(#dkb)"/>
<g fill="url(#dkb)">{rects}<rect x="{hx}" y="{hy}" width="{hw}" height="{hh}" rx="10"/></g>
<rect x="{lx}" y="{ly}" width="{lw}" height="{lh}" rx="3.5" fill="#fff"/>
<path fill-rule="evenodd" d="M{pts(RIGHT_OUTER).replace(' ', ' L')} Z M{pts(RIGHT_HOLE).replace(' ', ' L')} Z" fill="url(#dki)"/>
<polygon points="{pts(RIGHT_OUTER)}" fill="none" stroke="url(#dki)"/>
</g></svg>
'''


def squircle(cr, x, y, s, n=5.0, steps=720):
    """Superellipse |x|^n + |y|^n = 1 (the soft 'app icon' shape)."""
    a = s / 2
    cx, cy = x + a, y + a
    for i in range(steps + 1):
        t = 2 * math.pi * i / steps
        c, d = math.cos(t), math.sin(t)
        px = cx + a * math.copysign(abs(c) ** (2 / n), c)
        py = cy + a * math.copysign(abs(d) ** (2 / n), d)
        cr.move_to(px, py) if i == 0 else cr.line_to(px, py)
    cr.close_path()


def soft_shadow(S, pad, tile, dy, blur, alpha):
    """Blurred squircle shadow (numpy box blur x3 ~ gaussian)."""
    import numpy as np
    m = cairo.ImageSurface(cairo.FORMAT_A8, S, S)
    c = cairo.Context(m)
    c.scale(S / 1024, S / 1024)
    squircle(c, pad, pad + dy, tile)
    c.set_source_rgba(0, 0, 0, 1)
    c.fill()
    m.flush()
    st = m.get_stride()
    a = np.frombuffer(m.get_data(), np.uint8).reshape(S, st)[:, :S].astype(np.float32) / 255
    r = max(1, int(blur * S / 1024))
    for _ in range(3):
        for ax in (0, 1):
            cs = np.cumsum(np.pad(a, [(r + 1, r) if i == ax else (0, 0) for i in range(2)], mode="edge"), axis=ax)
            a = (np.take(cs, range(2 * r + 1, cs.shape[ax]), axis=ax) - np.take(cs, range(0, cs.shape[ax] - 2 * r - 1), axis=ax)) / (2 * r + 1)
    out = np.zeros((S, S, 4), np.uint8)
    out[..., 3] = np.clip(a * alpha * 255, 0, 255)
    out[..., 2] = out[..., 3] * 0.12
    out[..., 0] = out[..., 3] * 0.18
    return cairo.ImageSurface.create_for_data(bytearray(out.tobytes()), cairo.FORMAT_ARGB32, S, S, S * 4)


def draw_icon(S):
    """App icon: the mark on a white squircle tile with a soft shadow."""
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, S, S)
    cr = cairo.Context(surf)
    small = S <= 32
    pad = 40 if small else 80
    tile = 1024 - 2 * pad
    if S >= 64:
        cr.set_source_surface(soft_shadow(S, pad, tile, 20, 26, 0.35), 0, 0)
        cr.paint()
    cr.scale(S / 1024, S / 1024)
    squircle(cr, pad, pad, tile)
    g = cairo.LinearGradient(0, pad, 0, pad + tile)
    g.add_color_stop_rgb(0, 1, 1, 1)
    g.add_color_stop_rgb(1, 0.93, 0.95, 1)
    cr.set_source(g)
    cr.fill_preserve()
    cr.set_line_width(3)
    cr.set_source_rgba(0.35, 0.4, 0.75, 0.18)
    cr.stroke()
    m = tile * (0.84 if small else 0.76)
    draw_mark(cr, 512 - m / 2, 512 - m / 2, m)
    return surf


def png_bytes(surf):
    buf = io.BytesIO()
    surf.write_to_png(buf)
    return buf.getvalue()


if __name__ == "__main__":
    os.makedirs(os.path.join(HERE, "icons"), exist_ok=True)
    os.makedirs(os.path.join(SRC, "web"), exist_ok=True)
    draw_icon(1024).write_to_png(os.path.join(HERE, "icon.png"))
    draw_icon(256).write_to_png(os.path.join(SRC, "icon.png"))
    for s in (16, 24, 32, 48, 64, 128, 256, 512):
        draw_icon(s).write_to_png(os.path.join(HERE, "icons", f"{s}.png"))
    sizes = [256, 128, 64, 48, 32, 24, 16]
    imgs = [png_bytes(draw_icon(s)) for s in sizes]
    head = struct.pack("<HHH", 0, 1, len(sizes))
    off, dirs = 6 + 16 * len(sizes), b""
    for s, d in zip(sizes, imgs):
        dirs += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(d), off)
        off += len(d)
    open(os.path.join(HERE, "dynakube.ico"), "wb").write(head + dirs + b"".join(imgs))
    svg = mark_svg()
    open(os.path.join(SRC, "web", "logo.svg"), "w").write(svg)
    open(os.path.join(SRC, "web", "favicon.svg"), "w").write(svg)
    # big transparent mark for the README
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 512, 512)
    draw_mark(cairo.Context(surf), 16, 16, 480)
    surf.write_to_png(os.path.join(HERE, "logo-mark.png"))
    print("wrote icon.png, icons/*.png, dynakube.ico, logo-mark.png, src/dynakube/{icon.png,web/logo.svg,web/favicon.svg}")
