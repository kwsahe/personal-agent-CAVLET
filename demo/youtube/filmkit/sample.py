# ruff: noqa: E501 (한 줄로 읽히는 계산은 나누지 않는다)
"""레이아웃 시험용 가상 기록. 실제 프로그램을 찍은 것이 아니라 도형을 그린 것이다.

템플릿이 다른 프로그램, 다른 모델, 다른 화면 크기에서도 도는지 볼 때 쓴다.
모든 장면에 ‘레이아웃 테스트’라고 적히고, 시연 완성본으로 쓰지 않는다. 새 어댑터를 만들 때 본보기로 삼아도 된다.
"""

import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from filmkit.record import Action, Click, Material, Recording

SIZE = (1280, 960)
WINDOW = (80, 60, 1120, 840)
PAGE = (100, 180, 1080, 640)
XS, YS = (240, 520, 800, 1040), (300, 360, 420, 480, 540)
OPEN, SAVE = (180, 120), (1080, 120)  # 단추 두 개의 가운데
HEAD = ("항목", "수량", "값")
KEY = 0.25  # 글자 하나를 치는 데 걸리는 초


def font(size: int) -> Any:
    try:
        return ImageFont.truetype("malgun.ttf", size)
    except OSError:
        return ImageFont.load_default(size)


class Drawn:
    """기록의 시각에 맞춰 그린 화면. 실제 어댑터에서는 녹화 원본을 읽고 개인정보를 가리는 자리다."""

    def __init__(self, rows: list[tuple[str, ...]], times: list[float]) -> None:
        self.rows, self.times = rows, times

    def at(self, t: float) -> Image.Image:
        return self.draw(sum(x <= t for x in self.times), t >= 5, t >= 26.2)

    @lru_cache(maxsize=4)  # noqa: B019 장면 하나를 만드는 동안만 산다
    def draw(self, cells: int, opened: bool, saved: bool) -> Image.Image:
        im = Image.new("RGB", SIZE, "#cfd8e6")
        d, f = ImageDraw.Draw(im), font(24)
        if not opened:
            return im
        x, y, w, h = WINDOW
        d.rectangle((x, y, x + w, y + h), fill="#ffffff", outline="#8a94a8", width=2)
        d.rectangle((x, y, x + w, y + 100), fill="#e8edf6")
        for (bx, by), name in ((OPEN, "도형"), (SAVE, "저장됨" if saved else "저장")):
            d.rectangle((bx - 60, by - 24, bx + 60, by + 24), fill="#ffffff", outline="#8a94a8", width=2)
            d.text((bx, by), name, font=f, fill="#222222", anchor="mm")
        for gx in XS:
            d.line((gx, YS[0], gx, YS[-1]), fill="#000000", width=2)
        for gy in YS:
            d.line((XS[0], gy, XS[-1], gy), fill="#000000", width=2)
        for i, s in enumerate(sum(self.rows, ())[:cells]):
            r, c = divmod(i, 3)
            d.text((XS[c] + 16, (YS[r] + YS[r + 1]) // 2), s, font=f, fill="#111111", anchor="lm")
        return im

    def close(self) -> None: ...


def record(key: str, rows: list[tuple[str, ...]]) -> Recording:
    """2초에 요청, 5초에 창을 열고, 10초부터 표를 채우고, 26초에 저장을 누르고, 30초에 끝난다."""
    flat = sum(rows, ())
    times = [10 + 0.9 * i for i in range(len(flat))]
    acts = [
        Action(4, 6, "shape_open", "EXECUTING", "도형 편집기 열기", "도형 편집기"),
        Action(10, times[-1] + 1, "shape_table", "TYPING", "표 채우기", "4줄 × 3칸"),
        Action(25, 27, "shape_save", "EXECUTING", "파일로 저장", "예시.shape"),
    ]
    path = [(0, 640, 480), (5, *OPEN), (9, 640, 700), (25, 640, 700), (26, *SAVE), (99, *SAVE)]

    def cursor(t: float) -> tuple[int, int]:
        (a, ax, ay), (b, bx, by) = next(p for p in zip(path, path[1:], strict=False) if p[0][0] <= t <= p[1][0])
        k = (t - a) / (b - a)
        return round(ax + (bx - ax) * k), round(ay + (by - ay) * k)

    def caret(t: float) -> tuple[int, int, int] | None:
        if not acts[1].at <= t <= acts[1].end:
            return None
        r, c = divmod(sum(x <= t for x in times) - 1, 3)
        return XS[c] + 60, (YS[r] + YS[r + 1]) // 2 + 14, 28

    return Recording(
        key=key, size=SIZE, start=0, asked=2, end=30, last=36, request=["가상 요청: 도형 편집기로 표를 만들고", "예시 파일로 저장해줘."],
        actions=acts, clicks=[Click(5, *OPEN, "shape"), Click(26, *SAVE, "shape")], calls=[2.5, 8, 24, 28], page=PAGE,
        targets={"shape": (120, 48)}, checking=[(28.5, 30)], checks=[("가상 검사: 파일이 있음", True), ("가상 검사: 표가 있음", True)],
        cost=lambda t: "0원", cursor=cursor, caret=caret, typing=caret,
        window=lambda t: ("shape", WINDOW) if t >= 5 else None, open=lambda t: Drawn(rows, times),
    )  # fmt: skip


def load(source: dict[str, Any], base: Path) -> Material:
    """source 의 rows 로 두 기록을 만든다. 값은 모두 그 표에서 계산한다."""
    takes, fields = {}, {}
    for key, rows in source["takes"].items():
        total = (str(sum(int(q) for _, q, _ in rows)), str(sum(int(v) for _, _, v in rows)))
        takes[key] = rec = record(key, [HEAD, *map(tuple, rows), ("합계", *total)])
        fields |= {f"{key}.total": total[1], f"{key}.time": f"{rec.end - rec.asked:.0f}초", f"{key}.calls": f"{len(rec.calls)}번"}  # fmt: skip
    a, b = (int(fields[f"{k}.total"]) for k in takes)
    fields["diff"] = f"{b - a:+}"
    stamp = hashlib.sha256(Path(__file__).read_bytes() + repr(source).encode()).hexdigest()
    seen = lambda names: ["가릴 것이 없는 가상 기록" for _ in names]  # noqa: E731
    return Material(takes=takes, fields=fields, stamp=stamp, mark="레이아웃 테스트", veils={"가상 기록": stamp}, check=seen)
