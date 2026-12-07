"""Silent, self-timed MP4 of the whole deck: each step video held on its last frame for its spoken length.

Usage: .venv/bin/python make_mp4.py  ->  ../out/Sarjy_Presentation.mp4
"""

import subprocess
import tempfile
from pathlib import Path

from make_html import HERE, scene_catalog, scene_slides, step_seconds


def duration(video: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(out.stdout.strip())


def main() -> None:
    out = HERE.parent / "out" / "Sarjy_Presentation.mp4"
    with tempfile.TemporaryDirectory() as tmp:
        parts = []
        for sc in scene_catalog():
            meta = HERE / "slides" / f"{sc['cls']}.json"
            if not meta.exists():
                continue
            for st in scene_slides(meta):
                video = HERE / (st.get("src") or st["file"])
                hold = max(step_seconds(video, (st.get("notes") or "").strip()) - duration(video), 0.0)
                part = Path(tmp) / f"{len(parts):03d}.mp4"
                subprocess.run(
                    [
                        "ffmpeg", "-loglevel", "error", "-y", "-i", str(video),
                        "-vf", f"tpad=stop_mode=clone:stop_duration={hold:.2f},fps=30,format=yuv420p",
                        "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", str(part),
                    ],
                    check=True,
                )  # fmt: skip
                parts.append(part)
        lst = Path(tmp) / "list.txt"
        lst.write_text("".join(f"file '{p}'\n" for p in parts))
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(lst),
                "-c",
                "copy",
                str(out),
            ],
            check=True,
        )
    print(f"{out.name}: {len(parts)} steps, {duration(out):.0f} s")


if __name__ == "__main__":
    main()
