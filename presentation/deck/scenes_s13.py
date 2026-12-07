"""Scene 13: what is in Sarjy's mind, and how it forgets. See ../SCENE_PLAN.md."""

# ruff: noqa: F403, F405

from common import *  # noqa: F403

MEM = REMEMBER  # amber, reserved for memory (SCENE_PLAN section 2)


def slat(label, color=LINE, w=3.4, h=0.5):
    """One labelled block of the compiled prompt."""
    box = card(w, h, fill=ELEV, stroke=color)
    t = T(label, 16, TEXT)
    t.align_to(box, LEFT).shift(RIGHT * 0.22)
    return VGroup(box, t)


def fbox(label, w=2.6, color=LINE):
    box = card(w, 0.55, fill=ELEV, stroke=color)
    t = T(label, 15, TEXT)
    t.move_to(box)
    return VGroup(box, t)


def receipt(w=4.0, h=3.1):
    """Light paper card with a torn bottom edge."""
    body = Rectangle(width=w, height=h, fill_color=TEXT, fill_opacity=0.97, stroke_width=0)
    teeth = VGroup()
    n = 12
    tw = w / n
    for i in range(n):
        x = -w / 2 + tw * (i + 0.5)
        teeth.add(
            Polygon(
                [x - tw / 2, -h / 2, 0],
                [x + tw / 2, -h / 2, 0],
                [x, -h / 2 - 0.09, 0],
                fill_color=TEXT,
                fill_opacity=0.97,
                stroke_width=0,
            )
        )
    return VGroup(body, teeth)


def barcode():
    widths = [0.05, 0.03, 0.06, 0.03, 0.04, 0.07, 0.03, 0.05, 0.03, 0.06, 0.03, 0.05]
    bars = VGroup(*[Rectangle(width=w, height=0.24, fill_color=BG, fill_opacity=0.55, stroke_width=0) for w in widths])
    bars.arrange(RIGHT, buff=0.045)
    return bars


class S13Mind(Deck):
    NUM = None  # retired in the v3 flow (see SCENE_PLAN.md)
    ACT = "IV · The design"
    TITLE = "What is in Sarjy's mind, and how it forgets"
    LIT = ("API", "Database")

    def build(self):
        self.begin_beat()
        orb = self.make_orb(1.5, "thinking").move_to([-0.3, 1.35, 0])
        self.play(FadeIn(orb, scale=0.9), run_time=0.6)

        # ---------------------------------------------------------------- step 1
        kicker = T("1 · the compiler", 16, MUTED, MEDIUM).move_to([-5.9, 2.05, 0], aligned_edge=LEFT)
        self.play(FadeIn(kicker, shift=RIGHT * 0.2), run_time=0.4)

        # order fixed in the notes: system rules, memories, history, tool results, this turn last
        # src: research/06-context-and-memory.md / "One turn's prompt: blocks, order, bounds"
        specs = [
            ("system rules", LINE),
            ("memories", MEM),
            ("last 20 turns", LINE),  # src: research/06-context-and-memory.md / "20 history turns sent"
            ("tool results", LINE),
            ("this turn's words", HEAR),
        ]
        slats = VGroup()
        for i, (label, col) in enumerate(specs):
            s = slat(label, col).move_to([-4.2, 1.55 - i * 0.6, 0])
            slats.add(s)
            if i == 1:
                orb.to("memory")
            self.play(FadeIn(s, shift=RIGHT * 1.1), run_time=0.32)
        self.wait(0.4)

        stamp = VGroup(
            RoundedRectangle(
                width=1.35,
                height=0.5,
                corner_radius=0.1,
                fill_color=BG,
                fill_opacity=0.92,
                stroke_color=ACCENT_T,
                stroke_width=2,
            ),
            T("hash", 18, ACCENT_T, SEMIBOLD),
        )
        stamp[1].move_to(stamp[0])
        stamp.rotate(-0.1).move_to([-2.45, 1.55, 0])
        stamp.shift(UP * 0.8)
        self.play(stamp.animate.shift(DOWN * 0.8), run_time=0.45)
        self.play(stamp.animate.scale(0.93), run_time=0.15)

        mind_lbl = T("in mind", 14, MUTED).move_to([-5.9, -1.85, 0], aligned_edge=LEFT)
        chips = VGroup(chip("your city", MEM), chip("your sister", MEM), chip("last 20 turns", LINE))
        chips.arrange(RIGHT, buff=0.18).next_to(mind_lbl, RIGHT, buff=0.3)
        self.play(FadeIn(mind_lbl), FadeIn(chips, shift=UP * 0.1), run_time=0.4)
        self.play(
            LaggedStart(
                *[Indicate(c, color=c[0].get_stroke_color(), scale_factor=1.1) for c in chips],
                lag_ratio=0.25,
            ),
            run_time=0.9,
        )

        paper = receipt().move_to([3.6, 0.45, 0])
        head = RoundedRectangle(
            width=4.2, height=0.07, corner_radius=0.035, fill_color=ACCENT_T, fill_opacity=1, stroke_width=0
        ).move_to([3.6, 2.05, 0])
        self.play(FadeIn(paper, shift=DOWN * 0.1), FadeIn(head), run_time=0.45)

        rhead = T("why this answer", 20, BG, SEMIBOLD).move_to([1.95, 1.6, 0], aligned_edge=LEFT)
        div = Line([1.95, 1.3, 0], [5.25, 1.3, 0], stroke_color=LINE, stroke_width=1, stroke_opacity=0.5)
        ln1 = T("remembered: your city", 16, BG).move_to([1.95, 0.95, 0], aligned_edge=LEFT)
        ln2 = T("used: last 20 turns", 16, BG).move_to([1.95, 0.5, 0], aligned_edge=LEFT)
        ln3 = T("left out: a hidden fact", 16, BG).move_to([1.95, 0.05, 0], aligned_edge=LEFT)
        foot = T("not the prompt hash", 14, LINE).move_to([1.95, -0.45, 0], aligned_edge=LEFT)
        bars = barcode().move_to([3.6, -0.95, 0])

        for m, y in ((rhead, 1.6), (div, 1.3), (ln1, 0.95), (ln2, 0.5), (ln3, 0.05), (foot, -0.45), (bars, -0.95)):
            self.play(head.animate.move_to([3.6, y + 0.18, 0]), FadeIn(m), run_time=0.28)
        self.play(FadeOut(head), run_time=0.2)
        self.wait(1.0)

        s1 = VGroup(kicker, slats, stamp, mind_lbl, chips, paper, rhead, div, ln1, ln2, ln3, foot, bars)
        self.hold(notes="Step 1: one prompt, built in a fixed order on the server and sealed with a hash.")

        # ---------------------------------------------------------------- step 2
        self.play(FadeOut(s1), orb.animate.move_to([-4.6, -0.1, 0]).scale(1.1), run_time=0.7)

        kicker2 = T("2 · act, show, undo", 16, MUTED, MEDIUM).move_to([-5.9, 2.05, 0], aligned_edge=LEFT)
        ub = card(5.2, 0.85, fill=ELEV, stroke=HEAR).move_to([-0.4, 1.1, 0])
        ut = T("remember my sister is Amal", 18, TEXT).move_to(ub)
        tail = Polygon(
            [-3.0, 1.05, 0], [-3.55, 0.8, 0], [-3.0, 0.55, 0], fill_color=ELEV, stroke_color=HEAR, stroke_width=1.2
        )
        orb.to("listening")
        self.play(FadeIn(kicker2), FadeIn(VGroup(tail, ub, ut)), run_time=0.5)
        self.wait(1.4)
        orb.to("memory")

        box = card(4.6, 0.85, fill=ELEV, stroke=MEM).move_to([-0.4, 0.1, 0])
        tt = T("Remembered", 20, TEXT, SEMIBOLD).move_to([-2.3, 0.1, 0], aligned_edge=LEFT)
        undo = chip("Undo", ACCENT_T).move_to([1.15, 0.1, 0])
        toast = VGroup(box, tt, undo)
        self.play(FadeIn(toast), run_time=0.4)

        mem_chip = chip("sister: Amal", MEM).move_to([-0.95, -1.0, 0])
        mind = T("in mind", 14, MUTED).move_to([-2.6, -1.0, 0], aligned_edge=LEFT)
        self.play(FadeIn(mem_chip, scale=0.9), FadeIn(mind), run_time=0.4)

        mode_lbl = T("memory mode", 14, MUTED).move_to([2.7, 0.6, 0], aligned_edge=LEFT)
        mbox = card(3.2, 0.62, fill=PANEL, stroke=LINE).move_to([4.3, 0.1, 0])
        off_t = T("off", 15, MUTED).move_to([3.35, 0.1, 0])
        ask_t = T("ask", 15, MUTED).move_to([4.3, 0.1, 0])
        auto_pill = RoundedRectangle(
            width=0.95, height=0.46, corner_radius=0.23, fill_color=MEM, fill_opacity=0.95, stroke_width=0
        ).move_to([5.25, 0.1, 0])
        auto_t = T("auto", 15, BG, SEMIBOLD).move_to([5.25, 0.1, 0])
        def_t = T("default", 14, MUTED).move_to([5.25, -0.43, 0])
        note = T("off stops new capture only", 14, MUTED).move_to([2.7, -1.0, 0], aligned_edge=LEFT)
        mode = VGroup(mode_lbl, mbox, off_t, ask_t, auto_pill, auto_t, def_t, note)
        self.play(FadeIn(mode), run_time=0.5)
        self.wait(1.2)

        ring = Circle(radius=0.22, stroke_color=TEXT, stroke_width=2).move_to(undo)
        self.play(Create(ring), run_time=0.2)
        self.play(ring.animate.scale(1.9).set_opacity(0), run_time=0.3)
        self.remove(ring)
        orb.to("idle")
        undone = T("Undone.", 20, TEXT, SEMIBOLD).move_to([-2.3, 0.1, 0], aligned_edge=LEFT)
        self.play(
            Transform(tt, undone),
            box.animate.set_stroke(MUTED),
            FadeOut(mem_chip, shift=DOWN * 0.1),
            FadeOut(mind),
            run_time=0.6,
        )
        self.wait(1.2)

        s2 = VGroup(kicker2, tail, ub, ut, toast, mode)
        self.hold(
            notes="Step 2: saving a fact is shown as a toast and undone in one click; mode gates new capture only."
        )

        # ---------------------------------------------------------------- step 3
        self.play(FadeOut(s2), orb.animate.move_to([5.6, 2.1, 0]).scale(0.7), run_time=0.7)
        orb.to("memory")

        kicker3 = T("3 · memory is a graph", 16, MUTED, MEDIUM).move_to([-5.9, 2.05, 0], aligned_edge=LEFT)
        ca = RoundedRectangle(
            width=5.0, height=2.5, corner_radius=0.25, fill_color=PANEL, fill_opacity=0.7, stroke_color=LINE
        ).move_to([-3.4, 0.45, 0])
        cb = RoundedRectangle(
            width=5.0, height=2.5, corner_radius=0.25, fill_color=PANEL, fill_opacity=0.7, stroke_color=LINE
        ).move_to([2.8, 0.45, 0])
        la = T("kept across chats", 16, TEXT, SEMIBOLD).move_to([-5.6, 1.45, 0], aligned_edge=LEFT)
        lb = T("this chat only", 16, TEXT, SEMIBOLD).move_to([0.5, 1.45, 0], aligned_edge=LEFT)

        a1 = chip("sister is Amal", MEM).move_to([-4.55, 0.65, 0])
        a2 = chip("greet Amal", MEM).move_to([-2.0, 0.65, 0])
        e1 = Arrow(a1.get_right(), a2.get_left(), buff=0.08, color=MUTED, stroke_width=1.5, tip_length=0.12)
        dl = T("derived", 14, MUTED).next_to(e1, UP, buff=0.06)
        b1 = chip("this chat: tired", MEM).move_to([1.45, 0.65, 0])
        b2 = chip("short answers", MEM).move_to([3.95, 0.65, 0])
        e2 = Arrow(b1.get_right(), b2.get_left(), buff=0.08, color=MUTED, stroke_width=1.5, tip_length=0.12)

        self.play(FadeIn(kicker3), FadeIn(ca), FadeIn(cb), run_time=0.4)
        self.play(FadeIn(la), FadeIn(lb), run_time=0.25)
        self.play(FadeIn(a1), FadeIn(a2), FadeIn(e1), FadeIn(dl), run_time=0.45)
        self.play(FadeIn(b1), FadeIn(b2), FadeIn(e2), run_time=0.35)
        self.wait(0.6)

        note1 = T("hiding a derived memory also hides its source", 16, MUTED).move_to([0, -1.35, 0])
        ring = Circle(radius=0.3, stroke_color=TEXT, stroke_width=2).move_to(a2)
        self.play(Create(ring), run_time=0.2)
        self.play(ring.animate.scale(1.6).set_opacity(0), run_time=0.3)
        self.remove(ring)
        self.play(a1.animate.set_opacity(0.25), a2.animate.set_opacity(0.25), FadeIn(note1), run_time=0.6)
        self.wait(0.7)

        self.play(a1.animate.set_opacity(1), a2.animate.set_opacity(1), FadeOut(note1), run_time=0.4)
        ring = Circle(radius=0.3, stroke_color=TEXT, stroke_width=2).move_to(a1)
        self.play(Create(ring), run_time=0.2)
        self.play(ring.animate.scale(1.6).set_opacity(0), run_time=0.3)
        self.remove(ring)

        asks = T("asks first", 14, MUTED).move_to([0, -0.92, 0])
        pv = card(6.2, 1.0, fill=ELEV, stroke=MEM).move_to([0, -1.55, 0])
        pv_t = T("Also hide: greet Amal", 17, TEXT).move_to([-2.7, -1.55, 0], aligned_edge=LEFT)
        yes = chip("yes", MEM).move_to([1.55, -1.55, 0])
        no = chip("no", MUTED).move_to([2.4, -1.55, 0])
        preview = VGroup(asks, pv, pv_t, yes, no)
        self.play(FadeIn(preview), run_time=0.4)
        self.wait(1.0)

        ring = Circle(radius=0.24, stroke_color=TEXT, stroke_width=2).move_to(yes)
        self.play(Create(ring), run_time=0.2)
        self.play(ring.animate.scale(1.7).set_opacity(0), run_time=0.3)
        self.remove(ring)
        self.play(
            a1.animate.set_opacity(0.25),
            a2.animate.set_opacity(0.25),
            FadeOut(preview),
            run_time=0.4,
        )
        self.play(a1.animate.set_opacity(1), a2.animate.set_opacity(1), run_time=0.3)

        note3 = T("delete: follows both ways, scrubs every copy", 16, MUTED).move_to([0, -2.15, 0])
        p1 = Dot(radius=0.07, color=TEXT).move_to(e1.get_start())
        p2 = Dot(radius=0.07, color=TEXT).move_to(e1.get_end())
        self.play(FadeIn(note3), run_time=0.25)
        self.play(p1.animate.move_to(e1.get_end()), p2.animate.move_to(e1.get_start()), run_time=0.5)
        self.remove(p1, p2)
        self.play(a1.animate.set_opacity(0.25), a2.animate.set_opacity(0.25), run_time=0.3)

        copies = VGroup(chip("snapshots", LINE), chip("proposals", LINE), chip("journal", LINE))
        copies.arrange(RIGHT, buff=0.5).move_to([0, -1.4, 0])
        self.play(FadeIn(copies), run_time=0.35)
        self.wait(0.7)
        self.play(*[c.animate.set_opacity(0).shift(UP * 0.15) for c in copies], run_time=0.7)
        self.remove(copies)
        self.wait(0.7)

        s3 = VGroup(kicker3, ca, cb, la, lb, a1, a2, e1, dl, b1, b2, e2, note3)
        self.hold(notes="Step 3: forgetting is a graph problem; a fact can leak through what it was derived from.")

        # ---------------------------------------------------------------- step 4
        self.play(FadeOut(s3), orb.animate.move_to([5.6, 1.35, 0]).scale(0.85), run_time=0.7)

        kicker4 = T("4 · voice commands", 16, MUTED, MEDIUM).move_to([-5.9, 2.05, 0], aligned_edge=LEFT)
        b1 = fbox("whole utterance", 2.6).move_to([-5.0, 1.45, 0])
        b2 = fbox("exact grammar", 2.6).move_to([-1.6, 1.45, 0])
        b3 = fbox("action", 1.8).move_to([1.6, 1.45, 0])
        a12 = Arrow(b1.get_right(), b2.get_left(), buff=0.1, color=MUTED, stroke_width=1.5, tip_length=0.12)
        a23 = Arrow(b2.get_right(), b3.get_left(), buff=0.1, color=MUTED, stroke_width=1.5, tip_length=0.12)

        miss = T("no match", 14, MUTED).move_to([-1.6, 1.03, 0])
        down = Arrow([-1.6, 0.95, 0], [-1.6, 0.72, 0], buff=0, color=MUTED, stroke_width=1.5, tip_length=0.1)
        b4 = fbox("classifier", 2.6).move_to([-1.6, 0.4, 0])
        b5 = fbox("action or normal chat", 3.0).move_to([1.9, 0.4, 0])
        a45 = Arrow(b4.get_right(), b5.get_left(), buff=0.1, color=MUTED, stroke_width=1.5, tip_length=0.12)
        self.play(FadeIn(kicker4), run_time=0.3)
        self.play(FadeIn(b1, shift=RIGHT * 0.2), FadeIn(a12), FadeIn(b2), FadeIn(a23), FadeIn(b3), run_time=0.6)
        self.play(FadeIn(miss), FadeIn(down), FadeIn(b4), FadeIn(a45), FadeIn(b5), run_time=0.5)

        # src: research/06-context-and-memory.md / "Three example utterances"
        rows = [
            (
                "Hey, dark mode please",
                'SetTheme(theme="dark")',
                'says "Dark mode on." · browser only',
            ),
            (
                "Turn memory off",
                'SetMemoryMode(mode="off", scope="chat")',
                'says "Memory is off for this chat."',
            ),
            (
                "Undo",
                "memory_undo_requested → undo_last_hide",
                'says "Brought back <memory>."',
            ),
        ]
        row_groups = VGroup()
        for i, (utter, action, spoken) in enumerate(rows):
            y = -0.45 - i * 0.7
            u = T(f'"{utter}"', 16, HEAR).move_to([-5.9, y, 0], aligned_edge=LEFT)
            arr = Arrow([-3.55, y, 0], [-3.05, y, 0], buff=0, color=MUTED, stroke_width=1.2, tip_length=0.08)
            act = T(action, 14, ACCENT_T).move_to([-2.9, y, 0], aligned_edge=LEFT)
            say = T(spoken, 15, MUTED).move_to([1.7, y, 0], aligned_edge=LEFT)
            row_groups.add(VGroup(u, arr, act, say))
        for i, row in enumerate(row_groups):
            if i == 1:
                orb.to("memory")
            self.play(FadeIn(row, shift=RIGHT * 0.15), run_time=0.45)
            self.wait(0.5)
        orb.to("idle")
        self.wait(0.6)

        self.sowhat("What Sarjy knows, and what it forgets, is on screen.")
        self.wait(1.0)
