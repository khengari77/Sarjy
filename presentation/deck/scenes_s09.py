"""Scene 9: the measured waterfall of one typical turn. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

import json
from pathlib import Path

import numpy as np
from common import *

DATA = {row["metric"]: row for row in json.loads((Path(__file__).parent / "data" / "phases.json").read_text())["rows"]}


def _ms(v):
    """Milliseconds rounded to the nearest 10, as text."""
    return f"{int(round(v / 10) * 10)} ms"


class S09Waterfall(Deck):
    NUM = None  # retired in the v2 flow (see SCENE_PLAN.md)
    ACT = "III · What changed since 19 Nov"
    TITLE = "Where one typical turn spends its time"
    LIT = ("Worker", "API", "Database", "Providers")

    def build(self):
        # ---- figures (data/phases.json; medians, with their 95% intervals) ----
        eot = DATA["eot"]  # src: data/phases.json / eot
        stt = DATA["stt"]  # src: data/phases.json / stt
        turn = DATA["turn_start_worker"]  # src: data/phases.json / turn_start_worker
        handler = DATA["turn_start_api_handler"]  # src: data/phases.json / turn_start_api_handler
        database = DATA["turn_start_db"]  # src: data/phases.json / turn_start_db
        outside = DATA["turn_start_outside_handler"]  # src: data/phases.json / turn_start_outside_handler
        model = DATA["model_first_chunk"]  # src: data/phases.json / model_first_chunk
        tts = DATA["tts_ttfb"]  # src: data/phases.json / tts_ttfb
        ttfa = DATA["ttfa"]  # src: data/phases.json / ttfa

        # ---- geometry: time runs left to right, 0-2000 ms ---------------------
        x0, x1, tmax = -2.2, 6.0, 2000  # axis range set by the brief
        scale = (x1 - x0) / tmax
        axis_y = 2.45
        rows = {"eot": 1.65, "turn": 0.75, "model": -0.15, "tts": -1.05}

        def X(t):
            return x0 + t * scale

        def bar(t_start, t_end, y, colour, height=0.32, fill=0.9, stroke=0):
            w = max((t_end - t_start) * scale, 0.02)
            r = RoundedRectangle(
                width=w,
                height=height,
                corner_radius=min(0.09, height / 2),
                fill_color=colour,
                fill_opacity=fill,
                stroke_color=colour,
                stroke_width=stroke,
            )
            r.move_to([X(t_start) + w / 2, y, 0])
            return r

        def whisker(t_start, stage, y, colour=TEXT):
            """95% interval of this stage's duration, drawn where its bar ends."""
            y_line = y - 0.22
            lo, hi = X(t_start + stage["p50_lo"]), X(t_start + stage["p50_hi"])
            g = VGroup(
                Line([lo, y_line, 0], [hi, y_line, 0], stroke_color=colour, stroke_width=2.0),
                Line([lo, y_line - 0.07, 0], [lo, y_line + 0.04, 0], stroke_color=colour, stroke_width=2.0),
                Line([hi, y_line - 0.07, 0], [hi, y_line + 0.04, 0], stroke_color=colour, stroke_width=2.0),
                Dot([X(t_start + stage["p50"]), y_line, 0], radius=0.027, color=colour),
            )
            g.set_opacity(0.9)
            return g

        def endpoint(t_start, row):
            return X(t_start + row["p50"])

        def label_row(text, y, colour):
            return T(text, 16, colour, MEDIUM).move_to([-2.4, y, 0], aligned_edge=RIGHT)

        # ---- chrome of the chart: axis, 250 ms grid, row labels -----------------
        axis = VGroup()
        ticks = VGroup()
        for t in range(0, tmax + 1, 250):
            gx = X(t)
            line = Line([gx, axis_y, 0], [gx, -1.32, 0], stroke_color=LINE, stroke_width=1.0)
            line.set_opacity(0.7).set_z_index(-2)
            axis.add(line)
            txt = T(f"{t} ms" if t == tmax else f"{t}", 14, MUTED)
            txt.move_to([gx, axis_y - 0.23, 0])
            ticks.add(txt)
        axis.add(Line([x0, axis_y, 0], [x1, axis_y, 0], stroke_color=MUTED, stroke_width=1.4))
        axis.add(ticks)

        subtitle = T("one typical (median) turn · server clock", 14, MUTED)
        subtitle.move_to([x1, axis_y + 0.32, 0], aligned_edge=RIGHT)

        row_labels = VGroup(
            label_row("wait for you to finish speaking", rows["eot"], HEAR),
            label_row("turn start: build the context on the server", rows["turn"], REMEMBER),
            label_row("model's first words", rows["model"], THINK),
            label_row("voice's first byte", rows["tts"], SPEAK),
        )

        self.begin_beat()
        self.play(FadeIn(axis), FadeIn(subtitle), FadeIn(row_labels, shift=RIGHT * 0.2), run_time=1.0)
        self.wait(1.0)

        # ---- step 1: the wait before the turn starts ---------------------------
        eot_bar = bar(0, eot["p50"], rows["eot"], HEAR, fill=0.55, stroke=1.4)
        eot_value = T(f"{_ms(eot['p50'])}", 14, HEAR, SEMIBOLD)
        eot_value.move_to([X(eot["p50"]) + 0.14, rows["eot"], 0], aligned_edge=LEFT)
        eot_whisker = whisker(0, eot, rows["eot"])

        stt_bar = bar(0, stt["p50"], rows["eot"], HEAR, height=0.13, fill=1.0)
        stt_note = T("speech to text · runs inside the wait", 14, MUTED)
        stt_note.move_to([x0, rows["eot"] - 0.47, 0], aligned_edge=LEFT)

        self.play(GrowFromEdge(eot_bar, LEFT), run_time=1.0)
        self.play(FadeIn(eot_value), FadeIn(eot_whisker), run_time=0.5)
        self.play(GrowFromEdge(stt_bar, LEFT), run_time=1.0)
        self.play(FadeIn(stt_note), run_time=0.5)
        self.wait(5.0)

        self.step(notes="The turn has not started yet: Sarjy is waiting for the end of your speech.")

        # ---- step 2: the chain, end to end ------------------------------------
        turn_bar = bar(eot["p50"], eot["p50"] + turn["p50"], rows["turn"], REMEMBER, fill=0.2, stroke=1.2)

        # nested split of the turn start: handler (with its database part) then outside
        handler_bar = bar(eot["p50"], eot["p50"] + handler["p50"], rows["turn"], REMEMBER, height=0.24, fill=0.82)
        db_bar = bar(eot["p50"], eot["p50"] + database["p50"], rows["turn"], REMEMBER, height=0.09, fill=1.0)
        outside_bar = bar(
            eot["p50"] + handler["p50"],
            eot["p50"] + handler["p50"] + outside["p50"],
            rows["turn"],
            REMEMBER,
            height=0.24,
            fill=0.38,
            stroke=1.0,
        )

        # read the split as a small legend beside the bar (plain words + values)
        def key(colour, fill, stroke=0, height=0.1):
            return RoundedRectangle(
                width=0.22,
                height=height,
                corner_radius=0.04,
                fill_color=colour,
                fill_opacity=fill,
                stroke_color=colour,
                stroke_width=stroke,
            )

        legend_title = T("inside turn start", 14, MUTED).move_to([1.95, 1.44, 0], aligned_edge=LEFT)
        legend = VGroup(
            legend_title,
            key(REMEMBER, 0.82).move_to([2.02, 1.20, 0]),
            T(f"API handler {_ms(handler['p50'])}", 14, TEXT).move_to([2.17, 1.20, 0], aligned_edge=LEFT),
            key(REMEMBER, 1.0, height=0.06).move_to([2.02, 0.98, 0]),
            T(f"database {_ms(database['p50'])}", 14, TEXT).move_to([2.17, 0.98, 0], aligned_edge=LEFT),
            key(REMEMBER, 0.38, stroke=1.2).move_to([2.02, 0.76, 0]),
            T(f"outside the handler {_ms(outside['p50'])}", 14, TEXT).move_to([2.17, 0.76, 0], aligned_edge=LEFT),
        )
        turn_value = T(f"{_ms(turn['p50'])}", 14, REMEMBER, SEMIBOLD)
        turn_value.move_to([X(eot["p50"] + turn["p50"]) - 0.02, rows["turn"] + 0.35, 0], aligned_edge=RIGHT)
        turn_whisker = whisker(eot["p50"], turn, rows["turn"])

        self.play(GrowFromEdge(turn_bar, LEFT), run_time=0.7)
        self.play(GrowFromEdge(handler_bar, LEFT), run_time=0.6)
        self.play(GrowFromEdge(db_bar, LEFT), run_time=0.5)
        self.play(GrowFromEdge(outside_bar, LEFT), run_time=0.6)
        self.play(FadeIn(legend), FadeIn(turn_value), FadeIn(turn_whisker), run_time=0.6)
        self.wait(2.0)

        # model and voice: the bars after the server work
        model_start = eot["p50"] + turn["p50"]
        model_bar = bar(model_start, model_start + model["p50"], rows["model"], THINK, fill=0.9)
        model_value = T(f"{_ms(model['p50'])}", 14, BG, SEMIBOLD)
        model_value.move_to([endpoint(model_start, model) - 0.12, rows["model"], 0], aligned_edge=RIGHT)
        model_whisker = whisker(model_start, model, rows["model"])

        tts_start = model_start + model["p50"]
        tts_bar = bar(tts_start, tts_start + tts["p50"], rows["tts"], SPEAK, fill=0.9)
        tts_value = T(f"{_ms(tts['p50'])}", 14, BG, SEMIBOLD)
        tts_value.move_to([endpoint(tts_start, tts) - 0.12, rows["tts"], 0], aligned_edge=RIGHT)
        tts_whisker = whisker(tts_start, tts, rows["tts"])

        self.play(GrowFromEdge(model_bar, LEFT), FadeIn(model_value), FadeIn(model_whisker), run_time=0.9)
        self.play(GrowFromEdge(tts_bar, LEFT), FadeIn(tts_value), FadeIn(tts_whisker), run_time=0.9)
        self.wait(2.0)

        # the measured end, and the small part the chain does not explain
        chain_sum = eot["p50"] + turn["p50"] + model["p50"] + tts["p50"]
        x_chain, x_total = X(chain_sum), X(ttfa["p50"])
        marker = DashedLine(
            [x_total, axis_y, 0], [x_total, -1.62, 0], stroke_color=MUTED, stroke_width=1.8, dash_length=0.09
        )
        marker_dot = Dot([x_total, axis_y, 0], radius=0.045, color=TEXT)
        marker_label = T(f"first sound, typical: {ttfa['p50'] / 1000:.1f} s", 16, TEXT, MEDIUM)
        marker_label.move_to([x1, -1.9, 0], aligned_edge=RIGHT)

        gap_line = VGroup(
            Line([x_chain, -0.74, 0], [x_total, -0.74, 0], stroke_color=ACCENT_T, stroke_width=2.0),
            Line([x_chain, -0.68, 0], [x_chain, -0.88, 0], stroke_color=ACCENT_T, stroke_width=1.6),
        )
        gap_text = T("unexplained", 14, ACCENT_T, MEDIUM).move_to([x_total + 0.1, -0.74, 0], aligned_edge=LEFT)

        caption = T("stages overlap, so they do not simply add up", 16, MUTED)
        caption.move_to([-6.2, -1.55, 0], aligned_edge=LEFT)
        scale_note = T(
            "whiskers: confidence range · about 120 turns", 14, MUTED
        )  # src: SCENE_PLAN.md / 95% CI; phases.json / n
        scale_note.move_to([x1, -2.25, 0], aligned_edge=RIGHT)

        self.play(Create(marker), FadeIn(marker_dot), FadeIn(marker_label), run_time=1.0)
        self.play(FadeIn(gap_line), FadeIn(gap_text), run_time=0.7)
        self.wait(2.0)
        self.play(FadeIn(caption), FadeIn(scale_note), run_time=0.6)
        self.wait(4.5)

        self.step(notes="The stages overlap: their sum is not the measured total, so we keep the measured total.")

        # ---- step 3: the two unknowns and the next measurements ----------------
        outside_mid = eot["p50"] + handler["p50"] + outside["p50"] / 2
        model_mid = model_start + model["p50"] / 2
        pulse = ValueTracker(0.0)

        def pulse_box(t_mid, t_width, y, height):
            def make():
                w = t_width * scale + 0.16
                r = RoundedRectangle(
                    width=max(w, 0.24),
                    height=height + 0.16,
                    corner_radius=0.1,
                    stroke_color=ACCENT_T,
                    stroke_width=2.4,
                    fill_opacity=0,
                )
                r.move_to([X(t_mid), y, 0])
                r.set_stroke(opacity=0.5 + 0.45 * abs(np.sin(pulse.get_value())))
                return r

            return always_redraw(make)

        pulse_outside = pulse_box(outside_mid, outside["p50"], rows["turn"], 0.24)
        pulse_model = pulse_box(model_mid, model["p50"], rows["model"], 0.32)

        def ghost_rect(t_start, t_width, y, height):
            w = t_width * scale
            r = RoundedRectangle(
                width=w + 0.26,
                height=height + 0.28,
                corner_radius=0.1,
                stroke_color=MUTED,
                stroke_width=2.0,
                fill_opacity=0,
            )
            r.move_to([X(t_start + t_width / 2), y, 0])
            return DashedVMobject(r, num_dashes=18, dashed_ratio=0.5)

        ghost_outside = ghost_rect(eot["p50"] + handler["p50"], outside["p50"], rows["turn"], 0.24)
        ghost_model = ghost_rect(model_start, model["p50"], rows["model"], 0.32)

        ghost_labels = VGroup(
            T("unknown · next measurement", 14, ACCENT_T, MEDIUM).move_to([X(outside_mid), 0.34, 0]),
            T("unknown · next measurement", 14, ACCENT_T, MEDIUM).move_to([X(model_mid), -0.58, 0]),
        )
        next_note = T("next: trace the worker transport · count database commits", 14, MUTED)
        next_note.move_to([-6.2, -2.25, 0], aligned_edge=LEFT)  # src: SCENE_PLAN.md / scene 9, step 3

        self.add(pulse_outside, pulse_model)
        self.play(
            pulse.animate.set_value(12.0),
            Create(ghost_outside),
            Create(ghost_model),
            FadeIn(ghost_labels, shift=UP * 0.1),
            FadeIn(next_note),
            run_time=5.0,
            rate_func=linear,
        )
        self.wait(4.0)

        self.sowhat("Two unknowns: the gap outside the handler, and the model's first words.")
        self.wait(2.0)
