# ruff: noqa: E501 (좌표 계산은 한 줄로 둔다)
"""카메라와 움직임. 모든 값은 시각만으로 정해져, 끊겼다가 이어서 그려도 같은 그림이 나온다."""

import math
from collections.abc import Sequence
from typing import Any

import bpy
from mathutils import Vector

Point = tuple[float, float, float]


def smooth(x: float) -> float:
    """천천히 떠나 천천히 닿는다."""
    x = min(1.0, max(0.0, x))
    return x * x * x * (x * (6 * x - 15) + 10)


def settle(x: float) -> float:
    """빠르게 떠나 천천히 닿는다. 나타나는 물체에 쓴다."""
    return 1 - (1 - min(1.0, max(0.0, x))) ** 4


def part(t: float, a: float, b: float) -> float:
    """t 가 a 와 b 사이의 어디쯤인지."""
    return min(1.0, max(0.0, (t - a) / (b - a)))


def mixed(a: Sequence[float], b: Sequence[float], k: float) -> Vector:
    return Vector(a).lerp(Vector(b), k)


class Lens:
    """장면의 카메라. look 으로 자리와 보는 곳을 정한다."""

    def __init__(self, size: tuple[int, int], mm: float = 50) -> None:
        self.data = bpy.data.cameras.new("카메라")
        self.it = bpy.data.objects.new("카메라", self.data)
        bpy.context.scene.collection.objects.link(self.it)
        bpy.context.scene.camera = self.it
        self.ratio = size[0] / size[1]
        self.data.sensor_width, self.data.sensor_fit, self.data.lens = 36, "HORIZONTAL" if self.ratio > 1 else "VERTICAL", mm
        self.data.sensor_height = 36
        self.size, self.half, self.shift = size, (size[0] / max(size), size[1] / max(size)), (0.0, 0.0)

    def room(self, box: Sequence[float]) -> None:
        """글이 없는 자리(픽셀). 보는 곳이 그 한가운데에 오도록 화면을 민다."""
        (w, h), (x0, y0, x1, y1), long = self.size, box, max(self.size)
        self.half = (x1 - x0) / long, (y1 - y0) / long
        self.shift = (w - x0 - x1) / 2 / long, (y0 + y1 - h) / 2 / long
        self.slide(1)

    def slide(self, k: float) -> None:
        """화면을 미는 정도. 0 이면 보는 곳이 화면의 한가운데다."""
        self.data.shift_x, self.data.shift_y = (v * k for v in self.shift)

    def fit(self, points: Sequence[Sequence[float]], way: Sequence[float], spare: float = 1.04, mm: float = 0) -> tuple[Point, Point]:
        """way 쪽에서 보아 점들이 모두 글이 없는 자리에 들어오는 가장 가까운 자리. (카메라, 보는 곳)"""
        lows, highs = ([f(p[i] for p in points) for i in range(3)] for f in (min, max))
        to = (Vector(lows) + Vector(highs)) / 2
        out = Vector(way).normalized()
        turn = (-out).to_track_quat("-Z", "Y")
        right, up = turn @ Vector((1, 0, 0)), turn @ Vector((0, 1, 0))
        each = 18 / (mm or self.data.lens)  # 거리 1 에서 긴 쪽 절반에 보이는 길이
        far = max(max(abs(v.dot(right)) / self.half[0], abs(v.dot(up)) / self.half[1]) / each + v.dot(out) for v in (Vector(p) - to for p in points))
        return tuple(to + out * far * spare), tuple(to)

    def look(self, at: Sequence[float], to: Sequence[float], mm: float = 0, up: str = "Y") -> None:
        at, to = Vector(at), Vector(to)
        self.it.location = at
        self.it.rotation_euler = (to - at).to_track_quat("-Z", up).to_euler()
        if mm:
            self.data.lens = mm

    def blur(self, to: Sequence[float] | None, stop: float = 2.8) -> None:
        """보는 곳만 또렷하게. None 이면 모두 또렷하다."""
        self.data.dof.use_dof = to is not None
        if to is not None:
            self.data.dof.focus_distance = (Vector(to) - self.it.location).length
            self.data.dof.aperture_fstop = stop

    def reach(self, w: float, h: float) -> float:
        """폭 w, 높이 h 인 면이 화면을 꽉 채우는 거리. 화면의 비율과 다르면 넘치는 쪽을 자른다."""
        long = 2 * math.tan(math.atan(36 / (2 * self.data.lens)))  # 거리 1 에서 긴 쪽에 보이는 길이
        wide, high = (long, long / self.ratio) if self.ratio > 1 else (long * self.ratio, long)
        return min(w / wide, h / high)


def along(keys: list[tuple[float, Point, Point]], t: float) -> tuple[Vector, Vector]:
    """(시각, 자리, 보는 곳)의 목록을 부드럽게 잇는다. 가운데 점에서 멈칫하지 않고, 처음과 끝에서는 선다."""
    if t <= keys[0][0]:
        return Vector(keys[0][1]), Vector(keys[0][2])
    if t >= keys[-1][0]:
        return Vector(keys[-1][1]), Vector(keys[-1][2])
    n = next(i for i in range(len(keys) - 1) if t < keys[i + 1][0])
    (ta, *a), (tb, *b) = keys[n], keys[n + 1]
    span, k = tb - ta, (t - ta) / (tb - ta)
    out = []
    for j in (0, 1):
        pa, pb = Vector(a[j]), Vector(b[j])
        va = (pb - Vector(keys[n - 1][j + 1])) / (tb - keys[n - 1][0]) if n else Vector((0, 0, 0))
        vb = (Vector(keys[n + 2][j + 1]) - pa) / (keys[n + 2][0] - ta) if n + 2 < len(keys) else Vector((0, 0, 0))
        k2, k3 = k * k, k * k * k
        out.append(
            pa * (2 * k3 - 3 * k2 + 1)
            + va * span * (k3 - 2 * k2 + k)
            + pb * (3 * k2 - 2 * k3)
            + vb * span * (k3 - k2)
        )
    return out[0], out[1]


def place(it: Any, at: Sequence[float] | None = None, turn: Sequence[float] | None = None, size: float | None = None) -> Any:  # fmt: skip
    """물체의 자리, 도는 각(도), 크기."""
    if at is not None:
        it.location = Vector(at)
    if turn is not None:
        it.rotation_euler = [math.radians(v) for v in turn]
    if size is not None:
        it.scale = (size, size, size)
    return it
