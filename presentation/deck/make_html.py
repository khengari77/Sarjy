"""Build the Sarjy deck as ONE self-contained HTML file (no network, no reveal.js).

    uv run python make_html.py [--auto] [--out PATH] [SceneClass ...]

Reads slides/<Scene>.json (written by manim-slides when each scene renders) and embeds every step video as base64.
Exactly one step video is visible at a time. A step plays once and holds on its last frame until you advance.

Keys:  Right / Space / Enter / click = next step     Left / Backspace = previous step     Home = first step
       G = scene grid (jump)     P = presenter view (notes in a separate window; share only this tab)     A = auto-timed mode (plays on by itself)     T = clock
       F = fullscreen            L = open the site link (last scene)

Scene order, number and title are read from the scene classes (NUM, TITLE) in scenes_*.py. The closing card's
clickable box comes from `LINK_BOX` and `SITE` in scenes_s15.py (frame units, converted to percent).
A plain-text presenter script (every step's note, in order) is written next to the HTML.
"""

from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
FRAME_W, FRAME_H = 8 * 16 / 9, 8.0


def _class_attr(path: Path, cls: str, attr: str) -> str:
    """For a TITLE built from data (an f-string), import the scene module and read the class attribute."""
    import importlib.util

    sys.path.insert(0, str(HERE))
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return str(getattr(getattr(mod, cls), attr, cls))


def scene_slides(meta: Path) -> list[dict]:
    """A scene's steps, without the empty tail that Deck.construct's closing wait(1.2) leaves after the last hold."""
    slides = json.loads(meta.read_text())["slides"]
    last = slides[-1] if slides else None
    if len(slides) > 1 and last and not last.get("notes") and duration(HERE / (last.get("src") or last["file"])) < 1.3:
        slides = slides[:-1]
    return slides


def scene_catalog() -> list[dict]:
    """Every `class SxxName(Deck)` with its NUM and TITLE, ordered by NUM."""
    found = []
    for path in sorted(HERE.glob("scenes_*.py")):
        text = path.read_text()
        for m in re.finditer(r"^class (\w+)\(Deck\):\n(.*?)(?=^class |\Z)", text, re.S | re.M):
            body = m.group(2)
            num = re.search(r"^\s+NUM = (\d+)", body, re.M)
            title = re.search(r'^\s+TITLE = "(.*?)"', body, re.M)
            act = re.search(r'^\s+ACT = "(.*?)"', body, re.M)
            if num:
                found.append(
                    {
                        "cls": m.group(1),
                        "num": int(num.group(1)),
                        "title": title.group(1) if title else _class_attr(path, m.group(1), "TITLE"),
                        "act": act.group(1) if act else "",
                    }
                )
    return sorted(found, key=lambda s: s["num"])


def link_info() -> dict | None:
    path = HERE / "scenes_s15.py"
    if not path.exists():
        return None
    text = path.read_text()
    box = re.search(r"^LINK_BOX = \(([^)]*)\)", text, re.M)
    site = re.search(r'^SITE = "(.*?)"', text, re.M)
    if not (box and site):
        return None
    cx, cy, w, h = (float(v) for v in box.group(1).split(","))
    return {
        "url": site.group(1),
        "left": (cx - w / 2 + FRAME_W / 2) / FRAME_W * 100,
        "top": (FRAME_H / 2 - (cy + h / 2)) / FRAME_H * 100,
        "width": w / FRAME_W * 100,
        "height": h / FRAME_H * 100,
    }


PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sarjy: where the pause goes</title>
<style>
  :root { --bg:#0e0f12; --panel:#1c1f24; --text:#f2f3f5; --muted:#aeb3bc; --accent:#9a74f7; --accent-t:#baa7ff; }
  html, body { margin:0; height:100%; overflow:hidden; background:var(--bg); color:var(--text);
    font:14px/1.4 Inter, system-ui, sans-serif; }
  #frame { position:absolute; left:50%; top:50%; transform:translate(-50%,-50%);
    width:min(100vw, calc(100vh * 16 / 9)); aspect-ratio:16/9; background:var(--bg); }
  video { position:absolute; inset:0; width:100%; height:100%; display:none; }
  video.on { display:block; }
  #site { position:absolute; display:none; border-radius:12px; outline-offset:3px; cursor:pointer; z-index:5; }
  #site.on { display:block; }
  #site:hover, #site:focus-visible { outline:3px solid var(--accent-t); background:rgba(186,167,255,.08); }
  #bar { position:fixed; left:0; right:0; bottom:0; height:4px; background:rgba(255,255,255,.08); z-index:20; }
  #bar i { display:block; height:100%; width:0; background:var(--accent-t); transition:width .25s; }
  #hud { position:fixed; right:12px; bottom:10px; z-index:20; color:var(--muted); font-size:12px; opacity:.75; text-align:right; pointer-events:none; }
  #grid { position:fixed; inset:0; z-index:30; display:none; background:rgba(14,15,18,.97); padding:4vh 6vw; overflow:auto; }
  #grid.on { display:block; }
  #grid h2 { margin:0 0 16px; font-size:20px; color:var(--accent-t); }
  #grid .cells { display:grid; grid-template-columns:repeat(auto-fill, minmax(260px,1fr)); gap:12px; }
  #grid button { text-align:left; background:var(--panel); color:var(--text); border:1px solid #3d424b; border-radius:12px;
    padding:12px 14px; font:inherit; cursor:pointer; }
  #grid button:hover, #grid button:focus-visible { border-color:var(--accent-t); outline:none; }
  #grid small { display:block; color:var(--muted); margin-bottom:4px; }
  #toast { position:fixed; left:50%; top:16px; transform:translateX(-50%); z-index:40; background:var(--panel);
    border:1px solid #3d424b; border-radius:999px; padding:6px 16px; display:none; }
  #toast.on { display:block; }
</style>
</head>
<body>
<div id="frame"><a id="site" aria-label="Open the Sarjy site"></a></div>
<div id="bar"><i></i></div>
<div id="hud"></div>
<div id="grid"><h2>Scenes (click to jump, G to close)</h2><div class="cells"></div></div>
<div id="toast"></div>
<script>
const STEPS = __STEPS__;     // [{scene, num, title, act, notes, auto, last, b64}]
const SCENES = __SCENES__;   // [{num, title, act, first}]
const LINK = __LINK__;       // {url, left, top, width, height} or null
const frame = document.getElementById("frame"), site = document.getElementById("site");
const hud = document.getElementById("hud"), grid = document.getElementById("grid");
const bar = document.querySelector("#bar i"), toast = document.getElementById("toast");
const vids = STEPS.map((s) => {
  const bytes = Uint8Array.from(atob(s.b64), (c) => c.charCodeAt(0));
  s.b64 = null;
  const v = document.createElement("video");
  v.src = URL.createObjectURL(new Blob([bytes], { type: "video/mp4" }));
  v.muted = true; v.playsInline = true; v.preload = "auto";
  frame.insertBefore(v, site);
  return v;
});
let cur = -1, autoMode = false, showClock = false, timer = null, t0 = null;

if (LINK) {
  site.href = LINK.url;
  Object.assign(site.style, { left: LINK.left + "%", top: LINK.top + "%", width: LINK.width + "%", height: LINK.height + "%" });
}
function say(t) { toast.textContent = t; toast.classList.add("on"); clearTimeout(say.h); say.h = setTimeout(() => toast.classList.remove("on"), 1400); }
function clock() {
  if (!showClock || t0 === null) return "";
  const s = Math.floor((Date.now() - t0) / 1000);
  return " · " + String(Math.floor(s / 60)).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0");
}
function paint() {
  const s = STEPS[cur];
  hud.textContent = "scene " + s.num + " / " + SCENES.length + " · step " + (cur + 1) + " / " + STEPS.length + (autoMode ? " · auto" : "") + clock();
  bar.style.width = ((cur + 1) / STEPS.length * 100) + "%";
  paintPresenter();
  site.classList.toggle("on", !!LINK && s.last && s.num === SCENES[SCENES.length - 1].num);
}
function show(i) {
  i = Math.max(0, Math.min(STEPS.length - 1, i));
  clearTimeout(timer);
  if (cur >= 0) { vids[cur].pause(); vids[cur].classList.remove("on"); }
  cur = i;
  if (t0 === null) t0 = Date.now();
  const v = vids[i];
  v.currentTime = 0;
  v.classList.add("on");
  paint();
  v.play().catch(() => {});
}
vids.forEach((v, i) => v.addEventListener("ended", () => {
  if (i !== cur || i >= STEPS.length - 1) return;
  if (STEPS[i].auto || autoMode) timer = setTimeout(() => { if (i === cur) show(i + 1); }, STEPS[i].auto ? 0 : 3500);
}));
const next = () => show(cur + 1), prev = () => show(cur - 1);
// Presenter view: speaker notes live only in a separate window, never in this (shared) tab.
let pv = null;
const esc = (t) => String(t).replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);
function openPresenter() {
  if (pv && !pv.closed) { pv.focus(); return; }
  pv = window.open("", "sarjy-presenter", "popup,width=760,height=560");
  if (!pv) { say("Allow pop-ups to open the presenter view"); return; }
  pv.document.write('<!DOCTYPE html><title>Sarjy presenter</title><style>' +
    'body{margin:0;padding:24px 28px;background:#0e0f12;color:#f2f3f5;font:20px/1.55 Inter,system-ui,sans-serif}' +
    '#h{color:#aeb3bc;font-size:15px;display:flex;justify-content:space-between}#t{color:#baa7ff;font-size:22px;font-weight:600;margin:6px 0 14px}' +
    '#n{white-space:pre-wrap;min-height:40vh}#n:empty:after{content:"(no note on this step)";color:#737a86}' +
    '#x{margin-top:18px;padding-top:12px;border-top:1px solid #3d424b;color:#aeb3bc;font-size:15px}</style>' +
    '<div id="h"><span id="s"></span><span id="c"></span></div><div id="t"></div><div id="n"></div><div id="x"></div>');
  pv.document.close();
  pv.addEventListener("keydown", (e) => { if (e.key !== "p" && e.key !== "P") window.dispatchEvent(new KeyboardEvent("keydown", { key: e.key })); e.preventDefault(); });
  paintPresenter();
}
function paintPresenter() {
  if (!pv || pv.closed || cur < 0) return;
  const s = STEPS[cur], d = pv.document, n = STEPS[cur + 1];
  const el = Math.floor((Date.now() - (t0 || Date.now())) / 1000);
  d.getElementById("s").textContent = "scene " + s.num + " / " + SCENES.length + " · step " + (cur + 1) + " / " + STEPS.length + (s.auto ? " · plays on" : " · waits for click");
  d.getElementById("c").textContent = String(Math.floor(el / 60)).padStart(2, "0") + ":" + String(el % 60).padStart(2, "0");
  d.getElementById("t").textContent = s.num + " · " + s.title;
  d.getElementById("n").innerHTML = esc(s.notes || "");
  d.getElementById("x").textContent = !n ? "Last step." : n.num !== s.num ? "Next: scene " + n.num + " · " + n.title : "Next: step " + (cur + 2) + " of this scene";
}
function openGrid() {
  const cells = grid.querySelector(".cells");
  if (!cells.children.length) SCENES.forEach((sc) => {
    const b = document.createElement("button");
    b.innerHTML = "<small>" + sc.num + " · " + sc.act + "</small>" + sc.title;
    b.onclick = () => { grid.classList.remove("on"); show(sc.first); };
    cells.appendChild(b);
  });
  grid.classList.toggle("on");
}
addEventListener("keydown", (e) => {
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  const k = e.key;
  if (grid.classList.contains("on")) { if (k === "g" || k === "G" || k === "Escape") grid.classList.remove("on"); return; }
  if (e.target === site && k === "Enter") return;
  if ([" ", "ArrowRight", "ArrowDown", "PageDown", "Enter"].includes(k)) { e.preventDefault(); next(); }
  else if (["ArrowLeft", "ArrowUp", "PageUp", "Backspace"].includes(k)) { e.preventDefault(); prev(); }
  else if (k === "Home") show(0);
  else if (k === "g" || k === "G") openGrid();
  else if (k === "p" || k === "P") openPresenter();
  else if (k === "t" || k === "T") { showClock = !showClock; paint(); }
  else if (k === "a" || k === "A") { autoMode = !autoMode; say(autoMode ? "Auto-timed mode on" : "Auto-timed mode off"); paint();
    if (autoMode && vids[cur].ended) next(); }
  else if (k === "f" || k === "F") document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen();
  else if ((k === "l" || k === "L") && LINK && site.classList.contains("on")) window.location.href = LINK.url;
});
addEventListener("click", (e) => { if (e.target === site || grid.contains(e.target)) return; next(); });
setInterval(() => { if (showClock && cur >= 0) paint(); paintPresenter(); }, 1000);
show(0);
</script>
</body>
</html>
"""


WPM = 140  # calm presenting pace


def duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(out.stdout.strip() or 0)


def step_seconds(video: Path, note: str) -> float:
    """A step lasts as long as its video or as long as reading its note aloud, whichever is longer."""
    return max(duration(video), len(note.split()) * 60 / WPM)


def clock(sec: float) -> str:
    return f"{int(sec // 60)}:{int(sec % 60):02d}"


def main() -> None:
    args = sys.argv[1:]
    auto = "--auto" in args
    out = HERE.parent / "out" / "Sarjy_Presenting.html"
    if "--out" in args:
        out = Path(args[args.index("--out") + 1])
    wanted = [a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or args[i - 1] != "--out")]
    catalog = [s for s in scene_catalog() if not wanted or s["cls"] in wanted]

    steps: list[dict] = []
    scenes: list[dict] = []
    script: list[str] = [
        f"# Sarjy: presenter script (generated from the step notes)\n\nTiming: each step lasts its video or its note "
        f"read at {WPM} words a minute, whichever is longer. Clock = time at the start of the scene.\n"
    ]
    elapsed = 0.0
    for sc in catalog:
        meta = HERE / "slides" / f"{sc['cls']}.json"
        if not meta.exists():
            print(f"skip {sc['cls']}: not rendered (no {meta.name})")
            continue
        data = {"slides": scene_slides(meta)}
        scenes.append({"num": sc["num"], "title": sc["title"], "act": sc["act"], "first": len(steps)})
        secs = [
            step_seconds(HERE / (st.get("src") or st["file"]), (st.get("notes") or "").strip()) for st in data["slides"]
        ]
        script.append(f"\n## Scene {sc['num']}: {sc['title']}  ({clock(elapsed)}, about {round(sum(secs))} s)\n")
        elapsed += sum(secs)
        for i, st in enumerate(data["slides"]):
            note = (st.get("notes") or "").strip()
            if note:
                script.append(f"- Step {i + 1}: {note}")
            steps.append(
                {
                    "scene": sc["cls"],
                    "num": sc["num"],
                    "title": sc["title"],
                    "act": sc["act"],
                    "notes": note,
                    "auto": auto and bool(st.get("auto_next")),
                    "last": i == len(data["slides"]) - 1,
                    "b64": base64.b64encode((HERE / (st.get("src") or st["file"])).read_bytes()).decode(),
                }
            )
    out.parent.mkdir(parents=True, exist_ok=True)
    page = (
        PAGE.replace("__STEPS__", json.dumps(steps).replace("</", "<\\/"))
        .replace("__SCENES__", json.dumps(scenes))
        .replace("__LINK__", json.dumps(link_info()))
    )
    out.write_text(page)
    script.append(f"\nTotal: about {clock(elapsed)}.")
    out.with_name("Sarjy_Presenter_Script.md").write_text("\n".join(script) + "\n")
    print(
        f"{out.name}: {len(scenes)} scenes, {len(steps)} steps, {out.stat().st_size / 1e6:.1f} MB, about {clock(elapsed)}"
    )


if __name__ == "__main__":
    main()
