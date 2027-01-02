# ruff: noqa: E501 (안내 문구는 한 줄로 둔다)
"""효과음을 어디에 넣을지 편집표에서 정한다. 소리는 templates/sounds 에 있고, 이 저장소에서 직접 만든 것이다.

- 누르는 소리는 실제로 누른 때에만, 그것도 실제 속도로 보이는 조각에만 낸다. 빨리 돌린 화면에서는 소리가 거짓이 된다.
- 장면이 바뀔 때마다 내지 않는다. 대목(chapter)이 바뀌거나 화면 속으로 들어갈 때만 낸다.
"""

import wave
from pathlib import Path

from .board import FPS, Sheet
from .settings import HOME, Show

FOLDER = HOME / "templates/sounds"
LEVEL = {"change": -15.0, "click": -12.0, "appear": -6.0, "result": -14.0, "logo": -5.0}  # 해설보다 작게(dB)
PEAK = {"change": 0.30, "logo": 0.36}  # 가장 큰 곳. 이곳이 그 순간에 오게 앞당긴다
SPARE = 0.09  # 이보다 붙은 소리는 하나만 낸다

Cue = tuple[float, str]  # 완성 영상의 초, 소리 이름


def _space(kind: str, n: int, seconds: float, whole: bool) -> list[Cue]:
    """3D 물체가 자리를 잡는 때. filmkit3d/blender/scenes.py 의 움직임과 같은 값이다."""
    if kind == "unfold":
        return [(1.25 + i * 0.28, "appear") for i in range(n)]
    if kind == "models":
        return [(0.95 + i * 0.35, "appear") for i in range(n)]
    if kind == "tables":
        return [(1.85 + i * 0.28, "appear") for i in range(n)]
    if kind == "grader":
        sweep = max(2.0, seconds - 2.0)
        return [(0.5 + (sweep - 0.5) * (i + 0.7) / (n + 0.3) + 0.1, "result") for i in range(n)]
    if kind == "bars":
        return [] if whole else [(1.5 + i * 0.25, "result") for i in range(n)]
    return [(1.0, "logo")] if kind == "logo" else []


def cues(show: Show, sheet: Sheet) -> list[Cue]:
    out: list[Cue] = []
    for n, s in enumerate(sheet.shots):
        begin = s.start / FPS
        if n and (s.spec.chapter or getattr(s.spec, "scene", "") == "enter"):
            out.append((begin, "change"))
        if s.component == "Scene3D":
            k = s.spec
            many = len(show.material.versus.rivals) if k.scene in ("models", "bars") and show.material.versus else len(k.cards or k.sheets or k.items)
            out += [(begin + t, name) for t, name in _space(k.scene, many, k.sweep or s.frames / FPS, False) if t < s.frames / FPS]
        if s.component == "ScreenDemo":
            at = s.start
            for r in s.runs:
                if r.speed == 1:
                    out += [((at + (c.at - r.a) * FPS) / FPS, "click") for c in show.material.takes[r.take].clicks if r.a <= c.at < r.b]
                at += r.frames
    kept: list[Cue] = []
    for t, name in sorted(out):
        if not kept or t - kept[-1][0] >= SPARE:
            kept.append((round(t, 3), name))
    return kept


def start(cue: Cue) -> float:
    return max(0.0, cue[0] - PEAK.get(cue[1], 0.0))


def sound(name: str) -> Path:
    return FOLDER / f"{name}.wav"


def length(name: str) -> float:
    with wave.open(str(sound(name))) as w:
        return w.getnframes() / w.getframerate()
