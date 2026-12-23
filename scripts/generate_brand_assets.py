#!/usr/bin/env python3
"""Generate clean metadata-free brand icons and logos for Therabody SmartGoggles BLE."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
BRAND_DIR = ROOT / "custom_components" / "therabody_ble" / "brand"

SUPERSAMPLE = 4
BG_TOP = (24, 32, 48)
BG_BOTTOM = (10, 14, 24)
AMBER = (245, 158, 11)
BLUE = (56, 189, 248)
WHITE = (248, 250, 252)
TAGLINE = (148, 163, 184)

BOLD_FONTS = (
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
REGULAR_FONTS = (
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def _font(candidates: tuple[str, ...], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in candidates:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def draw_icon(size: int) -> Image.Image:
    s = size * SUPERSAMPLE
    margin = round(s * 0.06)
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (margin, margin, s - margin, s - margin), radius=round(s * 0.23), fill=255
    )

    col = Image.new("RGB", (1, s))
    for y in range(s):
        t = y / max(1, s - 1)
        col.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(BG_TOP, BG_BOTTOM, strict=True)))
    body = col.resize((s, s)).convert("RGBA")

    glow = Image.new("L", (s, s), 0)
    ImageDraw.Draw(glow).ellipse((s * 0.18, s * 0.25, s * 0.82, s * 0.78), fill=75)
    glow = glow.filter(ImageFilter.GaussianBlur(s * 0.09))
    body = Image.composite(Image.new("RGBA", (s, s), (*AMBER, 255)), body, glow)

    art = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(art)
    # Stylized blackout visor silhouette
    d.rounded_rectangle(
        (s * 0.16, s * 0.34, s * 0.84, s * 0.68),
        radius=round(s * 0.16),
        outline=(*WHITE, 255),
        width=round(s * 0.042),
    )
    # Nose bridge notch
    d.arc(
        (s * 0.42, s * 0.56, s * 0.58, s * 0.74),
        start=200,
        end=340,
        fill=(*AMBER, 255),
        width=round(s * 0.036),
    )
    # Subtle Bluetooth / wave pulse inside visor
    pts = [
        (s * 0.28, s * 0.51),
        (s * 0.38, s * 0.51),
        (s * 0.44, s * 0.41),
        (s * 0.50, s * 0.59),
        (s * 0.56, s * 0.45),
        (s * 0.62, s * 0.51),
        (s * 0.72, s * 0.51),
    ]
    d.line(pts, fill=(*BLUE, 255), width=round(s * 0.032), joint="curve")

    body.alpha_composite(art)
    body.putalpha(ImageChops.multiply(body.getchannel("A"), mask))
    return body.resize((size, size), Image.Resampling.LANCZOS)


def draw_logo(height: int) -> Image.Image:
    s = height * SUPERSAMPLE
    t_font = _font(BOLD_FONTS, round(s * 0.34))
    sub_font = _font(REGULAR_FONTS, round(s * 0.155))
    title = "SmartGoggles BLE"
    sub = "Local Bluetooth for Home Assistant"
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    tb = probe.textbbox((0, 0), title, font=t_font)
    sb = probe.textbbox((0, 0), sub, font=sub_font)
    gap = round(s * 0.12)
    w = s + gap + max(tb[2], sb[2]) + round(s * 0.10)
    logo = Image.new("RGBA", (w, s), (0, 0, 0, 0))
    logo.alpha_composite(draw_icon(height).resize((s, s), Image.Resampling.LANCZOS))
    d = ImageDraw.Draw(logo)
    x = s + gap
    d.text((x, s * 0.20 - tb[1]), title, font=t_font, fill=(*AMBER, 255))
    d.text((x, s * 0.64 - sb[1]), sub, font=sub_font, fill=(*TAGLINE, 255))
    final_w = round(w / SUPERSAMPLE / 2) * 2
    return logo.resize((final_w, height), Image.Resampling.LANCZOS)


def save_clean(img: Image.Image, path: Path) -> None:
    clean = Image.new("RGBA", img.size)
    clean.paste(img)
    clean.info.clear()
    clean.save(path, format="PNG", optimize=True)


def main() -> None:
    BRAND_DIR.mkdir(parents=True, exist_ok=True)
    save_clean(draw_icon(256), BRAND_DIR / "icon.png")
    save_clean(draw_icon(512), BRAND_DIR / "icon@2x.png")
    logo = draw_logo(192)
    save_clean(logo, BRAND_DIR / "logo.png")
    save_clean(logo.resize((logo.width * 2, logo.height * 2), Image.Resampling.LANCZOS), BRAND_DIR / "logo@2x.png")


if __name__ == "__main__":
    main()
