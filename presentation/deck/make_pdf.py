"""Build the PDF handout: one page per click point (every held step), the frame on top, its speaker note below.

    uv run python make_pdf.py [--out PATH]

Reads slides/<Scene>.json in scene order (same catalogue as make_html.py) and takes the last frame of every step
whose video waits for a click (auto_next false). Auto-advancing steps are transitions and get no page.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

from make_html import HERE, scene_catalog
from PIL import Image, ImageDraw, ImageFont

PAGE_W = 1920
NOTE_FONT = Path.home() / ".local/share/fonts/Inter-Regular.ttf"
HEAD_FONT = Path.home() / ".local/share/fonts/Inter-SemiBold.ttf"
BG, TEXT, MUTED = (14, 15, 18), (242, 243, 245), (174, 179, 188)


def font(path: Path, size: int):
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        return ImageFont.load_default()


def last_frame(video: Path, out: Path) -> Image.Image:
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-sseof",
            "-0.1",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-update",
            "1",
            str(out),
        ],
        check=True,
    )
    return Image.open(out).convert("RGB")


def page(frame: Image.Image, head: str, note: str) -> Image.Image:
    frame = frame.resize((PAGE_W, PAGE_W * frame.height // frame.width))
    fn, fh = font(NOTE_FONT, 26), font(HEAD_FONT, 26)
    lines = textwrap.wrap(note, 120) if note else []
    band = 60 + 38 * max(len(lines), 1) + 40
    img = Image.new("RGB", (PAGE_W, frame.height + band), BG)
    img.paste(frame, (0, 0))
    d = ImageDraw.Draw(img)
    y = frame.height + 30
    d.text((60, y), head, font=fh, fill=MUTED)
    y += 44
    for ln in lines:
        d.text((60, y), ln, font=fn, fill=TEXT)
        y += 38
    return img


def main() -> None:
    out = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else HERE / "out" / "Sarjy_Handout.pdf"
    out.parent.mkdir(parents=True, exist_ok=True)
    pages = []
    with tempfile.TemporaryDirectory() as tmp:
        for sc in scene_catalog():
            meta = HERE / "slides" / f"{sc['cls']}.json"
            if not meta.exists():
                raise SystemExit(f"missing {meta}: render {sc['cls']} first")
            held = [s for s in json.loads(meta.read_text())["slides"] if not s.get("auto_next")]
            for i, st in enumerate(held, 1):
                frame = last_frame(HERE / (st.get("src") or st["file"]), Path(tmp) / f"{sc['cls']}_{i}.png")
                head = f"{sc['num']} · {sc['title']}  ({i}/{len(held)})"
                pages.append(page(frame, head, (st.get("notes") or "").strip()))
    pages[0].save(out, save_all=True, append_images=pages[1:], resolution=150)
    print(f"wrote {out}: {len(pages)} pages")


if __name__ == "__main__":
    main()
