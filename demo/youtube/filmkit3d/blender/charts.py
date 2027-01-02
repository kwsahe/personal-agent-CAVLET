"""값을 견주는 3D 그래프. 높이는 0에서 시작해 값에 정비례하고, 막대는 모두 카메라에서 같은 거리에 선다.

다 자란 뒤에는 정면에서 긴 렌즈로 본다. 원근 때문에 앞의 막대가 커 보이는 일이 없다.
"""

import math
from collections.abc import Callable
from typing import Any

import cameras as C  # noqa: N812
import materials as M  # noqa: N812
import objects as O  # noqa: E741, N812


def build(k: Any) -> Callable[[float], None]:
    rows, high = k.data["bars"], 2.25
    n, whole = len(rows), k.data.get("whole", 0)
    wide, gap = (0.95, 0.38) if k.tall else (1.25, 0.95)
    most = max([r["value"] or 0 for r in rows], default=0) or 1
    made, base = [], 0.36  # 이름을 새긴 받침의 높이. 막대는 그 위에서 시작한다
    for i, r in enumerate(rows):
        x = (i - (n - 1) / 2) * (wide + gap)
        stone = M.solid("받침", "#1B2747", rough=0.35, coat=0.6)
        foot = O.slab("받침", wide + gap * 0.86, 0.9, base, 0.07, stone, 0.012)
        foot.location = (x, 0, base / 2)
        name = O.empty("이름")
        name.rotation_euler.x = math.radians(90)
        name.location = (x, -0.46, base / 2)
        nw, nh = r["name_size"]
        O.flat("이름 글", nw, nh, M.Picture(k.pics[r["name"]]).m, name)
        value = O.empty("값")
        value.rotation_euler.x = math.radians(90)
        vw, vh = r["text_size"]
        said = M.Picture(k.pics[r["text"]])
        O.flat("값 글", vw, vh, said.m, value)
        full = (r["value"] or 0) / (whole or most) * high
        if whole:
            each = high / whole
            on = M.solid("찬 칸", r["color"], rough=0.3, coat=0.7, glow=r["color"], strength=0.55)
            off = M.glass("빈 칸", "#33456F", 0.22)
            for j in range(whole if r["value"] is not None else 0):  # 재지 않은 모델에 빈 칸을 세우면 0점으로 보인다
                it = O.slab("칸", wide * 0.86, 0.6, each * 0.82, 0.07, on if j < (r["value"] or 0) else off, 0.02)
                it.location = (x, 0, base + each * (j + 0.5))
                made.append((i, j, it, j < (r["value"] or 0)))
        elif r["value"] is not None:
            mat = M.solid("막대", r["color"], rough=0.3, coat=0.7, glow=r["color"], strength=0.45)
            it = O.slab("막대", wide * 0.8, 0.6, 1.0, 0.07, mat, 0.02)
            it.location = (x, 0, 0)
            made.append((i, full, it, True))
        r.update(at=x, full=high if whole and r["value"] is not None else full, label=value, said=said)
    side = (n - 1) * (wide + gap) / 2 + (wide + gap * 0.86) / 2
    top = base + high + 0.1 + max(r["text_size"][1] for r in rows)
    whole_box = k.box((-side, side), (-0.46, 0.3), (0.0, top))
    ready = k.data.get("ready", min(k.seconds * 0.45, 3.4))  # 이때부터 정면에 서서 움직이지 않는다
    start = k.lens.fit(whole_box, (-6.2, -12.2, 2.8), 1.1, 85)
    keys = [(0.0, *start), (ready, *k.lens.fit(whole_box, (0.0, -15.5, 0.13), 1.02, 85))]

    def frame(t: float) -> None:
        for i, what, it, lit in made:
            if whole:
                start = 0.3 + i * 0.25 + what * 0.09
                g = C.settle(C.part(t, start, start + 0.45))
                it.scale = (max(0.001, g),) * 3
                it.hide_render = g <= 0
            else:
                g = C.settle(C.part(t, 0.3 + i * 0.25, 1.9 + i * 0.25))
                tall = max(0.012, what * g)
                it.scale = (1, 1, tall)
                it.location.z = base + tall / 2
            del lit
        for i, r in enumerate(rows):
            g = C.settle(C.part(t, 0.3 + i * 0.25, 1.9 + i * 0.25))
            r["label"].location = (r["at"], -0.34, base + r["full"] * (1 if whole else g) + r["text_size"][1] / 2 + 0.1)
            r["said"].alpha(C.smooth(C.part(t, 1.2 + i * 0.25, 1.9 + i * 0.25)))
        k.drift(keys, t, 85)

    last = 0.25 * (n - 1)
    frame.rest = max(ready, 1.9 + last, 0.75 + last + 0.09 * whole)  # type: ignore[attr-defined]  이 뒤로는 그림이 바뀌지 않는다
    return frame
