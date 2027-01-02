# ruff: noqa: E501 (좌표 계산은 한 줄로 둔다)
"""3D 장면. 함수 하나가 장면 하나이고, 무대를 꾸민 뒤 '몇 초에는 이렇게 보인다'를 정하는 함수를 돌려준다.

모델 이름, 색, 값, 화면 그림은 모두 밖에서 job 으로 온다. 다음 편에서는 설정만 바꾸면 된다.
가로(16:9)와 세로(9:16)는 자르는 것이 아니라 물체의 자리와 카메라를 따로 둔다.
"""

import math
from collections.abc import Callable
from typing import Any

import cameras as C  # noqa: N812
import charts
import materials as M  # noqa: N812
import objects as O  # noqa: E741, N812
from mathutils import Vector

Frame = Callable[[float], None]


class Kit:
    """장면이 쓰는 것들. 크기, 색, 그림, 길이, 그리고 카메라."""

    def __init__(self, job: dict[str, Any]) -> None:
        self.size, self.seconds, self.fps = tuple(job["size"]), job["seconds"], job["fps"]
        self.c, self.pics, self.data = job["colors"], job["pictures"], job["data"]
        self.seq, self.font = job.get("sequence", []), job["font"]
        self.tall = self.size[1] > self.size[0]
        self.lens = C.Lens(self.size, 50)
        self.lens.room(job["room"])
        self.last = self.seconds - 1 / self.fps

    def box(self, x: tuple[float, float], y: tuple[float, float], z: tuple[float, float]) -> list[C.Point]:
        """화면에 다 들어와야 하는 상자의 여덟 모서리."""
        return [(a, b, c) for a in x for b in y for c in z]

    def desk(self) -> tuple[C.Point, C.Point]:
        """노트북을 다 보여 준 뒤의 카메라. 다음 장면(값이 펼쳐짐, 화면 속으로)이 여기서 이어진다."""
        return self.lens.fit(self.box((-1.65, 1.65), (-0.2, 1.1), (0.15, 2.3)), (-1.1, -5.6, 0.95))

    def play(self, device: O.Device, t: float) -> None:
        """화면에 실제 녹화의 그 프레임을 넣는다."""
        if self.seq:
            device.screen.show(self.seq[min(len(self.seq) - 1, round(t * self.fps))])

    def drift(self, keys: list[tuple[float, C.Point, C.Point]], t: float, mm: float = 0) -> Vector:
        at, to = C.along(keys, t)
        self.lens.look(at, to, mm)
        return to


def stage(k: Kit, near: float = 5.0, far: float = 15.0) -> dict[str, Any]:
    """어두운 남색 공간, 격자가 비치는 바닥, 제품을 찍는 조명 셋."""
    M.sky(k.c["background"], k.c["glow"])
    ground = O.slab("바닥", 60, 60, 0.02, 0.5, M.floor(k.c["background"], k.c["planning"], 0.9, near, far), 0)
    ground.location.z = -0.01
    lamps = {
        "key": O.lamp("주 조명", (-4.5, -5.0, 6.0), (0, 0, 0.9), (4.0, 2.2), 420, "#E6EDFF"),
        "rim": O.lamp("뒤 조명", (3.4, 5.2, 4.2), (0, 0.3, 1.0), (5.5, 1.4), 420, "#6E93FF"),
        "top": O.lamp("위 조명", (0.5, 0.6, 6.4), (0, 0, 0.5), (6.0, 0.7), 210, "#FFFFFF"),
    }
    lamps["top"].data.use_shadow = False  # 눈에 띄지 않고 그리는 시간만 늘린다
    O.skip(lamps["rim"], ground)  # 뒤 조명은 물체의 모서리만 밝힌다. 바닥에 비치면 푸른 얼룩이 된다
    return lamps


def laptop(k: Kit) -> Frame:
    """어두운 공간에서 노트북이 열리고 카메라가 다가간다."""
    lamps = stage(k)
    d = O.laptop(k.pics["screen"], k.data.get("ratio", 1.6))
    power = {n: it.data.energy for n, it in lamps.items()}
    keys = [(0.0, *k.lens.fit(k.box((-1.65, 1.65), (-1.1, 1.1), (0, 2.3)), (-3.5, -7.0, 2.2), 1.2)), (k.last, *k.desk())]

    def frame(t: float) -> None:
        for n, it in lamps.items():
            it.data.energy = power[n] * (0.12 + 0.88 * C.smooth(C.part(t, 0.0, 1.6)))
        d.open(4 + 106 * C.smooth(C.part(t, 0.1, 1.9)))
        d.light(C.smooth(C.part(t, 1.2, 2.1)))
        k.play(d, t)
        k.drift(keys, t)
        k.lens.blur(d.middle()[0], 4.0)

    return frame


def unfold(k: Kit) -> Frame:
    """화면 속의 값이 카드가 되어 앞으로 펼쳐진다."""
    stage(k)
    d = O.laptop(k.pics["screen"], k.data.get("ratio", 1.6))
    d.open(110)
    shown = k.data["cards"]
    w, h = k.data["shape"]
    cards = [O.card(k.pics[c["picture"]], w, h, c["color"], k.c["glow"]) for c in shown]
    n = len(cards)
    spots = [(0, -2.0, 0.5 + h / 2 + (n - 1 - i) * (h + 0.14)) for i in range(n)] if k.tall else [((i - (n - 1) / 2) * (w + 0.22), -1.9 - 0.12 * abs(i - (n - 1) / 2) * -1, 1.22) for i in range(n)]  # fmt: skip
    start = d.middle()[0]
    wide, zs = (n - 1) * (w + 0.22) / 2 * (not k.tall) + w / 2, [z for _, _, z in spots]
    whole = k.box((-wide, wide), (-2.0, -1.9), (min(zs) - h / 2, max(zs) + h / 2))
    # 카드가 화면 밖으로 나가지 않게, 다 펼쳐지기 전에 카메라가 먼저 물러난다
    keys = [(0.0, *k.desk()), (1.25, *k.lens.fit(whole, (0.35, -7.0, 0.7), 1.16)), (k.last, *k.lens.fit(whole, (0.35, -7.0, 0.7)))]

    def frame(t: float) -> None:
        d.light(1 - 0.88 * C.smooth(C.part(t, 0.4, 1.6)))  # 카드의 글이 읽히게 뒤의 화면을 어둡게 한다
        d.root.location.y = 3.4 * C.smooth(C.part(t, 0.5, 2.4))  # 카드에 자리를 내주고 뒤로 물러난다
        k.play(d, t)
        for i, c in enumerate(cards):
            g = C.settle(C.part(t, 0.55 + i * 0.28, 1.95 + i * 0.28))
            up = Vector((0, 0, math.sin(g * math.pi) * 0.5))
            C.place(c.root, C.mixed(start, spots[i], g) + up, (0, 0, (1 - g) * (25 if i % 2 else -25)), 0.08 + 0.92 * g)
            c.alpha(min(1.0, g * 3))
        k.drift(keys, t)
        k.lens.blur(C.mixed(start, spots[n // 2], C.smooth(C.part(t, 0.5, 1.7))), 5.6)

    return frame


def models(k: Kit) -> Frame:
    """견주는 모델의 카드가 차례로 선다."""
    stage(k)
    w, h = k.data["shape"]
    cards = [O.card(k.pics[c["picture"]], w, h, c["color"], k.c["glow"]) for c in k.data["cards"]]
    n = len(cards)
    if k.tall:
        rest = [((0, 0.0, 0.12 + h / 2 + (n - 1 - i) * (h + 0.16)), 0.0) for i in range(n)]
    else:
        side = [i - (n - 1) / 2 for i in range(n)]
        rest = [((s * (w + 0.3), -0.35 * abs(s), h / 2 + 0.06), -7.0 * s) for s in side]
    xs, ys, zs = ([at[i] for at, _ in rest] for i in range(3))
    whole = k.box((min(xs) - w / 2, max(xs) + w / 2), (min(ys), max(ys)), (min(zs) - h / 2, max(zs) + h / 2))
    keys = [(0.0, *k.lens.fit(whole, (-1.7, -6.9, 1.2))), (k.last, *k.lens.fit(whole, (0.9, -6.5, 0.8)))]

    def frame(t: float) -> None:
        for i, (c, ((x, y, z), turn)) in enumerate(zip(cards, rest, strict=True)):
            g = C.settle(C.part(t, 0.15 + i * 0.35, 1.35 + i * 0.35))
            C.place(c.root, (x, y + (1 - g) * 2.4, z), (0, 0, turn + (1 - g) * 55))
            c.alpha(min(1.0, g * 2))
            M.brightness(c.band, 0.6 + 1.8 * g)
        k.drift(keys, t)
        k.lens.blur((0, 0, keys[0][2][2]), 8)

    return frame


def flow(k: Kit) -> Frame:
    """요청 → 모델의 판단 → CAVLET 의 실행 → 프로그램 → 결과를 다시 모델로. data.steps 의 때마다 그 자리가 밝아진다."""
    stage(k, 6, 17)
    shown, (w, h) = k.data["cards"], k.data["shape"]
    cards = [O.card(k.pics[c["picture"]], w, h, c["color"], k.c["glow"], strong=1.0) for c in shown]
    n = len(cards)
    if k.tall:
        spots = [((i - (n - 1) / 2) * (w + 0.12), 0.0, 4.35) for i in range(n)]
        hub_at, app_at = (0.0, 0.0, 2.85), (0.0, 0.2, 0.0)
    else:
        spots = [(-3.0, 0.0, 1.45 + ((n - 1) / 2 - i) * (h + 0.14)) for i in range(n)]
        hub_at, app_at = (0.0, 0.0, 1.45), (3.0, 0.1, 0.0)
    for c, at in zip(cards, spots, strict=True):
        C.place(c.root, at)
    ring = M.solid("고리", k.c["accent"], rough=0.35, glow=k.c["accent"], strength=1.0)
    hub = O.empty("캐블릿")
    hub.location = hub_at
    tilt = O.empty("세움", hub)
    tilt.rotation_euler.x = math.radians(90)
    O.slab("캐블릿 둘레", 1.72, 1.14, 0.3, 0.22, ring, 0.05, tilt)
    O.slab("캐블릿 몸", 1.64, 1.06, 0.4, 0.2, M.solid("캐블릿 몸", "#13204A", rough=0.25, coat=0.8), 0.05, tilt)
    O.flat("캐블릿 글", 1.64, 1.06, M.Picture(k.pics["hub"]).m, tilt, 0.215)
    app = O.monitor(k.pics["screen"], k.data.get("ratio", 1.6), 2.5)
    app.root.location = app_at
    app.light(0.8)

    line = M.glass("길", k.c["planning"], 0.28, k.c["planning"], 0.25)
    hx, hy, hz = hub_at
    ways, back = [], []
    for x, y, z in spots:
        if k.tall:
            ways.append(O.tube([(x, y, z - h / 2 - 0.04), (x * 0.6, y, 3.72), (x * 0.25, hy, hz + 0.6)], 0.016, line)[1])
        else:
            ways.append(O.tube([(x + w / 2 + 0.04, y, z), (-1.5, y, (z + hz) / 2), (hx - 0.88, hy, hz + (z - hz) * 0.25)], 0.016, line)[1])  # fmt: skip
    if k.tall:
        out = O.tube([(0, 0, hz - 0.6), (0, 0, hz - 0.75), (0, 0.1, 1.95 + 0.14)], 0.02, line)[1]
        back = O.tube([(1.32, 0.0, 1.3), (1.78, -0.1, 2.3), (1.55, -0.1, 3.6), (1.2, 0, 3.98)], 0.016, line)[1]
    else:
        out = O.tube([(hx + 0.88, hy, hz), (1.3, hy, hz), (app_at[0] - 1.32, hy, hz)], 0.02, line)[1]
        back = O.tube([(app_at[0], -0.15, 0.55), (1.5, -0.5, 0.12), (-1.5, -0.5, 0.12), (-3.0, -0.1, 0.45)], 0.016, line)[1]
    bead = {c: M.solid("구슬", c, rough=0.3, glow=c, strength=5.0) for c in {*(x["color"] for x in shown), k.c["accent"], k.c["good"]}}  # fmt: skip
    going = [(way, [O.ball(0.045, bead[c["color"]]) for _ in range(3)]) for way, c in zip(ways, shown, strict=True)]
    going.append((out, [O.ball(0.055, bead[k.c["accent"]]) for _ in range(4)]))
    coming = [O.ball(0.05, bead[k.c["good"]]) for _ in range(6)]
    tags = []
    for i, tag in enumerate(k.data.get("steps", [])):
        pic = M.Picture(k.pics[tag["picture"]])
        tw, th = tag["size"]
        it = O.empty("단계")
        it.rotation_euler.x = math.radians(90)
        it.location = tag["at"]
        O.flat("단계 글", tw, th, pic.m, it)
        tags.append((tag["from"], tag["what"], pic))
        pic.alpha(0)
        del i
    tops = [tag["at"][2] + tag["size"][1] / 2 for tag in k.data.get("steps", [])] + [z + h / 2 for _, _, z in spots]
    edge = max(abs(spots[0][0]) + w / 2, app_at[0] + 1.3)
    whole = k.box((-edge, edge), (-0.1, 0.1), (0.0, max(tops)))
    keys = [(0.0, *k.lens.fit(whole, (-2.2, -8.6, 1.5))), (k.last, *k.lens.fit(whole, (1.5, -8.2, 0.9)))]

    def frame(t: float) -> None:
        now = [what for at, what, _ in tags if t >= at]
        lit = lambda what: 1.0 if not tags or (now and now[-1] == what) else 0.0  # noqa: E731
        for at, _, pic in tags:
            pic.alpha(C.smooth(C.part(t, at, at + 0.5)))
        for c in cards:
            M.brightness(c.band, 0.8 + 2.6 * lit("model"))
        M.brightness(ring, 0.5 + 2.4 * lit("hub") + 0.25 * math.sin(t * 2.4))
        app.light(0.75 + 0.3 * lit("app"))
        k.play(app, t)
        begun = tags[0][0] if tags else 0.4
        for way, beads in going:
            for j, b in enumerate(beads):
                run = (t - begun) * 0.55 - j / len(beads)
                b.hide_render = run < 0
                b.location = O.spot_on(way, run % 1)
        after = next((at for at, what, _ in tags if what == "check"), 1.4)
        for j, b in enumerate(coming):
            run = (t - after) * 0.32 - j / len(coming)
            b.hide_render = run < 0
            b.location = O.spot_on(back, run % 1)
        k.drift(keys, t)

    return frame


def enter(k: Kit) -> Frame:
    """카메라가 노트북 화면 속으로 들어간다. 마지막 프레임은 그 순간의 실제 녹화와 똑같다."""
    stage(k)
    d = O.laptop(k.pics["screen"], k.data.get("ratio", 1.6))
    d.open(110)
    d.light(1)
    spot, out = d.middle()
    close = spot + out * k.lens.reach(*d.size)
    begin, a = k.desk()
    there = k.data.get("arrive", max(0.5, k.seconds - 0.4))

    def frame(t: float) -> None:
        g = C.smooth(C.part(t, 0.0, there))
        if k.data.get("leave"):  # 거꾸로 화면에서 나온다
            g = C.smooth(1 - C.part(t, k.seconds - there, k.last))
        k.play(d, t)
        swing = Vector((math.sin(g * math.pi) * -0.25, 0, math.sin(g * math.pi) * 0.15))
        k.lens.slide(1 - g)  # 다 들어가면 화면의 한가운데에 녹화의 한가운데가 온다
        k.lens.look(C.mixed(begin, close, g) + swing, C.mixed(a, spot, min(1.0, g * 1.25)))

    return frame


def tables(k: Kit) -> Frame:
    """폴더에서 시트가 나와 펼쳐진다."""
    stage(k, 6, 17)
    w, h = k.data["shape"]
    sheets = [O.paper(k.pics[s], w, h)[0] for s in k.data["sheets"]]
    box, door = O.folder(k.c["badge"])
    cols = 2 if k.tall or len(sheets) == 4 else 3
    rows = -(-len(sheets) // cols)
    gap = 0.2
    origin = (0.0, -0.4, 1.15) if k.tall else (0.9, -0.3, 1.5)
    spots = []
    for i in range(len(sheets)):
        r, c = divmod(i, cols)
        x = origin[0] + (c - (cols - 1) / 2) * (w + gap)
        z = (1.75 if k.tall else origin[2]) + ((rows - 1) / 2 - r) * (h + gap) + (1.2 if k.tall else 0)
        spots.append((x, origin[1] - 0.1 * (c - (cols - 1) / 2) ** 2, z))
    home = (0.0, 0.1, 0.0) if k.tall else (-3.35, 0.2, 0.0)
    box.location = home
    box.scale = (0.72, 0.72, 0.72)
    inside = Vector(home) + Vector((0, 0.02, 0.75))
    xs, zs = [x for x, _, _ in spots], [z for _, _, z in spots]
    whole = k.box((min(home[0] - 0.95, min(xs) - w / 2), max(home[0] + 0.95, max(xs) + w / 2)), (-0.4, 0.0), (0.0, max(zs) + h / 2))
    keys = [(0.0, *k.lens.fit(whole, (-2.4, -8.6, 1.5))), (k.last, *k.lens.fit(whole, (0.9, -7.9, 0.9)))]

    def frame(t: float) -> None:
        door.rotation_euler.x = math.radians(52 * C.smooth(C.part(t, 0.2, 1.1)))
        for i, s in enumerate(sheets):
            g = C.settle(C.part(t, 0.8 + i * 0.28, 2.3 + i * 0.28))
            at = C.mixed(inside, spots[i], g) + Vector((0, 0, math.sin(g * math.pi) * 0.9))
            side = spots[i][0] - origin[0]
            C.place(s, at, (0, 0, (1 - g) * 40 - side * 4), 0.42 + 0.58 * g)
            for part in s.children_recursive:
                part.hide_render = t < 0.5 + i * 0.05
        k.drift(keys, t)

    return frame


def grader(k: Kit) -> Frame:
    """빛의 띠가 문서를 훑고, 지나갈 때마다 확인한 항목이 하나씩 켜진다."""
    stage(k)
    ratio = k.data.get("ratio", 1.6)
    w = 2.9 if k.tall else 3.3
    h = w / ratio
    doc, _ = O.paper(k.pics["screen"], w, h)
    pw, ph = k.data["shape"]
    items = [O.card(k.pics[p], pw, ph, k.c["good"], k.c["glow"], 0.05, strong=0.0) for p in k.data["items"]]
    for c in items:
        c.parts[0].hide_render = True
        c.parts.pop(0)
    n = len(items)
    if k.tall:
        doc_at, spots = (0, 0, 3.55), [(0, -0.1, 2.2 - i * (ph + 0.1)) for i in range(n)]
    else:
        doc_at, spots = (-1.35, 0, 1.4), [(2.05, -0.15, 1.4 + ((n - 1) / 2 - i) * (ph + 0.12)) for i in range(n)]
    C.place(doc, doc_at, (0, 0, 0 if k.tall else 9))
    beam = O.slab("빛의 띠", w + 0.25, 0.02, 0.05, 0.008, M.solid("빛의 띠", k.c["accent"], glow=k.c["accent"], strength=7), 0, doc)
    wash = O.lamp("띠의 빛", (0, -0.35, 0), (0, 0.4, 0), (w, 0.15), 22, k.c["accent"])
    wash.parent = doc
    left, right = doc_at[0] - w / 2, max(doc_at[0] + w / 2, spots[0][0] + pw / 2)
    whole = k.box((left, right), (-0.15, 0.0), (min(doc_at[2] - h / 2, spots[-1][2] - ph / 2), max(doc_at[2] + h / 2, spots[0][2] + ph / 2)))
    keys = [(0.0, *k.lens.fit(whole, (-1.6, -7.6, 0.7))), (k.last, *k.lens.fit(whole, (0.9, -7.2, 0.4)))]
    sweep = k.data.get("sweep", max(2.0, k.seconds - 2.0))

    def frame(t: float) -> None:
        g = C.part(t, 0.5, sweep)
        beam.location = wash_at = (0, -0.05, h / 2 - h * g)
        wash.location = (0, -0.4, wash_at[2])
        beam.hide_render = wash.hide_render = not 0 < g < 1
        for i, c in enumerate(items):
            a = C.settle(C.part(g, (i + 0.7) / (n + 0.3), (i + 0.7) / (n + 0.3) + 0.12))
            x, y, z = spots[i]
            C.place(c.root, (x + (1 - a) * (0 if k.tall else 0.5), y, z - (1 - a) * (0.2 if k.tall else 0)), (0, 0, 0 if k.tall else -8))
            c.alpha(a)
        k.drift(keys, t)

    return frame


def bars(k: Kit) -> Frame:
    """막대나 칸으로 값을 견준다. 카메라는 비스듬히 시작해, 값을 읽을 때는 정면에 선다."""
    stage(k)
    return charts.build(k)


def logo(k: Kit) -> Frame:
    """CAVLET 의 글자에 빛이 지나간다."""
    lamps = stage(k)
    face = M.solid("글자 앞", "#F2F6FF", rough=0.3, coat=1.0, glow="#DCE6FF", strength=0.42)
    side = M.solid("글자 옆", k.c["badge"], rough=0.3, metal=0.4, glow=k.c["badge"], strength=0.25)
    size = k.data.get("letters", 0.78 if k.tall else 1.25)
    word = O.letters(k.data["text"], k.font, size, 0.11, face, side)
    z = size * 0.36 + 0.04
    word.location = (0, 0, z)
    base = O.slab("밑줄", size * 3.1, 0.05, 0.035, 0.015, M.solid("밑줄", k.c["accent"], glow=k.c["accent"], strength=2.4), 0.006)
    sweep = O.lamp("지나가는 빛", (0, -2.2, 2.4), (0, 0, z), (0.35, 2.4), 0, "#FFFFFF")
    half = size * (1.72 if k.tall else 1.95)
    whole = k.box((-half, half), (-0.2, 0.1), (0.0, z * 2))
    keys = [(0.0, *k.lens.fit(whole, (-1.9, -6.6, 0.7), 1.12)), (k.last, *k.lens.fit(whole, (0.0, -5.7, 0.55)))]
    power = {n: it.data.energy for n, it in lamps.items()}

    def frame(t: float) -> None:
        up = C.smooth(C.part(t, 0.0, 1.2))
        for n, it in lamps.items():
            it.data.energy = power[n] * (0.1 + 0.9 * up)
        g = C.smooth(C.part(t, 0.3, 2.4))
        sweep.location.x = -4 + 8 * g
        sweep.data.energy = 260 * math.sin(math.pi * g)
        base.location = (0, -0.28, 0.02)
        base.scale.x = max(0.001, C.settle(C.part(t, 0.5, 1.6)))
        k.drift(keys, t)

    return frame


SCENES = {f.__name__: f for f in (laptop, unfold, models, flow, enter, tables, grader, bars, logo)}
