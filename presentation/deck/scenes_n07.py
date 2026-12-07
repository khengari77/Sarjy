"""Scene 7, memory: three modes, five tiers, a background check, always reversible. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *

SAVE, ASK, NEVER = GOOD, REMEMBER, BAD


def _cell(text, color, w):
    c = chip(text, color, size=14, padx=0.18, pady=0.1)
    if c.width > w:
        c.scale_to_fit_width(w)
    return c


def _titled_card(w, h, title, body, color, size=16):
    box = card(w, h, r=R_PANEL).set_stroke(color, STROKE_THIN)
    t = T(title, 22, color, SEMIBOLD)
    b = fit_text_in(body, w - 0.6, h - 1.0, size=size, color=TEXT, max_lines=4)
    g = VGroup(t, b).arrange(DOWN, buff=0.22).move_to(box)
    return VGroup(box, g)


def _flow_box(w, h, text, color, size=16):
    box = card(w, h, r=R_CONTROL).set_stroke(color, STROKE_THIN)
    t = fit_text_in(text, w - 0.3, h - 0.2, size=size, color=TEXT, max_lines=2, align=ORIGIN)
    return VGroup(box, t.move_to(box))


def _arrow(a, b):
    return Arrow(a.get_right(), b.get_left(), buff=0.1, color=MUTED, stroke_width=3, max_tip_length_to_length_ratio=0.3)


class N07Memory(Deck):
    NUM = 4
    ACT = "II · How it works"
    TITLE = "Memory: automatic, tiered, reversible"
    LIT = ("API", "Database")

    def _swap(self, old, new, sw_text):
        outs = [FadeOut(m) for m in old if m is not None]
        if outs:
            self.play(*outs, run_time=0.4)
        self.play(FadeIn(new, shift=UP * 0.15), run_time=0.6)
        self.sowhat(sw_text)

    def build(self):
        self.begin_beat()
        self._base_slide_config.notes = "Memory has three modes, and the mode is chosen per chat."

        # --- step 1: three modes -------------------------------------------
        specs = [
            ("Automatic", "Saves facts as they come up. The default.", SAVE),
            ("Ask first", "One question for each fact before it is saved.", ASK),
            ("Off", "Nothing is saved.", NEVER),
        ]
        cards = VGroup(*[_titled_card(3.6, 2.0, *s) for s in specs]).arrange(RIGHT, buff=0.45)
        cards.move_to([0, 0.55, 0])
        for i, c in enumerate(cards):
            c.add(badge(i + 1, specs[i][2]).move_to(c[0].get_corner(UL) + np.array([0.35, -0.35, 0])))
        scope = T("The mode is set per chat, with a default for your account.", 18, MUTED)
        scope.next_to(cards, DOWN, buff=0.4)
        step1 = VGroup(cards, scope)
        self.solid(cards[0], cards[1], cards[2], scope)
        self.play(FadeIn(step1, shift=UP * 0.15), run_time=0.7)
        self.sowhat("You choose how much Sarjy saves, chat by chat.")
        self.hold(notes="Automatic is the default; Ask first asks once per fact; Off saves nothing.")

        # --- step 2: five tiers --------------------------------------------
        self.play(FadeOut(step1), FadeOut(self.sw), run_time=0.4)
        lab_w, col_w, row_h, gap = 3.7, 2.55, 0.58, 0.07
        cols = ["Automatic", "Ask first", "Off"]
        rows = [
            ("Ordinary fact", "I like green tea", [("save, with Undo", SAVE), ("ask", ASK), ("nothing", MUTED)]),
            (
                "About someone else",
                "my sister is Amal",
                [("ask, or save if told", ASK), ("ask", ASK), ("nothing", MUTED)],
            ),
            ("Health", "", [("ask once", ASK), ("ask", ASK), ("nothing", MUTED)]),
            ("Money", "", [("ask once", ASK), ("ask", ASK), ("nothing", MUTED)]),
            ("Password", "", [("never saved", NEVER), ("never", NEVER), ("never", NEVER)]),
        ]
        x0 = -(lab_w + 3 * col_w + 3 * 0.1) / 2
        colx = [x0 + lab_w + 0.1 + col_w / 2 + i * (col_w + 0.1) for i in range(3)]
        top = 2.2
        mat = VGroup()
        hdr_y = top - 0.22
        for x, name in zip(colx, cols, strict=True):
            mat.add(T(name, 16, TEXT, SEMIBOLD).move_to([x, hdr_y, 0]))
        y = top - 0.45 - 0.07
        for n, (name, ex, cells) in enumerate(rows):
            cy = y - row_h / 2
            bg = card(lab_w + 3 * col_w + 0.3, row_h, r=R_CONTROL, fill=PANEL).move_to(
                [x0 + (lab_w + 3 * col_w + 0.3) / 2, cy, 0]
            )
            bg.set_stroke(LINE, STROKE_THIN)
            mat.add(bg)
            b = badge(n + 1, ACCENT_T).move_to([x0 + 0.3, cy, 0])
            nm = T(name, 16, TEXT, MEDIUM)
            label = VGroup(nm, T(f"“{ex}”", 14, MUTED)).arrange(DOWN, buff=0.04, aligned_edge=LEFT) if ex else nm
            label.move_to([x0 + 0.65, cy, 0], aligned_edge=LEFT)
            mat.add(b, label)
            for x, (txt, col) in zip(colx, cells, strict=True):
                mat.add(_cell(txt, col, col_w - 0.2).move_to([x + 0.0, cy, 0]))
            y -= row_h + gap
        cap = T("Keywords can only add caution; nothing lowers it. A password is never saved.", 16, MUTED)
        fit(cap, w=W - 2.4)
        cap.move_to([0, y - 0.12 - cap.height / 2, 0])
        step2 = VGroup(mat, cap)
        self.solid(mat, cap)
        self.play(FadeIn(step2, shift=UP * 0.15), run_time=0.8)
        self.sowhat("Caution only goes up with sensitive facts.")
        self.hold(notes="Five tiers across three modes: save, ask, or never. A password is never saved.")

        # --- step 3: background check --------------------------------------
        self.play(FadeOut(step2), FadeOut(self.sw), run_time=0.4)
        b1 = _flow_box(2.6, 0.9, "You speak", HEAR)
        b2 = _flow_box(3.0, 0.9, "Sarjy replies, no waiting", SPEAK)
        b3 = _flow_box(3.2, 0.9, "Small model checks", REMEMBER)
        row = VGroup(b1, b2, b3).arrange(RIGHT, buff=1.0).move_to([0, 1.35, 0])
        a1, a2 = _arrow(b1, b2), _arrow(b2, b3)
        stamp = tag("just switching on", REMEMBER).next_to(b3, UP, buff=0.2)
        qs = VGroup(
            *[
                fit_text_in(q, 3.5, 0.6, size=16, max_lines=2)
                for q in ["Is there a lasting fact?", "Which tier is it?", "Is it taking something back?"]
            ]
        )
        qcards = VGroup()
        for q in qs:
            bx = card(3.7, 0.8, r=R_CONTROL).set_stroke(LINE, STROKE_THIN)
            qcards.add(VGroup(bx, q.move_to(bx)))
        qcards.arrange(RIGHT, buff=0.35).move_to([0, -0.35, 0])
        for i, qc in enumerate(qcards):
            qc.add(badge(i + 1, REMEMBER).move_to(qc[0].get_corner(UL) + np.array([0.0, 0.0, 0])))
        note = T("Off the clock: it adds no wait to the first sound.", 18, MUTED)
        note.move_to([0, -1.5, 0])
        step3 = VGroup(row, a1, a2, stamp, qcards, note)
        self.solid(b1, b2, b3, stamp, qcards[0], qcards[1], qcards[2], note)
        self.layer(a1, a2)
        self.play(FadeIn(step3, shift=UP * 0.15), run_time=0.8)
        self.sowhat("The reply never waits for the memory check.")
        self.hold(notes="The memory check runs after the reply, in the background, so it adds no wait.")

        # --- step 4: always reversible -------------------------------------
        self.play(FadeOut(step3), FadeOut(self.sw), run_time=0.4)
        flows = [
            ("Remember", [("Remember", HEAR), ("Note with Undo", SAVE)]),
            ("Forget", [("Forget", HEAR), ("3 memories match, confirm?", ASK), ("Hidden, with Undo", SAVE)]),
            ("Delete", [("Delete", HEAR), ("Only in the memory window", NEVER)]),
        ]
        lanes = VGroup()
        for fi, (_name, items) in enumerate(flows):
            boxes = VGroup(*[_flow_box(3.1 if len(items) > 2 else 3.6, 0.8, t, c) for t, c in items])
            boxes.arrange(RIGHT, buff=0.9)
            b = badge(fi + 1, ACCENT_T)
            lane = VGroup(b, boxes).arrange(RIGHT, buff=0.35)
            lane.add(VGroup(*[_arrow(boxes[k], boxes[k + 1]) for k in range(len(boxes) - 1)]))
            lanes.add(lane)
        lanes.arrange(DOWN, buff=0.35, aligned_edge=LEFT).move_to([0, 0.55, 0])
        scopes = VGroup(chip("this chat", MUTED, size=14), chip("every chat", MUTED, size=14)).arrange(RIGHT, buff=0.3)
        sc_label = T("Each can apply to:", 16, MUTED)
        scope_row = VGroup(sc_label, scopes).arrange(RIGHT, buff=0.3)
        scope_row.move_to([0, -1.75, 0])
        step4 = VGroup(lanes, scope_row)
        self.solid(*[lane[1] for lane in lanes], lanes[0][0], lanes[1][0], lanes[2][0], scope_row)
        self.layer(*[lane[2] for lane in lanes])
        self.play(FadeIn(step4, shift=UP * 0.15), run_time=0.8)
        self.sowhat("Every memory change can be undone.")
        self.hold(
            notes="Remember, forget and delete are all reversible, except delete, which lives in the memory window."
        )
