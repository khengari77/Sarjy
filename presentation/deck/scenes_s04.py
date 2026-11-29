"""Act II, scene 4: the system map. See ../SCENE_PLAN.md section 5."""

# ruff: noqa: F403, F405

import json
from math import asin, cos, radians, sin, sqrt

from common import *  # noqa: F403

LON0, LON1 = -3.0, 14.0
LAT0, LAT1 = 31.0, 54.0
MICROS_PER_KM = 5.0  # src: SCENE_PLAN.md scene 4 / light in fibre, about 5 microseconds per km one way
EARTH_KM = 6371.0088

# name, lat, lon, role, dot colour. Coordinates from the scene brief; roles from research/03-system-map.md.
CITIES = [
    ("Tripoli", 32.89, 13.19, "you", HEAR),
    ("Frankfurt", 50.11, 8.68, "voice worker (LiveKit eu-central)", ACCENT_T),
    ("Aachen", 50.78, 6.08, "CranL edge, in front of API", ACCENT_T),
    ("Netherlands", 52.37, 4.90, "API on CranL", ACCENT_T),
    ("London", 51.51, -0.13, "database (Supabase)", ACCENT_T),
]

# hops drawn on the map: (from index, to index)
HOPS = [(1, 2), (2, 3), (3, 4)]


def _cut(a, b, axis, value):
    """Intersection of segment a-b with a longitude (axis 0) or latitude (axis 1) line."""
    if axis == 0:
        t = (value - a[0]) / (b[0] - a[0])
        return (value, a[1] + t * (b[1] - a[1]))
    t = (value - a[1]) / (b[1] - a[1])
    return (a[0] + t * (b[0] - a[0]), value)


def _clip(points, keep, axis, value):
    """Sutherland-Hodgman clip of one ring against one side of the map box."""
    out = []
    for i, b in enumerate(points):
        a = points[i - 1]
        a_in, b_in = keep(a), keep(b)
        if b_in:
            if not a_in:
                out.append(_cut(a, b, axis, value))
            out.append(b)
        elif a_in:
            out.append(_cut(a, b, axis, value))
    return out


def _rings(geometry):
    if geometry["type"] == "Polygon":
        return geometry["coordinates"]
    return [ring for poly in geometry["coordinates"] for ring in poly]


def _land(w, h, left, bottom):
    """Natural Earth 110 m land, clipped to the western-Europe / North-Africa box."""
    data = json.loads((HERE / "data" / "land.geojson").read_text())
    polys = []
    for feature in data["features"]:
        for ring in _rings(feature["geometry"]):
            pts = [(p[0], p[1]) for p in ring]
            if len(pts) > 1 and pts[0] == pts[-1]:
                pts.pop()
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            if max(xs) < LON0 or min(xs) > LON1 or max(ys) < LAT0 or min(ys) > LAT1:
                continue
            for keep, axis, value in (
                (lambda p: p[0] >= LON0, 0, LON0),
                (lambda p: p[0] <= LON1, 0, LON1),
                (lambda p: p[1] >= LAT0, 1, LAT0),
                (lambda p: p[1] <= LAT1, 1, LAT1),
            ):
                pts = _clip(pts, keep, axis, value)
                if not pts:
                    break
            if len(pts) < 3:
                continue
            screen = [
                [
                    left + (lon - LON0) / (LON1 - LON0) * w,
                    bottom + (lat - LAT0) / (LAT1 - LAT0) * h,
                    0,
                ]
                for lon, lat in pts
            ]
            polys.append(
                Polygon(
                    *screen,
                    fill_color=ELEV,
                    fill_opacity=1,
                    stroke_color=LINE,
                    stroke_width=1.2,
                )
            )
    return VGroup(*polys)


def _haversine_km(a, b):
    lat1, lon1 = radians(a[0]), radians(a[1])
    lat2, lon2 = radians(b[0]), radians(b[1])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return 2 * EARTH_KM * asin(sqrt(h))


def _nearest_10(value):
    return int(round(value / 10.0)) * 10


def _floor_ms(km):
    # 5 microseconds per km, one way; rounded to the nearest whole millisecond for the caption.
    return max(1, int(round(km * MICROS_PER_KM / 1000.0)))


def _responsibility(name, owns, never):
    w, h = 2.16, 2.05
    box = card(w, h, fill=PANEL)
    head = T(name, 18, TEXT, SEMIBOLD)
    body = VGroup(
        T("owns:", 14, ACCENT_T, MEDIUM),
        *[T(line, 14, TEXT) for line in owns],
        T("never:", 14, MUTED, MEDIUM),
        *[T(line, 14, MUTED) for line in never],
    ).arrange(DOWN, buff=0.05, aligned_edge=LEFT)
    inner = VGroup(head, body).arrange(DOWN, buff=0.13, aligned_edge=LEFT)
    inner.align_to(box.get_corner(UL), UL).shift(RIGHT * 0.13 + DOWN * 0.12)
    return VGroup(box, inner)


def _providers():
    w, h = 4.2, 1.4
    box = card(w, h, fill=PANEL)
    head = T("Providers", 18, TEXT, SEMIBOLD)
    body = VGroup(
        VGroup(T("owns:", 14, ACCENT_T, MEDIUM), T("rented speech and language", 14, TEXT)).arrange(RIGHT, buff=0.1),
        VGroup(T("never:", 14, MUTED, MEDIUM), T("gets the whole turn", 14, MUTED)).arrange(RIGHT, buff=0.1),
        VGroup(
            *[
                chip(tag, ACCENT_T, size=14, padx=0.12, pady=0.035)
                for tag in ("Deepgram", "DeepSeek", "Jev", "Open-Meteo")
            ]
        ).arrange(RIGHT, buff=0.13),
    ).arrange(DOWN, buff=0.09, aligned_edge=LEFT)
    inner = VGroup(head, body).arrange(DOWN, buff=0.1, aligned_edge=LEFT)
    inner.align_to(box.get_corner(UL), UL).shift(RIGHT * 0.14 + DOWN * 0.1)
    return VGroup(box, inner)


class S04SystemMap(Deck):
    NUM = 4
    ACT = "II · How Sarjy works"
    TITLE = "Who does what, and where"
    LIT = ()

    def build(self):
        self.begin_beat()
        mm = minimap((), 1.55).move_to([0, 2.38, 0])

        names = ["Browser", "LiveKit", "Worker", "API", "Database"]
        owns = [
            ["shows the call"],
            ["carries the audio"],
            ["speech, model, voice"],
            ["identity, memory,", "budgets, commands"],
            ["durable truth"],
        ]
        never = [
            ["holds provider", "secrets"],
            ["records the call"],
            ["touches Postgres"],
            ["takes client", "transcripts"],
            ["stores raw audio"],
        ]
        xs = [-5.0, -2.5, 0.0, 2.5, 5.0]
        cards = VGroup()
        for x, name, own, nev in zip(xs, names, owns, never, strict=True):
            c = _responsibility(name, own, nev).move_to([x, 0.82, 0])
            cards.add(c)

        prov = _providers().move_to([0.0, -1.5, 0])

        # the packet path: a bus under the cards, then down from the worker to the providers
        bus_y = -0.45
        bus = VGroup(
            Line([xs[0], bus_y, 0], [xs[-1], bus_y, 0], stroke_color=LINE, stroke_width=2),
            *[Line([x, -0.2, 0], [x, bus_y, 0], stroke_color=LINE, stroke_width=2) for x in xs],
        )
        fork = Line([xs[2], bus_y, 0], [xs[2], -0.8, 0], stroke_color=LINE, stroke_width=2)
        packet = VGroup(
            Circle(radius=0.17, stroke_color=ACCENT_T, stroke_opacity=0.35, stroke_width=2),
            Dot(radius=0.08, color=ACCENT_T),
        ).move_to([xs[0], bus_y, 0])
        packet_fork = packet.copy().move_to([xs[2], bus_y, 0])

        self.play(FadeIn(mm), LaggedStart(*[FadeIn(c, shift=UP * 0.25) for c in cards], lag_ratio=0.12), run_time=1.2)
        self.play(FadeIn(prov, shift=UP * 0.2), run_time=0.5)
        self.play(Create(bus), Create(fork), run_time=0.7)
        self.wait(1.8)
        self.add(packet, packet_fork)
        self.play(
            AnimationGroup(
                *[packet.animate.move_to([x, bus_y, 0]) for x in xs[1:]],
                lag_ratio=1,
                run_time=2.4,
            ),
            Succession(Wait(0.55), packet_fork.animate.move_to([xs[2], -0.72, 0]), run_time=1.2),
        )
        self.wait(4.5)
        self.hold(
            notes="One turn touches six jobs: the browser shows, LiveKit carries, the worker streams, "
            "the API owns the rules, the database keeps the truth, and providers rent the skills."
        )

        # shrink the full map into the corner minimap, clear the cards for the terrain
        self.play(
            FadeOut(cards, bus, fork, packet, packet_fork, prov),
            mm.animate.scale(0.8 / 1.55).move_to([W / 2 - 3.0, H / 2 - 0.7, 0]),
            run_time=0.9,
        )

        # --- step 2: the terrain -------------------------------------------------
        map_w, map_h = 6.65, 5.4
        left, bottom = -6.4, -2.55
        map_card = card(map_w, map_h, fill=BG, r=0.12).move_to([left + map_w / 2, bottom + map_h / 2, 0])
        land = _land(map_w, map_h, left, bottom)

        def at(lat, lon):
            return [
                left + (lon - LON0) / (LON1 - LON0) * map_w,
                bottom + (lat - LAT0) / (LAT1 - LAT0) * map_h,
                0,
            ]

        points = [at(c[1], c[2]) for c in CITIES]
        city = VGroup()
        for i, city_row in enumerate(CITIES):
            p = points[i]
            dot = Circle(radius=0.17, fill_color=city_row[4], fill_opacity=1, stroke_width=0)
            num = T(str(i + 1), 15, BG, SEMIBOLD).move_to(p)
            city.add(VGroup(dot.move_to(p), num))

        legend = VGroup()
        for i, (name, _lat, _lon, role, col) in enumerate(CITIES):
            marker = Circle(radius=0.09, fill_color=col, fill_opacity=1, stroke_width=0)
            number = T(str(i + 1), 14, BG, SEMIBOLD).move_to(marker)
            label = T(f"{name} — {role}", 14, TEXT)
            legend.add(VGroup(VGroup(marker, number), label).arrange(RIGHT, buff=0.12))
        legend.arrange(DOWN, buff=0.04, aligned_edge=LEFT)

        panel_left = 0.7
        side_head = T("where the time sits", 20, TEXT, SEMIBOLD).move_to([panel_left, 2.66, 0], aligned_edge=LEFT)
        legend.next_to(side_head, DOWN, buff=0.14).align_to(side_head, LEFT)
        divider = Line([0.65, 1.18, 0], [6.25, 1.18, 0], stroke_color=LINE, stroke_width=1)

        physics = VGroup(
            T("physics", 16, ACCENT_T, MEDIUM),
            T("light in fibre: 5 µs per km one way", 14, MUTED),
        ).arrange(DOWN, buff=0.07, aligned_edge=LEFT)
        physics.move_to([panel_left, 0.88, 0], aligned_edge=LEFT)

        hop_rows = VGroup()
        for a, b in HOPS:
            km = _nearest_10(_haversine_km((CITIES[a][1], CITIES[a][2]), (CITIES[b][1], CITIES[b][2])))
            hop_rows.add(
                T(
                    f"{CITIES[a][0]} to {CITIES[b][0]}  ·  ~{km} km  ·  {_floor_ms(km)} ms floor",
                    14,
                    TEXT,
                )
            )
        hop_rows.arrange(DOWN, buff=0.05, aligned_edge=LEFT).next_to(physics, DOWN, buff=0.14).align_to(physics, LEFT)

        measured = VGroup(
            T("measured", 16, ACCENT_T, MEDIUM),
            T(
                "database round trip through the pooler: ~40 ms", 15, TEXT
            ),  # src: SCENE_PLAN.md scene 4 / pooler p50 37.7 ms
            T("about 250 ms outside the handler", 15, TEXT),  # src: deck/data/phases.json / p50 247 ms
            T("on every worker-to-API call", 14, TEXT),
            T("cause not proven: edge or network", 14, MUTED),
        )
        measured[0].move_to([panel_left, -0.3, 0], aligned_edge=LEFT)
        measured[1].next_to(measured[0], DOWN, buff=0.08).align_to(side_head, LEFT)
        measured[2].next_to(measured[1], DOWN, buff=0.06).align_to(side_head, LEFT)
        measured[3].next_to(measured[2], DOWN, buff=0.04).align_to(side_head, LEFT)
        measured[4].next_to(measured[3], DOWN, buff=0.08).align_to(side_head, LEFT)

        api_km = sum(_haversine_km((CITIES[a][1], CITIES[a][2]), (CITIES[b][1], CITIES[b][2])) for a, b in HOPS[:2])
        comparison = VGroup(
            VGroup(
                T(f"{_floor_ms(api_km)} ms", 36, ACCENT_T, SEMIBOLD),
                T("light, worker to API", 14, MUTED),
            ).arrange(DOWN, buff=0.04),
            VGroup(
                T("250 ms", 36, TEXT, SEMIBOLD),  # src: deck/data/phases.json / p50 247 ms
                T("measured, every call", 14, MUTED),
            ).arrange(DOWN, buff=0.04),
        ).arrange(RIGHT, buff=0.85)
        comparison.move_to([3.3, -1.9, 0])

        self.play(FadeIn(map_card), FadeIn(land), run_time=0.9)
        self.wait(3.0)
        self.play(LaggedStart(*[FadeIn(c, scale=0.8) for c in city], lag_ratio=0.12), run_time=0.7)
        self.play(
            FadeIn(side_head), FadeIn(divider), LaggedStart(*[FadeIn(r) for r in legend], lag_ratio=0.1), run_time=0.8
        )
        self.wait(1.5)
        self.play(FadeIn(physics), LaggedStart(*[FadeIn(r) for r in hop_rows], lag_ratio=0.15), run_time=0.7)

        arcs = VGroup()
        arc_labels = VGroup()
        label_pos = [(-2.95, 1.18), (-2.1, 2.32), (-4.45, 2.38)]
        for (a, b), pos in zip(HOPS, label_pos, strict=True):
            arc = ArcBetweenPoints(points[a], points[b], angle=-0.55, stroke_color=ACCENT_T, stroke_width=3.0)
            arcs.add(arc)
            mid = arc.point_from_proportion(0.5)
            km = _nearest_10(_haversine_km((CITIES[a][1], CITIES[a][2]), (CITIES[b][1], CITIES[b][2])))
            lab = T(f"~{km} km", 14, TEXT).add_background_rectangle(color=BG, opacity=0.75, buff=0.05)
            lab.move_to([pos[0], pos[1], 0])
            leader = Line(mid, lab.get_center(), stroke_color=LINE, stroke_width=1.5, stroke_opacity=0.9)
            arc_labels.add(VGroup(leader, lab))

        self.play(Create(arcs), run_time=0.8)
        self.play(FadeIn(arc_labels), run_time=0.4)
        self.wait(2.0)
        dots = VGroup(*[Dot(radius=0.07, color=ACCENT_T) for _ in arcs])
        self.play(*[MoveAlongPath(d, arc) for d, arc in zip(dots, arcs, strict=True)], run_time=1.8, rate_func=linear)
        self.play(FadeOut(dots), run_time=0.2)
        self.play(FadeIn(measured), run_time=0.8)
        self.play(FadeIn(comparison), run_time=0.6)
        self.wait(4.5)
        map_group = VGroup(map_card, land, city, arcs)
        side_group = VGroup(side_head, legend, divider, physics, hop_rows, measured, comparison)
        self.hold(
            notes="Distance is not the cost. Light needs about two milliseconds on these hops; "
            "we measure forty on the database and a quarter second around every call, and we do not know yet whether the edge or the network owns it."
        )

        # --- step 3: the rules of the game --------------------------------------
        self.play(
            map_group.animate.set_opacity(0.22),
            side_group.animate.set_opacity(0),
            FadeOut(arc_labels),
            run_time=0.7,
        )
        rules_head = T("the rules of the game", 26, TEXT, SEMIBOLD).move_to([0, 2.1, 0])
        self.play(FadeIn(rules_head, shift=UP * 0.2), run_time=0.6)
        self.wait(2.5)

        rules = [
            "free hosting, one EU region",  # src: research/05-sacrifices-ledger.md / free plan, one EU region
            "one language model (DeepSeek)",  # src: research/05-sacrifices-ledger.md / one LLM
            "daily money caps",  # src: research/05-sacrifices-ledger.md / spend ceilings
            "1,000 call minutes a month",  # src: SCENE_PLAN.md scene 4 / call minutes
        ]
        chips = VGroup(*[chip(t, ACCENT_T, size=20, padx=0.4, pady=0.16) for t in rules])
        for c, pos in zip(chips, [(-2.55, 0.75), (2.55, 0.75), (-2.55, -0.55), (2.55, -0.55)], strict=True):
            c.move_to([pos[0], pos[1], 0])
        self.play(LaggedStart(*[FadeIn(c, shift=DOWN * 1.0) for c in chips], lag_ratio=0.25), run_time=1.8)
        self.wait(5.0)

        self.sowhat("Physics allows single-digit milliseconds; every call pays a quarter second.")
        self.wait(2.5)
