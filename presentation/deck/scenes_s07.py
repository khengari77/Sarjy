"""Scenes 7-8: one turn before, and the surgery that removed the waiting. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

import json
from pathlib import Path

from common import *  # noqa: F403

DATA = json.loads((Path(__file__).parent / "data" / "improvement.json").read_text())
EOT = DATA["stages"][0]["display"]  # end-of-turn wait
LEDGER = DATA["stages"][1]["display"]  # model waited for the budget ledger
TURN = DATA["stages"][2]["display"]  # turn/start seen by the worker
TYPICAL = DATA["display"]

# Five lifelines of the owner's sequence diagram.
LANE_X = {"Browser": -5.2, "LiveKit": -2.6, "Worker": 0.0, "API": 2.6, "Providers": 5.2}
LANE_NAMES = ("Browser", "LiveKit", "Worker", "API", "Providers")
ROW_TOP, ROW_STEP = 1.85, 0.33


def _y(i):
    return ROW_TOP - (i - 1) * ROW_STEP


def _pill(name):
    t = T(name, 15, TEXT, SEMIBOLD)
    box = RoundedRectangle(
        width=t.width + 0.48,
        height=0.36,
        corner_radius=0.18,
        fill_color=ELEV,
        fill_opacity=1,
        stroke_color=LINE,
        stroke_width=1.2,
    )
    t.move_to(box)
    return VGroup(box, t)


def _frame():
    pills = VGroup(*[_pill(name).move_to([LANE_X[name], 2.4, 0]) for name in LANE_NAMES])
    lines = VGroup(
        *[
            DashedLine(
                [LANE_X[name], 2.1, 0],
                [LANE_X[name], -2.5, 0],
                stroke_color=LINE,
                stroke_width=1.2,
                dash_length=0.07,
            )
            for name in LANE_NAMES
        ]
    )
    return VGroup(lines, pills)


def _arrow(x1, x2, y, colour, width=2.2):
    return Arrow(
        [x1, y, 0],
        [x2, y, 0],
        buff=0,
        color=colour,
        stroke_width=width,
        tip_length=0.11,
        max_tip_length_to_length_ratio=0.08,
    )


def _dotted_arrow(x1, x2, y, colour, width=2.0):
    d = 1 if x2 > x1 else -1
    line = DashedLine(
        [x1, y, 0],
        [x2 - d * 0.11, y, 0],
        stroke_color=colour,
        stroke_width=width,
        dash_length=0.09,
    )
    tip = Triangle(fill_color=colour, fill_opacity=1, stroke_width=0).scale(0.065)
    tip.rotate(-PI / 2 if d > 0 else PI / 2)
    tip.move_to([x2 - d * 0.05, y, 0])
    return VGroup(line, tip)


def _bar(x, y_top, y_bot, colour, width=0.10):
    r = RoundedRectangle(
        width=width,
        height=abs(y_top - y_bot),
        corner_radius=width / 2,
        fill_color=colour,
        fill_opacity=1,
        stroke_width=0,
    )
    r.move_to([x, (y_top + y_bot) / 2, 0])
    return r


def _above(text, x, y, colour, size=15, weight=MEDIUM, line_spacing=0.95):
    return T(text, size, colour, weight, line_spacing=line_spacing).move_to([x, y + 0.115, 0])


def _dur(text, colour, y=0.0, x=6.35, size=14):
    c = chip(text, colour, size=size, padx=0.2, pady=0.05)
    c.move_to([x, y, 0], aligned_edge=RIGHT)
    return c


def _msg(a, b, y, colour, label, size=15, label_x=None):
    """One solid message arrow with its label above the line."""
    x1, x2 = LANE_X[a], LANE_X[b]
    arrow = _arrow(x1, x2, y, colour)
    if label_x is None:
        label_x = (x1 + x2) / 2
    lab = _above(label, label_x, y, colour, size)
    return {
        "kind": "arrow",
        "y": y,
        "colour": colour,
        "group": VGroup(arrow, lab),
        "arrow": arrow,
        "label": lab,
        "arrow_label": lab,
        "bar": None,
        "bar_label": None,
        "chip": None,
        "extra": VGroup(lab),
    }


def _self(lane, y, colour, label, size=15, chip_text=None, side="right", top=0.11, bottom=-0.16):
    """A self-wait on one lifeline: activation bar, label and optional chip."""
    x = LANE_X[lane]
    bar = _bar(x, y + top, y + bottom, colour)
    lab = T(label, size, colour, MEDIUM, line_spacing=0.95)
    extras = VGroup(lab)
    c = None
    if chip_text:
        c = chip(chip_text, colour, size=14, padx=0.2, pady=0.05)
        pair = VGroup(lab, c).arrange(RIGHT, buff=0.15)
        if side == "left":
            pair.move_to([x - 0.22, y, 0], aligned_edge=RIGHT)
        else:
            pair.move_to([x + 0.22, y, 0], aligned_edge=LEFT)
        extras = VGroup(lab, c)
    elif side == "left":
        lab.move_to([x - 0.22, y, 0], aligned_edge=RIGHT)
    else:
        lab.move_to([x + 0.22, y, 0], aligned_edge=LEFT)
    return {
        "kind": "self",
        "y": y,
        "colour": colour,
        "group": VGroup(bar, *extras),
        "arrow": None,
        "label": lab,
        "arrow_label": None,
        "bar": bar,
        "bar_label": None,
        "chip": c,
        "extra": extras,
    }


def _progress():
    line = Line([-6.25, 1.95, 0], [-6.25, 1.90, 0], stroke_color=ACCENT_T, stroke_width=2.6)
    label = T(
        f"{TYPICAL['typical_before']} typical (first production bucket)", 14, MUTED
    )  # src: display.typical_before
    label.rotate(PI / 2).move_to([-5.95, -0.5, 0])
    return line, label


def _caption():
    return T("waits measured at different times; they do not add up", 14, MUTED).move_to(
        [0.2, -2.29, 0], aligned_edge=LEFT
    )


def _before_parts():
    """The before diagram, built once and shared by both scenes."""
    frame = _frame()
    rows = []

    # 1 - the user's voice enters through LiveKit
    rows.append(_msg("Browser", "Worker", _y(1), HEAR, "your voice"))

    # 2 - wait for silence (the end-of-speech wait)
    rows.append(_self("Worker", _y(2), HEAR, "wait for silence", chip_text=EOT["before"]))

    # 3 - turn start and its database queries
    y3 = _y(3)
    r = _msg("Worker", "API", y3, REMEMBER, "turn start")
    bar = _bar(LANE_X["API"], y3 + 0.10, y3 - 0.17, REMEMBER)
    blabel = T("12 database queries", 14, REMEMBER, MEDIUM).move_to(
        [LANE_X["API"] + 0.15, y3, 0], aligned_edge=LEFT
    )  # src: research/04-before-after-flow.md / turn/start 12 SQL statements
    c = _dur(TURN["before"], REMEMBER, y=y3)
    r["group"] = VGroup(r["arrow"], r["label"], bar, blabel, c)
    r["bar"], r["bar_label"], r["chip"] = bar, blabel, c
    r["extra"] = VGroup(r["label"], blabel, c)
    rows.append(r)

    # 4 - the context comes back
    rows.append(_msg("API", "Worker", _y(4), REMEMBER, "context"))

    # 5-6 - the command waits for the inline classifier, then the answer returns
    y5, y6 = _y(5), _y(6)
    r = _msg("Worker", "API", y5, THINK, "command")
    cbar = _bar(LANE_X["API"], y5 + 0.08, y6 - 0.08, THINK, width=0.12)
    clabel = T("classifier called inline", 14, THINK, MEDIUM).move_to(
        [LANE_X["API"] + 0.15, (y5 + y6) / 2, 0], aligned_edge=LEFT
    )
    r["group"] = VGroup(r["arrow"], r["label"], cbar, clabel)
    r["bar"], r["bar_label"] = cbar, clabel
    r["extra"] = VGroup(r["label"], clabel)
    rows.append(r)

    r = _msg("API", "Worker", y6, THINK, "answer")
    c = _dur("about 1 s", THINK, y=y6)  # src: research/07-latency-pr-audit.md / #241 /command 900-1400 ms
    r["group"].add(c)
    r["chip"], r["extra"] = c, VGroup(r["label"], c)
    rows.append(r)

    # 7 - the model waits for the budget ledger
    r = _msg("Worker", "API", _y(7), MUTED, "reserve budget (model)")
    c = _dur(LEDGER["before"], MUTED, y=_y(7))
    r["group"].add(c)
    r["chip"], r["extra"] = c, VGroup(r["label"], c)
    rows.append(r)

    # 8-9 - the model request and its first words
    rows.append(_msg("Worker", "Providers", _y(8), THINK, "model request"))
    rows.append(_msg("Providers", "Worker", _y(9), THINK, "first words"))

    # 10 - every 64 characters wait for another speech reservation
    rows.append(
        _msg(
            "Worker",
            "API",
            _y(10),
            MUTED,
            "reserve budget (speech) every 64 characters",
            size=14,
        )
    )  # src: research/04-before-after-flow.md / first 64 chars

    # 11-12 - speech, and its audio back
    rows.append(_msg("Worker", "Providers", _y(11), SPEAK, "speech"))
    rows.append(_msg("Providers", "Worker", _y(12), SPEAK, "audio"))

    # 13 - first sound
    rows.append(_msg("Worker", "Browser", _y(13), SPEAK, "first sound"))

    progress, progress_label = _progress()
    caption = _caption()
    return {
        "frame": frame,
        "rows": rows,
        "progress": progress,
        "progress_label": progress_label,
        "caption": caption,
        "all": VGroup(frame, *[row["group"] for row in rows], progress, progress_label, caption),
    }


def _after_parts():
    """The current flow, drawn clean for the final frame."""
    frame = _frame()
    rows = []

    rows.append(_msg("Browser", "Worker", _y(1), HEAR, "your voice (microphone)"))
    rows.append(
        _self(
            "Worker",
            _y(2),
            HEAR,
            "end of turn decided\n(voice activity + turn detector)",
            size=14,
            side="left",
        )
    )  # src: research/04-before-after-flow.md / EOT
    rows.append(_msg("Worker", "API", _y(3), REMEMBER, "turn start {request id, text}"))

    y4 = _y(4)
    bar = _bar(LANE_X["API"], y4 + 0.22, y4 - 0.11, REMEMBER)
    lab = T("write user turn, read context, compile snapshot", 14, REMEMBER, MEDIUM)
    lab.move_to([LANE_X["API"] - 0.15, y4, 0], aligned_edge=RIGHT)
    rows.append(
        {
            "kind": "self",
            "y": y4,
            "colour": REMEMBER,
            "group": VGroup(bar, lab),
            "arrow": None,
            "label": lab,
            "arrow_label": None,
            "bar": bar,
            "bar_label": None,
            "chip": None,
            "extra": VGroup(lab),
        }
    )
    rows.append(_msg("API", "Worker", _y(5), REMEMBER, "{turn id, context}"))
    rows.append(_msg("Worker", "API", _y(6), MUTED, "reserve (started at the turn hook)"))
    rows.append(
        _msg(
            "Worker",
            "Providers",
            _y(7),
            THINK,
            "model stream (first event within 2.5 s)",
            size=14,
        )
    )  # src: research/04-before-after-flow.md / #244 fallback after 2.5 s
    rows.append(_msg("Providers", "Worker", _y(8), THINK, "text chunks"))
    rows.append(
        _msg(
            "Worker",
            "API",
            _y(9),
            MUTED,
            "reserve (speech characters, before forwarding)",
            size=14,
        )
    )
    rows.append(_msg("Worker", "Browser", _y(10), SPEAK, "synthesized audio (via LiveKit)", size=14))
    rows.append(_msg("Worker", "API", _y(11), MUTED, "finalize"))

    y12 = _y(12)
    metrics = _dotted_arrow(LANE_X["Worker"], LANE_X["API"], y12, MUTED)
    mlabel = _above("metrics", 1.3, y12, MUTED, 14)
    rows.append(
        {
            "kind": "arrow",
            "y": y12,
            "colour": MUTED,
            "group": VGroup(metrics, mlabel),
            "arrow": metrics,
            "label": mlabel,
            "arrow_label": mlabel,
            "bar": None,
            "bar_label": None,
            "chip": None,
            "extra": VGroup(mlabel),
        }
    )

    return {"frame": frame, "rows": rows, "all": VGroup(frame, *[row["group"] for row in rows])}


def _chrome(self):
    """The shared header, with the long one-line title kept clear of the minimap."""
    header = Deck.chrome(self)
    if len(header) > 1:
        t = header[1]
        t.scale_to_fit_width(min(t.width, 7.2))
        t.next_to(header[0], DOWN, buff=0.18, aligned_edge=LEFT)
    if hasattr(self, "mm"):
        self.mm.move_to([W / 2 - 2.35, H / 2 - 0.7, 0])
    return header


def _banner(pct=None, level=None, note="", colour=TEXT):
    items = []
    if pct:
        items.append(T(pct, 34, colour, BOLD))
    if level:
        items.append(evidence_mark(level, 20))
    if note:
        items.append(T(note, 18, TEXT, MEDIUM) if isinstance(note, str) else note)
    g = VGroup(*items).arrange(RIGHT, buff=0.22)
    g.move_to([-6.2, -2.5, 0], aligned_edge=LEFT)
    return g


class S07Before(Deck):
    NUM = None  # retired in the v2 flow (see SCENE_PLAN.md)
    ACT = "III · What changed since 19 Nov"
    TITLE = "One turn, before: every step waited for the one before"
    LIT = ("Browser", "LiveKit", "Worker", "API", "Providers")
    chrome = _chrome

    def _draw_rows(self, rows):
        for row in rows:
            anims = []
            if row.get("arrow") is not None:
                anims.append(GrowArrow(row["arrow"], run_time=0.34))
            if row.get("bar") is not None:
                anims.append(GrowFromEdge(row["bar"], UP, run_time=0.34))
            if len(row.get("extra", VGroup())):
                anims.append(FadeIn(row["extra"], shift=UP * 0.03, run_time=0.34))
            self.play(*anims)
            self._pulse(row)

    def _pulse(self, row):
        target = row.get("bar") or row.get("chip")
        if target is None:
            return
        halo = SurroundingRectangle(
            target, buff=0.05, corner_radius=0.08, color=row["colour"], stroke_width=5
        ).set_opacity(0)
        self.add(halo)
        self.play(halo.animate.set_stroke(opacity=0.55), run_time=0.10)
        self.play(halo.animate.set_stroke(opacity=0.0), run_time=0.26)
        self.remove(halo)

    def build(self):
        self.begin_beat()
        p = _before_parts()
        rows = p["rows"]
        self.play(FadeIn(p["frame"]), run_time=0.8)
        self.add(p["progress"])
        self.wait(1.0)

        # Step 1: lanes and the first half of the turn.
        self._draw_rows(rows[:6])
        self.play(
            p["progress"].animate.put_start_and_end_on([-6.25, 1.95, 0], [-6.25, _y(6) - 0.08, 0]),
            run_time=0.5,
        )
        self.wait(14.0)
        self.step(
            notes="The turn starts only after the silence, the database work and the classifier. "
            "Each step waited for the one before it."
        )

        # Step 2: the waits around the model.
        self._draw_rows(rows[6:9])
        self.play(
            p["progress"].animate.put_start_and_end_on([-6.25, 1.95, 0], [-6.25, _y(9) - 0.08, 0]),
            run_time=0.5,
        )
        self.wait(12.0)
        self.step(notes="The model itself waits for its budget reservation before it can be asked.")

        # Step 3: speech, first sound, and the scale of the whole wait.
        self._draw_rows(rows[9:])
        self.play(
            p["progress"].animate.put_start_and_end_on([-6.25, 1.95, 0], [-6.25, _y(13) - 0.08, 0]),
            run_time=0.5,
        )
        end_dot = Dot([-6.25, _y(13) - 0.08, 0], radius=0.05, color=ACCENT_T)
        self.play(
            FadeIn(end_dot),
            FadeIn(p["progress_label"]),
            FadeIn(p["caption"]),
            run_time=0.6,
        )
        self.wait(12.0)
        self.sowhat("Each arrow waited for the one before it.")


class S08Surgery(Deck):
    NUM = None  # retired in the v2 flow (see SCENE_PLAN.md)
    ACT = "III · What changed since 19 Nov"
    TITLE = "One turn, after: we stopped waiting for what was not needed yet"
    LIT = ("Browser", "LiveKit", "Worker", "API", "Providers")
    chrome = _chrome

    def build(self):
        self.begin_beat()
        p = _before_parts()
        rows = p["rows"]
        dim = p["all"]
        dim.set_opacity(0.0)
        self.add(dim)
        self.play(dim.animate.set_opacity(0.4), run_time=0.8)
        self.wait(0.8)

        # ---- (1) end-of-turn wait: 580 -> 390 ms, -32%, A -------------------
        r2 = rows[1]
        new_bar = _bar(LANE_X["Worker"], _y(2) + 0.11, _y(2) - 0.07, HEAR, width=0.12)
        new_chip = chip(EOT["after"], HEAR, size=14, padx=0.2, pady=0.05)
        new_chip.move_to(r2["chip"].get_center())
        self.play(r2["group"].animate.set_opacity(1.0), run_time=0.4)
        self.play(Transform(r2["bar"], new_bar), Transform(r2["chip"], new_chip), run_time=0.8)
        halo = SurroundingRectangle(r2["bar"], buff=0.05, corner_radius=0.08, color=HEAR, stroke_width=5).set_opacity(0)
        self.add(halo)
        self.play(halo.animate.set_stroke(opacity=0.6), run_time=0.12)
        self.play(halo.animate.set_stroke(opacity=0.0), run_time=0.3)
        self.remove(halo)
        self.play(
            FadeOut(p["progress"]),
            FadeOut(p["progress_label"]),
            FadeOut(p["caption"]),
            run_time=0.45,
        )
        banner = _banner(f"-{EOT['reduction_pct']}%", "A", "end-of-turn wait", HEAR)
        self.play(FadeIn(banner, shift=UP * 0.08), run_time=0.5)
        self.wait(6.0)
        self.step(
            notes="We made the end-of-turn wait configurable and shorter: about 580 to 390 milliseconds, "
            "32 percent less."
        )

        # ---- (2) turn start: 12 -> 3 queries, 800 -> 580 ms, -27%, B --------
        r3 = rows[2]
        new_blabel = T("3 queries", 14, REMEMBER, MEDIUM).move_to(
            r3["bar_label"].get_left(), aligned_edge=LEFT
        )  # src: research/04-before-after-flow.md / turn/start 3 SQL statements
        new_chip = chip(TURN["after"], REMEMBER, size=14, padx=0.2, pady=0.05)
        new_chip.move_to(r3["chip"].get_center())
        self.play(r3["group"].animate.set_opacity(1.0), run_time=0.4)
        self.play(
            Transform(r3["bar_label"], new_blabel),
            Transform(r3["chip"], new_chip),
            run_time=0.8,
        )
        note = VGroup(T("turn start", 18, TEXT, MEDIUM), T("definitions differ", 14, MUTED)).arrange(RIGHT, buff=0.18)
        old_banner = banner
        banner = _banner(f"-{TURN['reduction_pct']}%", "B", note, REMEMBER)
        self.play(FadeOut(old_banner), FadeIn(banner, shift=UP * 0.08), run_time=0.5)
        self.wait(6.5)
        self.step(
            notes="Turn start now writes three rows instead of twelve. The two measurements define the "
            "stage differently, so we flag that."
        )

        # ---- (3) classifier and command run alongside the model ------------
        # The model request takes the top of the parallel band; the command and
        # its classifier answer sit underneath it, so the model starts first.
        target = {4: 0.20, 5: -0.13, 6: -0.46, 7: 0.53, 8: -0.79}
        self.play(
            rows[6]["group"].animate.shift(UP * (target[6] - rows[6]["y"])).set_opacity(1.0),
            run_time=0.5,
        )
        self.play(
            *[rows[i]["group"].animate.shift(UP * (target[i] - rows[i]["y"])).set_opacity(1.0) for i in (4, 5, 7, 8)],
            run_time=1.0,
        )
        for i, ty in target.items():
            rows[i]["y"] = ty

        parallel = VGroup(
            DashedLine(
                [-0.55, 0.64, 0],
                [-0.55, -0.90, 0],
                stroke_color=THINK,
                stroke_width=2.0,
                dash_length=0.07,
            ),
            T("parallel", 14, THINK, MEDIUM).rotate(PI / 2).move_to([-0.80, -0.13, 0]),
        )
        old_banner = banner
        banner = _banner(None, None, "the model starts before the classifier answers", THINK)
        self.play(FadeIn(parallel), FadeOut(old_banner), FadeIn(banner, shift=UP * 0.08), run_time=0.6)
        self.wait(7.0)
        self.step(
            notes="The classifier and the model now run together; the model stream starts before the command returns."
        )

        # ---- (4) the model no longer waits for the ledger ------------------
        r7 = rows[6]
        strike = Line([-0.10, -0.39, 0], [2.72, -0.53, 0], stroke_color=ERROR, stroke_width=3.0)
        self.play(r7["group"].animate.set_opacity(0.28), Create(strike), run_time=0.6)

        prepay_line = _dotted_arrow(LANE_X["Worker"], LANE_X["API"], 1.42, MUTED)
        prepay_label = T("prepay, not awaited", 14, MUTED, MEDIUM)
        prepay_chip = chip(f"{LEDGER['before']} to {LEDGER['after']}", MUTED, size=14, padx=0.2, pady=0.05)
        prepay_note = VGroup(prepay_label, prepay_chip).arrange(RIGHT, buff=0.16)
        prepay_note.move_to([4.55, 1.54, 0])
        old_banner = banner
        banner = _banner(f"-{LEDGER['reduction_pct']}%", "B", "model does not wait for the ledger", MUTED)
        self.play(
            FadeIn(prepay_line),
            FadeIn(prepay_note, shift=UP * 0.06),
            FadeOut(old_banner),
            FadeIn(banner, shift=UP * 0.08),
            run_time=0.8,
        )
        self.wait(6.5)
        self.step(
            notes="The reservation is fired at the turn hook and never awaited. The model call no longer "
            "waits for the ledger."
        )

        # ---- (5) prepaid speech, metrics after the answer, then the clean flow
        r10 = rows[9]
        speech_note = chip("speech is prepaid", SPEAK, size=16, padx=0.28, pady=0.08)
        speech_note.move_to([1.3, r10["y"], 0])
        old_banner = banner
        banner = _banner(None, None, "speech is prepaid", SPEAK)
        self.play(
            r10["group"].animate.set_opacity(0.0),
            FadeIn(speech_note, shift=UP * 0.04),
            FadeOut(old_banner),
            FadeIn(banner, shift=UP * 0.08),
            run_time=0.7,
        )
        self.wait(2.0)

        metrics_y = -2.38
        metrics = _dotted_arrow(LANE_X["Worker"], LANE_X["API"], metrics_y, MUTED)
        metrics_label = _above("after the answer", 1.3, metrics_y, MUTED, 14)
        metrics_tag = T("metrics", 14, MUTED).move_to([LANE_X["API"] + 0.35, metrics_y, 0], aligned_edge=LEFT)
        old_banner = banner
        self.play(
            FadeIn(metrics),
            FadeIn(metrics_label),
            FadeIn(metrics_tag),
            FadeOut(old_banner),
            run_time=0.7,
        )
        self.wait(2.5)

        # ---- final clean frame: the current flow ---------------------------
        work = VGroup(
            p["all"],
            parallel,
            strike,
            prepay_line,
            prepay_note,
            speech_note,
            metrics,
            metrics_label,
            metrics_tag,
        )
        self.play(FadeOut(work, shift=DOWN * 0.15), run_time=0.7)

        q = _after_parts()
        self.play(FadeIn(q["frame"]), run_time=0.5)
        for row in q["rows"]:
            self.play(FadeIn(row["group"], shift=UP * 0.02), run_time=0.13)
        self.wait(1.5)

        tile = card(2.95, 1.3, fill=ELEV, stroke=LINE, r=0.18).move_to([4.55, -1.55, 0])
        t1 = T("typical wait", 14, MUTED).move_to([4.55, -1.18, 0])
        t2 = T(f"-{TYPICAL['typical_faster_pct']}%", 44, ACCENT_T, BOLD).move_to(
            [4.55, -1.55, 0]
        )  # src: data/improvement.json / display.typical_faster_pct
        t3 = T(f"{TYPICAL['typical_before']} to {TYPICAL['typical_now']}", 22, TEXT, SEMIBOLD).move_to(
            [4.55, -1.90, 0]
        )  # src: data/improvement.json / display.typical_before, typical_now
        ev = evidence_mark("B", 14).move_to([5.8, -1.05, 0])
        bucket = chip("first production bucket vs a scripted run", MUTED, size=14, padx=0.2, pady=0.06)
        bucket.move_to([4.35, -2.37, 0])
        self.play(FadeIn(tile), FadeIn(t1), FadeIn(t2, scale=0.9), FadeIn(t3), FadeIn(ev), run_time=0.8)
        self.play(FadeIn(bucket), run_time=0.5)
        self.sowhat("Most of the gain came from no longer waiting for things that were not needed yet.")
