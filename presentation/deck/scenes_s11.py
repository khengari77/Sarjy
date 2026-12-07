"""Scene 11: against the field (published stages vs Sarjy stages, then the whole turn). See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

# Published numbers: Hugging Face community post "The Voice Agent Latency Playbook" (15 Mar 2026),
# simple turns n = 23, a small sample and NOT re-measured by us. Values rounded per the deck rules.
PUB_EOT = 550  # src: research/02-published-latency.md / EOU delay p50 554 ms -> 550
PUB_LLM = 570  # src: research/02-published-latency.md / LLM TTFT p50 566 ms -> 570
PUB_TTS = 240  # src: research/02-published-latency.md / TTS TTFB p50 243 ms -> 240
PUB_TYPICAL = 1.4  # src: research/02-published-latency.md / perceived latency p50 1392 ms -> 1.4 s
PUB_SLOW = 3.4  # src: research/02-published-latency.md / perceived latency p95 3384 ms -> 3.4 s
TWILIO_TARGET = 1.1  # src: research/02-published-latency.md / Twilio budget 1115 ms -> 1.1 s (target)

# Sarjy numbers: deck/data/phases.json, run 2026-11-29, 118 turns, worker (server) clock.
SAR_EOT = 390  # src: phases.json / eot p50 391 ms -> 390
SAR_TURN = 580  # src: phases.json / turn_start_worker p50 584 ms -> 580
SAR_MODEL = 480  # src: phases.json / model_first_chunk p50 481 ms -> 480
SAR_TTS = 210  # src: phases.json / tts_ttfb p50 212 ms -> 210
SAR_TYPICAL, SAR_TYP_LO, SAR_TYP_HI = 1.8, 1.7, 1.8  # src: phases.json / ttfa p50 1769, CI 1721-1824
SAR_SLOW, SAR_SLOW_LO, SAR_SLOW_HI = 3.4, 2.6, 3.7  # src: phases.json / ttfa p95 3376, CI 2645-3687

SCALE = 4.8  # bar length in Manim units per second
BAR_H = 0.55


def _hatch(width, height, color, spacing=0.15):
    """Amber block with diagonal hatching: a kind of block the published lane does not have."""
    box = Rectangle(
        width=width,
        height=height,
        fill_color=color,
        fill_opacity=0.22,
        stroke_color=color,
        stroke_width=1.4,
    )
    x0, y0 = -width / 2, -height / 2
    x1, y1 = width / 2, height / 2
    lines = VGroup()
    c = x0 + y0
    while c <= x1 + y1:
        xa = max(x0, c - y1)
        xb = min(x1, c - y0)
        if xb > xa:
            lines.add(Line([xa, c - xa, 0], [xb, c - xb, 0], stroke_color=color, stroke_width=1.1, stroke_opacity=0.75))
        c += spacing
    return VGroup(box, lines)


class S11Field(Deck):
    NUM = None  # retired in the v3 flow (see SCENE_PLAN.md)
    ACT = "III · What changed since 19 Nov"
    TITLE = "How we compare with voice assistants built the same way"
    LIT = ("Worker", "Providers")

    def _lane(self, parts, y, x0):
        row = VGroup()
        x = x0
        for ms, color, label, hatched in parts:
            w = ms / 1000 * SCALE
            block = (
                _hatch(w, BAR_H, color)
                if hatched
                else Rectangle(
                    width=w, height=BAR_H, fill_color=color, fill_opacity=0.9, stroke_color=BG, stroke_width=1.4
                )
            )
            block.move_to([x + w / 2, y, 0])
            value = T(label, 16, TEXT if hatched else BG, SEMIBOLD).move_to(block)
            value.set_z_index(2)
            row.add(block, value)
            x += w
        return row

    def _legend_item(self, color, label, hatched=False):
        if hatched:
            swatch = _hatch(0.2, 0.2, color, 0.07)
        else:
            swatch = Square(side_length=0.2, fill_color=color, fill_opacity=0.9, stroke_width=0)
        return VGroup(swatch, T(label, 15, MUTED)).arrange(RIGHT, buff=0.1)

    def build(self):
        self.begin_beat()
        self.mm.shift(UP * 0.25)  # keep the minimap clear of this scene's long title

        # step 1: stage lanes
        legend = VGroup(
            self._legend_item(HEAR, "wait for end of speech"),
            self._legend_item(REMEMBER, "turn start (Sarjy only)", hatched=True),
            self._legend_item(THINK, "model first words"),
            self._legend_item(SPEAK, "voice first byte"),
        ).arrange(RIGHT, buff=0.3)
        legend.move_to([0, 2.2, 0])

        pub_label = VGroup(
            T("published playbook", 19, TEXT, MEDIUM),
            T("community post · small sample", 14, MUTED),
            T("not re-measured", 14, MUTED),
        ).arrange(DOWN, buff=0.04, aligned_edge=LEFT)
        pub_label.move_to([-6.1, 1.38, 0], aligned_edge=LEFT)

        sar_label = VGroup(
            T("Sarjy", 19, TEXT, MEDIUM),
            T("server clock", 14, MUTED),
        ).arrange(DOWN, buff=0.04, aligned_edge=LEFT)
        sar_label.move_to([-6.1, 0.3, 0], aligned_edge=LEFT)

        pub_lane = self._lane(
            [
                (PUB_EOT, HEAR, f"{PUB_EOT} ms", False),
                (PUB_LLM, THINK, f"{PUB_LLM} ms", False),
                (PUB_TTS, SPEAK, f"{PUB_TTS} ms", False),
            ],
            1.35,
            -2.75,
        )
        sar_lane = self._lane(
            [
                (SAR_EOT, HEAR, f"{SAR_EOT} ms", False),
                (SAR_TURN, REMEMBER, f"{SAR_TURN} ms", True),
                (SAR_MODEL, THINK, f"{SAR_MODEL} ms", False),
                (SAR_TTS, SPEAK, f"{SAR_TTS} ms", False),
            ],
            0.25,
            -2.75,
        )

        price = VGroup(
            T("the price of the design", 17, REMEMBER, MEDIUM),
            T("turn start: context built on the server", 15, MUTED),
        ).arrange(DOWN, buff=0.05, aligned_edge=LEFT)
        price.move_to([-2.75 + (SAR_EOT / 1000 * SCALE), -0.18, 0], aligned_edge=UL)

        note = T("stages only: not a sum of the turn", 15, MUTED).move_to([-2.75, -0.9, 0], aligned_edge=LEFT)

        claim = chip("at or below on all three shared stages", ACCENT_T, size=17)
        claim.move_to([-2.75, -1.35, 0], aligned_edge=LEFT)

        caveat = chip(
            "published numbers use their own clocks; Sarjy is the worker (server) clock", MUTED, size=15, pady=0.1
        ).move_to([0, -2.2, 0])

        self.play(FadeIn(legend, shift=DOWN * 0.1), run_time=0.5)
        self.play(FadeIn(pub_label), FadeIn(sar_label), run_time=0.4)
        self.play(LaggedStart(*[Create(s) for s in pub_lane], lag_ratio=0.3), run_time=1.0)
        self.wait(2.5)
        self.play(LaggedStart(*[FadeIn(s, shift=RIGHT * 0.1) for s in sar_lane], lag_ratio=0.2), run_time=1.2)
        self.play(FadeIn(price, shift=UP * 0.1), FadeIn(note), run_time=0.6)
        self.wait(4.0)
        self.play(FadeIn(claim, shift=UP * 0.1), run_time=0.5)
        self.play(FadeIn(caveat, shift=UP * 0.1), run_time=0.5)
        self.wait(6.0)
        self.hold(
            notes="Same three stages, same colours: our wait, model and voice are each at or below the published numbers."
        )

        # step 2: the whole turn on a number line
        step1 = VGroup(legend, pub_label, sar_label, pub_lane, sar_lane, price, note, claim)
        self.play(FadeOut(step1), run_time=0.7)

        x = lambda sec: -5.4 + sec * 2.7  # 0..4 s across the frame
        axis = Line([-5.4, 0.45, 0], [5.4, 0.45, 0], stroke_color=LINE, stroke_width=2)
        ticks = VGroup(axis)
        for sec in range(5):
            ticks.add(Line([x(sec), 0.45, 0], [x(sec), 0.35, 0], stroke_color=LINE, stroke_width=2))
            label = T(f"{sec} s" if sec == 4 else str(sec), 15, MUTED)
            label.move_to([x(sec), 0.22, 0])
            ticks.add(label)
        self.play(Create(axis), FadeIn(VGroup(*ticks[1:])), run_time=0.7)
        self.wait(0.8)

        pub_dots = VGroup()
        for sec, name, value in [
            (PUB_TYPICAL, "published typical", f"{PUB_TYPICAL} s"),
            (PUB_SLOW, "published slow 1 in 20", f"{PUB_SLOW} s"),
        ]:
            stem = Line([x(sec), 0.45, 0], [x(sec), 1.21, 0], stroke_color=LINE, stroke_width=1.5)
            dot = Dot([x(sec), 1.3, 0], radius=0.085, color=TEXT)
            text = VGroup(T(name, 15, MUTED), T(value, 20, TEXT, SEMIBOLD)).arrange(DOWN, buff=0.05)
            text.next_to(dot, RIGHT, buff=0.12)
            pub_dots.add(stem, dot, text)
        self.play(LaggedStart(*[FadeIn(m) for m in pub_dots], lag_ratio=0.12), run_time=1.2)
        self.wait(1.5)

        twilio = DashedLine(
            [x(TWILIO_TARGET), 0.45, 0],
            [x(TWILIO_TARGET), 1.95, 0],
            stroke_color=MUTED,
            stroke_width=1.6,
            dash_length=0.08,
        )
        twilio_label = T("Twilio 1.1 s budget: target, not a measurement", 15, MUTED)
        twilio_label.move_to([x(TWILIO_TARGET), 2.1, 0])
        self.play(Create(twilio), FadeIn(twilio_label, shift=UP * 0.1), run_time=0.8)
        self.wait(1.5)

        sar_dots = VGroup()
        for sec, lo, hi, name, value in [
            (SAR_TYPICAL, SAR_TYP_LO, SAR_TYP_HI, "Sarjy typical", f"{SAR_TYPICAL} s ({SAR_TYP_LO}-{SAR_TYP_HI})"),
            (SAR_SLOW, SAR_SLOW_LO, SAR_SLOW_HI, "Sarjy slow 1 in 20", f"{SAR_SLOW} s ({SAR_SLOW_LO}-{SAR_SLOW_HI})"),
        ]:
            y = -0.2
            whisker = Line([x(lo), y, 0], [x(hi), y, 0], stroke_color=ACCENT_T, stroke_width=2)
            caps = VGroup(
                Line([x(lo), y - 0.11, 0], [x(lo), y + 0.11, 0], stroke_color=ACCENT_T, stroke_width=2),
                Line([x(hi), y - 0.11, 0], [x(hi), y + 0.11, 0], stroke_color=ACCENT_T, stroke_width=2),
            )
            dot = Dot([x(sec), y, 0], radius=0.1, color=ACCENT_T)
            text = VGroup(T(name, 15, MUTED), T(value, 18, ACCENT_T, SEMIBOLD)).arrange(DOWN, buff=0.04)
            text.move_to([x((lo + hi) / 2), -0.72, 0])
            sar_dots.add(whisker, caps, dot, text)
        self.play(LaggedStart(*[FadeIn(m, shift=UP * 0.08) for m in sar_dots], lag_ratio=0.1), run_time=1.3)
        self.wait(2.5)

        shelf = VGroup()
        box = card(11.6, 0.66, fill=PANEL)
        name = T("different architecture: speech-to-speech", 17, TEXT, MEDIUM)
        name.move_to([-5.5, 0, 0], aligned_edge=LEFT)
        aside = T("not measured here", 15, MUTED).move_to([5.5, 0, 0], aligned_edge=RIGHT)
        shelf.add(box, name, aside)
        shelf.move_to([0, -1.45, 0])
        self.play(FadeIn(shelf, shift=UP * 0.1), run_time=0.7)
        self.wait(3.0)

        self.sowhat("Our stages match published ones; our extra time is server context.")
        self.wait(2.5)
