"""Generate crisp 4x-supersampled anti-aliased PlayStation overlay atlases (tablet_ps.png, phone_ps.png)
from stock Switch overlay atlases (tablet.png, phone.png) + theme.tsv."""
from __future__ import annotations

import io
import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
)

PS_FACE = {
    "x": ("triangle", (56, 217, 169, 255)),   # mint-green
    "a": ("circle",   (255, 92, 124, 255)),   # coral-red
    "b": ("cross",    (92, 179, 255, 255)),   # sky-blue
    "y": ("square",   (247, 131, 172, 255)),  # pink-magenta
}

PS_SHOULDER = {
    "l":  "L1",
    "r":  "R1",
    "zl": "L2",
    "zr": "R2",
}


def _find_font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _draw_face_sprite(w: int, h: int, shape: str, accent: tuple[int, int, int, int], held: bool) -> Image.Image:
    ss = 4
    sw, sh = w * ss, h * ss
    img = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    cx, cy = sw / 2.0, sh / 2.0
    pad = max(2.0 * ss, min(sw, sh) * 0.04)
    rad = min(sw, sh) / 2.0 - pad
    border_w = max(2, int(round(min(sw, sh) * 0.032)))

    # Dark translucent glass fill matching stock ergo theme, with subtle accent tint on held
    if held:
        fill = (
            int(24 * 0.55 + accent[0] * 0.45),
            int(28 * 0.55 + accent[1] * 0.45),
            int(38 * 0.55 + accent[2] * 0.45),
            215,
        )
        rim = (255, 255, 255, 245)
    else:
        fill = (20, 24, 34, 155)
        rim = (accent[0], accent[1], accent[2], 220)

    draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=fill, outline=rim, width=border_w)

    # Crisp inner geometric PlayStation symbol
    sym_r = rad * 0.46
    stroke = max(3, int(round(rad * 0.135)))
    ink = (255, 255, 255, 255) if held else accent

    if shape == "circle":
        draw.ellipse((cx - sym_r, cy - sym_r, cx + sym_r, cy + sym_r), outline=ink, width=stroke)
    elif shape == "square":
        s = sym_r * 0.88
        draw.rectangle((cx - s, cy - s, cx + s, cy + s), outline=ink, width=stroke)
    elif shape == "cross":
        s = sym_r * 0.84
        # Rounded-cap diagonal bars
        draw.line((cx - s, cy - s, cx + s, cy + s), fill=ink, width=stroke)
        draw.line((cx - s, cy + s, cx + s, cy - s), fill=ink, width=stroke)
        cap = stroke / 2.0
        for px, py in ((cx - s, cy - s), (cx + s, cy + s), (cx - s, cy + s), (cx + s, cy - s)):
            draw.ellipse((px - cap, py - cap, px + cap, py + cap), fill=ink)
    elif shape == "triangle":
        # Equilateral triangle optically centered
        top_y = cy - sym_r * 0.98
        bot_y = cy + sym_r * 0.78
        half_w = sym_r * 1.02
        pts = [(cx, top_y), (cx + half_w, bot_y), (cx - half_w, bot_y)]
        draw.line([pts[0], pts[1], pts[2], pts[0]], fill=ink, width=stroke, joint="curve")
        cap = stroke / 2.0
        for px, py in pts:
            draw.ellipse((px - cap, py - cap, px + cap, py + cap), fill=ink)

    return img.resize((w, h), Image.Resampling.LANCZOS)


def _draw_shoulder_sprite(w: int, h: int, label: str, held: bool) -> Image.Image:
    ss = 4
    sw, sh = w * ss, h * ss
    img = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = max(2.0 * ss, min(sw, sh) * 0.04)
    border_w = max(2, int(round(sh * 0.038)))
    radius = int(round((sh - 2 * pad) * 0.30))

    if held:
        fill = (68, 170, 235, 200)
        rim = (255, 255, 255, 245)
    else:
        fill = (20, 24, 34, 155)
        rim = (255, 255, 255, 205)

    draw.rounded_rectangle(
        (pad, pad, sw - pad, sh - pad),
        radius=radius,
        fill=fill,
        outline=rim,
        width=border_w,
    )

    font_px = int(round((sh - 2 * pad) * 0.50))
    font = _find_font(font_px)
    bbox = draw.textbbox((0, 0), label, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = (sw - tw) / 2.0 - bbox[0]
    ty = (sh - th) / 2.0 - bbox[1]
    draw.text((tx, ty), label, font=font, fill=(255, 255, 255, 255))

    return img.resize((w, h), Image.Resampling.LANCZOS)


def build_ps_atlases(theme_tsv: bytes, tablet_png: bytes, phone_png: bytes) -> dict[str, bytes]:
    """Return {'tablet_ps.png': ..., 'phone_ps.png': ...} as 8-bit RGBA PNG bytes."""
    sprites: dict[str, list[tuple[str, str, int, int, int, int]]] = {"tablet": [], "phone": []}
    for raw_line in theme_tsv.decode("utf-8").splitlines():
        if not raw_line or raw_line.startswith("#"):
            continue
        p = raw_line.split("\t")
        if len(p) == 11 and p[0] == "sprite" and p[1] in sprites:
            lay, ctl, _part, state = p[1], p[2], p[3], p[4]
            if state in ("idle", "held") and (ctl in PS_FACE or ctl in PS_SHOULDER):
                sprites[lay].append((ctl, state, int(float(p[5])), int(float(p[6])), int(float(p[7])), int(float(p[8]))))

    out: dict[str, bytes] = {}
    for lay, src_bytes in (("tablet", tablet_png), ("phone", phone_png)):
        atlas = Image.open(io.BytesIO(src_bytes)).convert("RGBA")
        for ctl, state, u, v, w, h in sprites[lay]:
            held = (state == "held")
            if ctl in PS_FACE:
                shape, accent = PS_FACE[ctl]
                tile = _draw_face_sprite(w, h, shape, accent, held)
            else:
                tile = _draw_shoulder_sprite(w, h, PS_SHOULDER[ctl], held)
            # Clear target rect before pasting so old Switch glyphs never bleed through
            atlas.paste((0, 0, 0, 0), (u, v, u + w, v + h))
            atlas.paste(tile, (u, v))
        buf = io.BytesIO()
        atlas.save(buf, format="PNG", optimize=True)
        out[f"{lay}_ps.png"] = buf.getvalue()
    return out


if __name__ == "__main__":
    import sys
    src_dir = Path(sys.argv[1])
    dst_dir = Path(sys.argv[2])
    dst_dir.mkdir(parents=True, exist_ok=True)
    res = build_ps_atlases(
        (src_dir / "theme.tsv").read_bytes(),
        (src_dir / "tablet.png").read_bytes(),
        (src_dir / "phone.png").read_bytes(),
    )
    for name, data in res.items():
        (dst_dir / name).write_bytes(data)
        im = Image.open(io.BytesIO(data))
        print(f"Generated {name}: {im.size} {im.mode} ({len(data)} bytes)")
