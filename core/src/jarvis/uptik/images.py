"""Images for Instagram: feed posts (single image or carousel), stories, highlight covers and the profile picture.

Facts come from the file itself (Pillow reads the header – the real format, not the file name). The rules are data in
``IMAGE_RULES`` and deliberately strict where Instagram would silently crop: a carousel is cut to the first image's
aspect ratio, so all images must share it; a story that is not 9:16 gets bars or is cropped.
"""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MB = 1024**2
IMAGE_EXT = (".png", ".jpg", ".jpeg")
IMAGE_FORMATS = ("PNG", "JPEG")
CAROUSEL_MAX = 10
ALT_TEXT_MAX = 1000


@dataclass(slots=True)
class ImageInfo:
    path: str
    name: str
    size: int
    sha256: str
    width: int | None = None
    height: int | None = None
    format: str | None = None  # "PNG" / "JPEG" / other; None = not readable

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "name": self.name,
            "size": self.size,
            "sha256": self.sha256,
            "width": self.width,
            "height": self.height,
            "format": self.format,
        }


@dataclass(frozen=True, slots=True)
class ImageRules:
    label: str
    max_bytes: int
    min_width: int
    ratio_min: float  # width / height
    ratio_max: float
    recommended: tuple[int, int] | None = None


IMAGE_RULES: dict[str, ImageRules] = {
    # Instagram feed: 4:5 (portrait) up to 1.91:1 (landscape); PJE's format is 1080×1350
    "post": ImageRules("Beitragsbild", 30 * MB, 320, 0.8, 1.91, (1080, 1350)),
    "story": ImageRules("Story-Bild", 30 * MB, 600, 9 / 16, 9 / 16, (1080, 1920)),
    "cover": ImageRules("Highlight-Cover", 30 * MB, 110, 0.5, 2.0),
    "avatar": ImageRules("Profilbild", 30 * MB, 110, 0.5, 2.0, (1080, 1080)),
}
_RATIO_TOLERANCE = 0.02  # 2 % – rounding of exported sizes


def _read(path: Path) -> tuple[str, int | None, int | None, str | None]:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    try:
        from PIL import Image

        with Image.open(path) as im:
            fmt, (w, hgt) = im.format, im.size
            im.verify()
    except Exception:
        return h.hexdigest(), None, None, None
    return h.hexdigest(), int(w), int(hgt), str(fmt) if fmt else None


async def probe_image(path: Path) -> ImageInfo:
    digest, w, h, fmt = await asyncio.to_thread(_read, path)
    return ImageInfo(str(path), path.name, path.stat().st_size, digest, w, h, fmt)


def check_image(info: ImageInfo, kind: str) -> list[str]:
    """Problems (German, empty = fine) of one image for ``kind`` (post, story, cover, avatar)."""
    r = IMAGE_RULES[kind]
    out: list[str] = []
    ext = Path(info.name).suffix.lower()
    if ext not in IMAGE_EXT:
        out.append(f"{r.label} „{info.name}“: Dateiformat {ext or '?'} nicht erlaubt (PNG oder JPG)")
    if info.size <= 0:
        out.append(f"{r.label} „{info.name}“: Datei ist leer")
    elif info.size > r.max_bytes:
        out.append(f"{r.label} „{info.name}“: {info.size / MB:.1f} MB, erlaubt sind {r.max_bytes // MB} MB")
    if info.format is None or info.width is None or info.height is None:
        out.append(f"{r.label} „{info.name}“: kein lesbares Bild")
        return out
    if info.format not in IMAGE_FORMATS:
        out.append(f"{r.label} „{info.name}“: ist intern {info.format}, erlaubt sind PNG oder JPG")
    if info.width < r.min_width:
        out.append(f"{r.label} „{info.name}“: {info.width} px breit, mindestens {r.min_width} px")
    ratio = info.width / info.height
    if ratio < r.ratio_min * (1 - _RATIO_TOLERANCE) or ratio > r.ratio_max * (1 + _RATIO_TOLERANCE):
        want = (
            f"{r.recommended[0]}×{r.recommended[1]}"
            if r.recommended and r.ratio_min == r.ratio_max
            else f"Seitenverhältnis {r.ratio_min:.2f}–{r.ratio_max:.2f}"
        )
        out.append(f"{r.label} „{info.name}“: {info.width}×{info.height} passt nicht ({want})")
    return out


def check_carousel(images: list[ImageInfo]) -> list[str]:
    """1–10 images, each fine as a feed image, all with the same aspect ratio (Instagram crops to the first one)."""
    if not images:
        return ["Mindestens ein Bild angeben"]
    if len(images) > CAROUSEL_MAX:
        return [f"{len(images)} Bilder – ein Carousel hat höchstens {CAROUSEL_MAX}"]
    out: list[str] = []
    for info in images:
        out += check_image(info, "post")
    ratios = [i.width / i.height for i in images if i.width and i.height]
    if ratios and max(ratios) - min(ratios) > ratios[0] * _RATIO_TOLERANCE:
        out.append("Alle Carousel-Bilder brauchen dasselbe Seitenverhältnis (Instagram schneidet sonst zu)")
    return out


def notes(images: list[ImageInfo], kind: str) -> list[str]:
    """Hints that do not block (e.g. a size other than the recommended one)."""
    rec = IMAGE_RULES[kind].recommended
    if rec is None:
        return []
    return [
        f"„{i.name}“ ist {i.width}×{i.height} statt {rec[0]}×{rec[1]}"
        for i in images
        if i.width and i.height and (i.width, i.height) != rec
    ]


def combined_sha256(images: list[ImageInfo]) -> str:
    h = hashlib.sha256()
    for i in images:
        h.update(i.sha256.encode())
    return h.hexdigest()


# --------------------------------------------------------------------------------------------- story fit (never crop)
RATIO_EXACT = 0.003  # 0.3 % – below this two aspect ratios count as equal (1 px on a 1080×1920 story)


def same_ratio(a: float, b: float, tolerance: float = RATIO_EXACT) -> bool:
    return a > 0 and b > 0 and abs(a / b - 1) <= tolerance


def edge_color(im: Any) -> tuple[int, int, int]:
    """The background an image would continue with: the per-channel median of its outermost pixel ring (1 % of the
    shorter side, at least 2 px). For PJE's dark stories that is the near-black #0f0f0f-like tone."""
    rgb = im.convert("RGB")
    w, h = rgb.size
    k = max(2, min(w, h) // 100)
    strips = [(0, 0, w, k), (0, h - k, w, h), (0, k, k, h - k), (w - k, k, w, h - k)]
    raw = b"".join(rgb.crop(box).tobytes() for box in strips if box[2] > box[0] and box[3] > box[1])
    if not raw:
        return (0, 0, 0)
    mid = len(raw) // 3 // 2
    return (sorted(raw[0::3])[mid], sorted(raw[1::3])[mid], sorted(raw[2::3])[mid])


def pad_to_ratio(src: Path, ratio: float, dest: Path) -> dict[str, Any] | None:
    """Write ``src`` to ``dest`` (PNG) padded – never cropped – to ``width/height == ratio``, the padding in the image's
    edge colour, the image centred. None (nothing written) if the image already has that ratio."""
    from PIL import Image

    with Image.open(src) as im:
        im.load()
        w, h = im.size
        if same_ratio(w / h, ratio):
            return None
        if w / h > ratio:  # too wide for the surface: bars above and below
            nw, nh = w, round(w / ratio)
        else:  # too tall: bars left and right
            nw, nh = round(h * ratio), h
        color = edge_color(im)
        canvas = Image.new("RGB", (nw, nh), color)
        left, top = (nw - w) // 2, (nh - h) // 2
        canvas.paste(im.convert("RGB"), (left, top))
        dest.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(dest, format="PNG")
    return {
        "path": str(dest),
        "width": nw,
        "height": nh,
        "source": [w, h],
        "pad": [left, top, nw - w - left, nh - h - top],
        "color": "#{:02x}{:02x}{:02x}".format(*color),
    }


PREVIEW_GRID = (54, 96)  # comparison size (9:16); coarse on purpose – font rendering and scaling do not matter
PREVIEW_BAND = (0.12, 0.86)  # rows compared: below the editor's toolbar, above its „Share story“ pill


def preview_diff(screenshot: Path, image: Path, box: dict[str, Any] | None = None) -> float | None:
    """How far the editor's preview (``screenshot``, the part inside ``box`` – CSS pixels plus ``vw`` for the scale)
    is from ``image`` shown whole: mean absolute grey difference 0…1 over the middle band. A preview that cuts the
    image (zoomed, cropped at the sides) is shifted and scaled against it and scores high; None if not readable."""
    from PIL import Image

    try:
        with Image.open(screenshot) as shot, Image.open(image) as src:
            shot_g = shot.convert("L")
            if box and box.get("vw"):
                scale = shot_g.size[0] / float(box["vw"])
                crop = (
                    max(0, round(float(box["x"]) * scale)),
                    max(0, round(float(box["y"]) * scale)),
                    min(shot_g.size[0], round((float(box["x"]) + float(box["width"])) * scale)),
                    min(shot_g.size[1], round((float(box["y"]) + float(box["height"])) * scale)),
                )
                if crop[2] - crop[0] > 10 and crop[3] - crop[1] > 10:
                    shot_g = shot_g.crop(crop)
            a = shot_g.resize(PREVIEW_GRID).tobytes()
            b = src.convert("L").resize(PREVIEW_GRID).tobytes()
    except Exception:
        return None
    gw, gh = PREVIEW_GRID
    lo, hi = int(gh * PREVIEW_BAND[0]), int(gh * PREVIEW_BAND[1])
    diffs = [abs(a[y * gw + x] - b[y * gw + x]) for y in range(lo, hi) for x in range(gw)]
    return sum(diffs) / (len(diffs) * 255) if diffs else None
