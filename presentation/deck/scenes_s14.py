"""Scene 14, the ledger: the trade-offs on a balance scale. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *

PIVOT = np.array([0.0, 1.50, 0.0])
ARM = 2.60
PAN_Y = 0.45
TIP = 0.13  # radians, right pan down: "bought" weighs more
BASE_Y = -0.70


def _end(sign, angle):
    return PIVOT + np.array([sign * ARM * np.cos(angle), -sign * ARM * np.sin(angle), 0.0])


def _label(text, sign, size=17):
    t = T(text, size, MUTED if sign < 0 else TEXT, MEDIUM)
    fit(t, w=3.05)
    t.move_to([sign * ARM, PAN_Y - 0.225 - t.height / 2, 0.0])
    return t


def _rig(sign, tilt):
    side = MUTED if sign < 0 else GOOD
    plate = RoundedRectangle(
        width=1.95,
        height=0.13,
        corner_radius=0.06,
        fill_color=ELEV,
        fill_opacity=1,
        stroke_color=LINE,
        stroke_width=1.4,
    )
    body = RoundedRectangle(
        width=0.70,
        height=0.44,
        corner_radius=0.07,
        fill_color=side,
        fill_opacity=0.45 if sign < 0 else 0.95,
        stroke_color=side,
        stroke_width=1.0,
    )
    body.move_to([0, 0.305, 0])
    knob = Circle(radius=0.07, fill_color=side, fill_opacity=0.45 if sign < 0 else 0.95, stroke_width=0)
    knob.move_to([0, 0.585, 0])
    rig = VGroup(plate, body, knob)
    rig.shift([sign * ARM, PAN_Y, 0])

    def follow(m, dt):
        target = np.array([sign * ARM, PAN_Y - sign * ARM * np.sin(tilt.get_value()), 0.0])
        m.shift(target - m[0].get_center())

    rig.follow = follow
    return rig


def _string(sign, side, tilt):
    ln = Line(_end(sign, 0), ORIGIN, stroke_color=LINE, stroke_width=1.4)

    def follow(m, dt):
        a = tilt.get_value()
        corner = np.array([sign * ARM + side * 0.90, PAN_Y - sign * ARM * np.sin(a) + 0.05, 0.0])
        m.put_start_and_end_on(_end(sign, a), corner)

    ln.add_updater(follow)
    return ln


class S14Ledger(Deck):
    NUM = 14
    ACT = "IV · The design"
    TITLE = "What we gave up, and what it bought"
    LIT = ()

    def build(self):
        self.begin_beat()
        # Cuts carry the note of the slide they open; the header has already played, so label the first slide here.
        self._base_slide_config.notes = (
            "Three sacrifices: Arabic waits, one provider is chosen, and preemption is off; "
            "each bought something worth keeping."
        )
        tilt = ValueTracker(0.0)

        base = RoundedRectangle(
            width=1.80,
            height=0.12,
            corner_radius=0.06,
            fill_color=ELEV,
            fill_opacity=1,
            stroke_color=LINE,
            stroke_width=1.4,
        ).move_to([0, BASE_Y, 0])
        pillar = Line([0, BASE_Y, 0], PIVOT, stroke_color=LINE, stroke_width=6)
        pivot = Circle(radius=0.13, fill_color=ACCENT_T, fill_opacity=1, stroke_width=0).move_to(PIVOT)

        beam = Line(_end(-1, 0), _end(1, 0), stroke_color=MUTED, stroke_width=7)

        def beam_follow(m, dt):
            a = tilt.get_value()
            m.put_start_and_end_on(_end(-1, a), _end(1, a))

        beam.add_updater(beam_follow)

        strings = VGroup(_string(-1, -1, tilt), _string(-1, 1, tilt), _string(1, -1, tilt), _string(1, 1, tilt))
        left_rig, right_rig = _rig(-1, tilt), _rig(1, tilt)
        # One scene-level driver moves both pans with the beam (updaters on the pan groups did not run).
        driver = Mobject()
        driver.add_updater(lambda m, dt: (left_rig.follow(left_rig, dt), right_rig.follow(right_rig, dt)))
        self.add(driver)

        gave = chip("gave up", MUTED, size=14).move_to([-3.90, 2.03, 0])
        bought = chip("bought", GOOD, size=14).move_to([3.90, 2.03, 0])

        ticks = VGroup()
        for _ in range(7):
            left = Rectangle(width=0.20, height=0.08, fill_color=MUTED, fill_opacity=0.18, stroke_width=0)
            right = Rectangle(width=0.20, height=0.08, fill_color=GOOD, fill_opacity=0.18, stroke_width=0)
            right.next_to(left, RIGHT, buff=0.03)
            ticks.add(VGroup(left, right))
        ticks.arrange(RIGHT, buff=0.42).move_to([0.35, -2.30, 0])
        ledger_label = T("the ledger", 14, MUTED).next_to(ticks, LEFT, buff=0.30)

        self.play(
            FadeIn(base),
            Create(pillar),
            FadeIn(ticks),
            FadeIn(ledger_label),
            FadeIn(gave),
            FadeIn(bought),
            run_time=0.7,
        )
        self.play(
            Create(beam),
            Create(strings),
            FadeIn(left_rig),
            FadeIn(right_rig),
            FadeIn(pivot),
            run_time=0.8,
        )
        self.wait(0.8)

        labels = {"left": None, "right": None}
        note = {"group": None}

        def swap(left_text, right_text):
            new_left = _label(left_text, -1)
            new_right = _label(right_text, 1)
            left_rig.add(new_left)
            right_rig.add(new_right)
            old_left, old_right = labels["left"], labels["right"]
            if old_left is None:
                self.play(FadeIn(new_left), FadeIn(new_right), run_time=0.35)
            else:
                self.play(
                    FadeOut(old_left),
                    FadeOut(old_right),
                    FadeIn(new_left),
                    FadeIn(new_right),
                    run_time=0.34,
                )
                left_rig.remove(old_left)
                right_rig.remove(old_right)
            labels["left"], labels["right"] = new_left, new_right

        def set_note(text=None, badge=None, color=MUTED):
            if note["group"] is not None:
                self.play(FadeOut(note["group"]), run_time=0.24)
                note["group"] = None
            if text is None:
                return
            caption = T(text, 16, color)
            fit(caption, w=10.4)
            caption.move_to([0, -1.40, 0])
            group = VGroup(caption)
            if badge:
                amber = chip(badge, EVIDENCE["B"], size=14, padx=0.20, pady=0.06)
                amber.move_to([0, caption.get_bottom()[1] - 0.14 - amber.height / 2, 0])
                group.add(amber)
            self.play(FadeIn(group, shift=UP * 0.1), run_time=0.35)
            note["group"] = group

        def level():
            if tilt.get_value() > 1e-4:
                self.play(tilt.animate.set_value(0.0), run_time=0.28)

        def weigh(left_text, right_text, tick, wait, note_text=None, badge=None, note_color=MUTED):
            level()
            swap(left_text, right_text)
            set_note(note_text, badge, note_color)
            self.play(tilt.animate.set_value(TIP), run_time=0.55)
            self.play(*[part.animate.set_fill(opacity=1.0) for part in tick], run_time=0.20)
            self.wait(wait)

        # src: research/05-sacrifices-ledger.md (Arabic speech dormant; Aura-2 has no Arabic)
        weigh("Arabic dormant,\nEnglish first", "never a\nwrong-language voice", ticks[0], 3.2)

        # src: research/05-sacrifices-ledger.md (no silent provider fallback)
        weigh("no silent\nprovider fallback", "predictable provider,\nno hidden second bill", ticks[1], 3.2)

        # src: research/05-sacrifices-ledger.md (preemptive generation off; the old setting split utterances in two)
        weigh(
            "preemptive\ngeneration off",
            "correct turn count",
            ticks[2],
            4.2,
            note_text="the old setting split every utterance into two user turns in production",
        )
        self.step(
            notes=(
                "The free region and the reservation ledger buy predictability; "
                "if the budget is gone, the model call is stopped on the next call."
            )
        )

        # src: research/05-sacrifices-ledger.md (free plan, one EU region)
        weigh("free plan,\none EU region", "zero hosting bill", ticks[3], 3.4)

        # src: research/05-sacrifices-ledger.md (reservation before spend; exact wording mandated for model calls)
        weigh(
            "spend ceilings\nreserved before spend",
            "no surprise bill",
            ticks[4],
            4.8,
            note_text=("speech is charged before it is spoken;\nthe model call starts before the ledger answers"),
            badge="documented trade-off",
            note_color=TEXT,
        )
        self.step(notes="A closed deployment and a capped wait are deliberate; none of these were free.")

        # src: research/05-sacrifices-ledger.md (reviewer-only protected deployment)
        weigh("reviewer-only\nprotected deployment", "not an open\npublic URL", ticks[5], 3.4)

        # src: research/05-sacrifices-ledger.md (end-of-turn cap; no numbers shown)
        weigh("end-of-turn cap", "a slow tail\ncannot run away", ticks[6], 3.6)

        self.sowhat("None of these were free; each was a trade on purpose.")
        self.wait(2.0)
