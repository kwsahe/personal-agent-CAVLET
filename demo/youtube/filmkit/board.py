# ruff: noqa: E501 (대본 문구는 한 줄로 둔다)
"""편집표. 장면마다 원본의 어디를, 몇 배속으로, 얼마 동안 보일지 하나로 확정한다.

영상, 자막(SRT), 해설 대본, 타임라인, 설명란이 모두 이 표 하나에서 나온다. 그래서 서로 어긋나지 않는다.
"""

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from operator import itemgetter
from typing import Any

from .record import Grid, Recording, find_table
from .settings import Bad, ComputerUseIntro, Film, Pick, ResultComparison, Scene3D, ScreenDemo, Show, SplitScreen

FPS = 30
SPEEDS = (1, 1.5, 2, 3, 4, 6, 8, 12, 16)
FASTER = (*SPEEDS, 24, 32)  # 여러 녹화를 처음부터 끝까지 나란히 볼 때. 가장 오래 걸린 것에 맞춘다
PACE = 6.4  # 1초에 읽는 글자 수(빈칸 제외). 또박또박 읽는 빠르기
REST = 0.3


@dataclass
class Run:
    """원본에서 이어서 보이는 한 조각."""

    take: str
    a: float  # 원본의 시각
    speed: float
    frames: int
    kind: str  # plan(판단을 기다림) act(하는 일) hold(결과를 읽을 시간)

    @property
    def b(self) -> float:
        return self.a + self.frames * self.speed / FPS

    def at(self, i: int) -> float:
        return self.a + i * self.speed / FPS


@dataclass
class Shot:
    id: str
    component: str
    spec: Any  # 문구에 값을 끼운 장면 설정
    start: int  # 완성 영상에서의 첫 프레임
    frames: int
    runs: list[Run] = field(default_factory=list)
    skipped: float = 0  # 바로 앞에서 건너뛴 원본의 초
    cells: list[tuple[float, int, int]] = field(default_factory=list)  # (원본의 시각, 줄, 칸) 글자 커서가 들어간 칸
    tables: list[tuple[float, Grid | None]] = field(default_factory=list)  # (원본의 시각, 그때부터의 표 자리)
    lost: dict[str, str] = field(default_factory=dict)  # 분할 화면에서 보일 것이 없는 모델과 그 까닭
    panes: dict[str, list[tuple[float, Grid | None]]] = field(default_factory=dict)  # 분할 화면의 촬영마다 표 자리
    lines: list[tuple[float, float, str]] = field(default_factory=list)  # 해설 (시작, 끝, 문장). 완성 영상의 초

    @property
    def end(self) -> int:
        return self.start + self.frames


@dataclass
class Sheet:
    target: str
    film: Film
    shots: list[Shot]

    @property
    def seconds(self) -> float:
        return self.shots[-1].end / FPS

    def dump(self, starts: dict[str, float]) -> list[dict]:
        """사람이 읽고 검사가 쓰는 모양. 원본의 시각은 촬영의 처음부터 잰다."""
        out = []
        for s in self.shots:
            runs = [
                asdict(r) | {"a": round(r.a - starts[r.take], 2), "b": round(r.b - starts[r.take], 2)} for r in s.runs
            ]
            views = [v.model_dump() for v in getattr(s.spec, "views", [])]
            out.append(
                {"id": s.id, "component": s.component, "start": round(s.start / FPS, 3), "end": round(s.end / FPS, 3)}
                | {
                    "title": s.spec.title,
                    "note": s.spec.note,
                    "skipped": round(s.skipped, 1),
                    "runs": runs,
                    "views": views,
                }
                | {"cells": [(round(t - starts[s.runs[0].take], 2), r, c) for t, r, c in s.cells], "say": s.lines}
            )
        return out


def rule(p: Pick) -> dict[str, Any]:
    return p.model_dump(by_alias=True)


def pick(rec: Recording, p: Pick, where: str) -> tuple[float, float]:
    try:
        return rec.find(rule(p))
    except LookupError as e:
        raise Bad(f"{where}: 고르는 규칙에 맞는 촬영이 없습니다. {e}") from None


def spread(rec: Recording, s: ScreenDemo, where: str) -> list[Run]:
    """[판단을 기다림] [하는 일] [결과를 읽을 시간]. 하는 일은 길이에 맞는 가장 느린 배속으로 보인다.

    hold 가 0 이면 남는 시간을 앞의 기다림에 준다. 끝나자마자 다음 일을 시작한 녹화에 쓴다.
    """
    a, b = pick(rec, s.pick, where)
    total = round(s.seconds * FPS)
    lead = round(s.plan * FPS)
    left = total - lead - round(s.hold * FPS)
    need = (b - a) * FPS
    speed = s.speed or next((v for v in SPEEDS if need / v <= left), 0)
    if left <= 0 or not speed or need / speed > left + 0.5:
        least = (b - a) / (s.speed or SPEEDS[-1]) + s.plan + s.hold
        raise Bad(f"{where}: {s.seconds}초에 다 담기지 않습니다. 적어도 {least:.1f}초가 필요합니다.")
    act = max(1, round(need / speed))
    if lead and not s.hold:
        lead = total - act
    out = []
    if lead:
        before = max([x.end for x in rec.actions if x.end <= a + 0.01] + [rec.asked])
        fits = [v for v in SPEEDS if v * lead / FPS <= a - before]
        if not fits:
            raise Bad(f"{where}: 앞의 판단 시간이 {a - before:.1f}초뿐이라 plan 을 줄여야 합니다.")
        out.append(Run(s.take, a - fits[-1] * lead / FPS, fits[-1], lead, "plan"))
    out.append(Run(s.take, a, speed, act, "act"))
    hold = total - lead - act
    if hold:
        if hold / FPS > rec.room(b) + 0.05:
            raise Bad(
                f"{where}: 결과를 {hold / FPS:.1f}초 보이려 했지만 {rec.room(b):.1f}초 뒤에 다음 일이 시작됩니다. seconds 를 줄여 주세요."
            )
        out.append(Run(s.take, out[-1].b, 1, hold, "hold"))
    return out


def side_by_side(show: Show, s: SplitScreen, where: str) -> tuple[list[Run], dict[str, str]]:
    """모델마다 한 조각씩. 처음부터 끝까지 볼 때는 모두 같은 배속으로, 한 단계만 볼 때는 저마다의 배속으로 보인다."""
    v, takes = show.material.versus, show.material.takes
    if not v:
        raise Bad(f"{where}: 모델마다의 결과가 없는 자료라 화면을 나눌 수 없습니다.")
    spans, lost = {}, {}
    for r in v.rivals:
        key = f"{r.id}.{s.case}"
        if not (rec := takes.get(key)):
            lost[r.id] = v.absent.get(key, "녹화가 없습니다")
            continue
        try:
            spans[key] = rec.find(rule(s.pick)) if s.pick else (rec.asked, rec.end)
        except LookupError:
            lost[r.id] = "이 단계를 하지 않았습니다"
    if not spans:
        raise Bad(f"{where}: {s.case} 의 녹화가 하나도 없습니다.")
    room, longest = s.seconds - s.hold, max(b - a for a, b in spans.values())
    out = []
    for key, (a, b) in spans.items():
        need = b - a if s.pick else longest
        speed = s.speed or next((x for x in FASTER if need / x <= room), 0)
        if room <= 0 or not speed or need / speed > room + 0.02:
            raise Bad(
                f"{where}: {s.seconds}초에 다 담기지 않습니다. 적어도 {need / (s.speed or FASTER[-1]) + s.hold:.1f}초가 필요합니다."
            )
        out.append(Run(key, a, speed, max(1, round((b - a) * FPS / speed)), "act"))
    return out, lost


@lru_cache(maxsize=32)
def _tables(rec_id: int, a: float, b: float) -> tuple[list, list]:
    rec = _RECS[rec_id]
    places: list[tuple[float, Grid | None]] = []
    into: list[tuple[float, int, int]] = []
    if not rec.page:
        return places, into
    reader, grid, t = rec.open(a), None, a
    try:
        while t < b:
            im, c = reader.at(t), rec.caret(t)
            now = find_table(im, rec.page) if im is not None else None
            if now and grid and len(now.ys) < len(grid.ys) and abs(now.ys[-1] - grid.ys[-1]) < 60:
                now = grid  # 고른 칸이 뒤집혀 보이는 동안 줄 하나를 놓친 것이다
            if now != grid or not places:
                places.append((t, now))
            grid = now
            # 글자 커서의 높이는 글자의 아래쪽이다
            hit = grid.cell(c[0] + 2, c[1] - c[2] / 2) if grid and c else None
            if hit and (not into or into[-1][1:] != hit[:2]):
                into.append((t, *hit[:2]))
            t += 1 / FPS
    finally:
        reader.close()
    # 줄이 늘며 문서가 밀리는 순간에는 커서와 표가 한 프레임 어긋나 엉뚱한 칸이 잡힌다
    ends = [x[0] for x in into[1:]] + [b + 1]
    into = [x for x, end in zip(into, ends, strict=False) if end - x[0] > 1.5 / FPS]
    return places, into


_RECS: dict[int, Recording] = {}


def tables(rec: Recording, a: float, b: float) -> tuple[list, list]:
    """그동안 표가 놓인 자리와, 글자 커서가 차례로 들어간 칸."""
    _RECS[id(rec)] = rec
    places, into = _tables(id(rec), a, b)
    return list(places), list(into)


def speak(shot: Shot, where: str, free: float = 0) -> list[tuple[float, float, str]]:
    """free 는 앞 장면에서 넘어온 해설이 끝나는 때다."""
    t, out = max(shot.start / FPS + 0.15, free + REST if free else 0), []
    for line in shot.spec.say:
        at, s = (0.0, line) if isinstance(line, str) else line
        t = max(t, shot.start / FPS + at)
        need = len("".join(s.split())) / PACE
        out.append((round(t, 3), round(t + need, 3), s))
        t += need + REST
    stop = shot.end / FPS + shot.spec.spill
    if out and out[-1][1] > stop + 0.05:
        over = out[-1][1] - stop
        raise Bad(f"{where}: 해설이 장면보다 {over:.1f}초 깁니다. say 를 줄이거나 seconds 를 늘려 주세요.")
    return out


def sheet(show: Show, target: str) -> Sheet:
    film, takes = show.film(target), show.material.takes
    shots: list[Shot] = []
    seen: dict[str, float] = {k: r.asked for k, r in takes.items()}  # 촬영마다 어디까지 보였는지
    at = 0
    for s in film.scenes:
        where = f"{show.path.name} {target}.{s.id}"
        names = [getattr(s, k) for k in ("take", "before", "after") if getattr(s, k, "")] + [
            c.take for c in getattr(s, "clips", [])
        ]
        if lost := set(names) - set(takes):
            raise Bad(f"{where}: 없는 촬영입니다: {', '.join(lost)} (있는 것: {', '.join(takes)})")
        shot = Shot(s.id, s.component, s, at, round(s.seconds * FPS))
        if isinstance(s, ScreenDemo):
            rec = takes[s.take]
            shot.runs = spread(rec, s, where)
            first, last = shot.runs[0].a, shot.runs[-1].b
            if not s.preview:
                if first < seen[s.take] - 0.05:
                    raise Bad(f"{where}: 앞 장면보다 먼저 일어난 일입니다. 순서를 바꾸거나 preview 로 적어 주세요.")
                shot.skipped = max(0.0, first - seen[s.take])
                seen[s.take] = last
            if s.marks or s.tags or any(v.aim in ("table", "changed") for v in s.views):
                shot.tables, shot.cells = tables(rec, first, last)
        elif isinstance(s, ComputerUseIntro) and s.clips:
            left = shot.frames
            for i, c in enumerate(s.clips):
                a, b = pick(takes[c.take], c.pick, where)
                n = left if i == len(s.clips) - 1 else round(c.seconds * FPS)
                speed = c.speed or next((v for v in SPEEDS if (b - a) / v <= n / FPS), SPEEDS[-1])
                if n / FPS * speed > b - a + takes[c.take].room(b) + 0.05:
                    raise Bad(f"{where}: {i + 1}번째 조각이 {b - a:.1f}초뿐이라 {n / FPS:.1f}초를 채우지 못합니다.")
                shot.runs.append(Run(c.take, a, speed, n, "act"))
                left -= n
                if s.marks:
                    places, into = tables(takes[c.take], a, shot.runs[-1].b)
                    shot.tables, shot.cells = sorted(shot.tables + places, key=itemgetter(0)), sorted(shot.cells + into)
        elif isinstance(s, ResultComparison):
            for name, p in ((s.before, s.before_at), (s.after, s.after_at)):
                a, _ = pick(takes[name], p, where)
                shot.runs.append(Run(name, a, 0, shot.frames, "still"))
        elif isinstance(s, Scene3D) and s.take and s.pick:
            a, b = pick(takes[s.take], s.pick, where)
            long = s.drawn or s.seconds
            speed = s.speed or next((v for v in SPEEDS if (b - a) / v <= long), SPEEDS[-1])
            shot.runs.append(Run(s.take, a, speed, shot.frames, "act"))
            if (end := a + long * speed) > takes[s.take].last + 0.05:
                raise Bad(
                    f"{where}: 녹화가 {end - takes[s.take].last:.1f}초 모자랍니다. pick 을 앞당겨 주세요."
                )
        elif isinstance(s, SplitScreen):
            shot.runs, shot.lost = side_by_side(show, s, where)
            if s.pick and any(v.aim in ("table", "changed") for v in s.views):
                shot.panes = {r.take: tables(takes[r.take], r.a, r.b)[0] for r in shot.runs}
        said = [x[1] for p in shots for x in p.lines]
        shot.lines = speak(shot, where, said[-1] if said and said[-1] > at / FPS else 0)
        at += shot.frames
        shots.append(shot)
    out = Sheet(target, film, shots)
    low, high = show.length(target)
    if not low <= out.seconds <= high and not show.material.mark:  # 가상 자료는 짧아도 된다
        raise Bad(f"{show.path.name} {target}: 길이가 {out.seconds:.1f}초입니다. 목표는 {low:g}~{high:g}초입니다.")
    chapters(out)  # 다 만든 뒤에 설명란에서 막히지 않게 먼저 본다
    return out


# ── 자막과 글 ────────────────────────────────────────────────


def clock(t: float) -> str:
    ms = round(t * 1000)
    return f"{ms // 3_600_000:02}:{ms // 60_000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def short(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02}"


WIDE, NARROW = 22, 15  # 자막 한 줄의 글자 수. 가로 영상과 세로 영상


def _parts(words: list[str], many: int) -> list[list[str]]:
    """낱말을 many 덩어리로 고르게 나눈다. 쉼표와 마침표 뒤를 먼저 고른다."""
    if many < 2 or len(words) < 2:
        return [words]
    whole, best = len(" ".join(words)), (1e9, 1)
    for i in range(1, len(words)):
        off = abs(len(" ".join(words[:i])) - whole / many)
        best = min(best, (off - (whole / many * 0.5 if words[i - 1][-1] in ",.?!" else 0), i))
    return [words[: best[1]], *_parts(words[best[1] :], many - 1)]


def captions(a: float, b: float, text: str, wide: int, rests: Iterable[float] = (), say: Callable[[str], str] = str) -> list[tuple[float, float, str]]:
    """한 문장을 두 줄이 넘지 않는 자막으로 나눈다. 나누는 때는 읽는 말(say)의 글자 수로 어림하고, 가까이에 말이 쉬는 곳(rests)이 있으면 맞춘다."""
    words, many = re.split(r"(?<![A-Za-z]) +| +(?![A-Za-z])", text.strip()), 1  # Claude Haiku 같은 이름은 가르지 않는다
    while True:
        parts = [[" ".join(x) for x in _parts(p, 1 + (len(" ".join(p)) > wide))] for p in _parts(words, many)]
        if many >= len(words) or max(len(x) for p in parts for x in p) <= wide + 4:
            break
        many += 1
    size = [len(say(" ".join(p)).replace(" ", "")) for p in parts]
    out, t, done = [], a, 0
    for n, p in enumerate(parts):
        done += size[n]
        end = b if n == len(parts) - 1 else a + (b - a) * done / sum(size)
        near = min(rests, key=lambda r: abs(r - end), default=end)
        end = near if n < len(parts) - 1 and abs(near - end) <= 0.8 and near > t + 0.4 else end
        out.append((round(t, 3), round(end, 3), "\n".join(p)))
        t = end
    return out


def numbered(rows: Iterable[tuple[float, float, str]]) -> str:
    return "\n".join(f"{i}\n{clock(a)} --> {clock(b)}\n{t}\n" for i, (a, b, t) in enumerate(rows, 1))


def width(show: Show, sh: Sheet) -> int:
    return NARROW if show.layouts[sh.target].tall else WIDE


def srt(sh: Sheet, wide: int = WIDE) -> str:
    return numbered(c for s in sh.shots for a, b, t in s.lines for c in captions(a, b, t, wide))


def script(sh: Sheet, name: str) -> str:
    md = [
        f"# {name} 해설 대본",
        "",
        f"영상 {sh.seconds:.1f}초. 1초에 {PACE}자로 읽는 빠르기에 맞췄다. 굵은 시각에 읽기 시작하면 장면과 맞는다.",
        "",
    ]
    for s in sh.shots:
        md += [f"## {short(s.start / FPS)}~{short(s.end / FPS)} {plain(s.spec.title) or s.id}", ""]
        md += [f"- **{a:.1f}초** {t}" for a, _, t in s.lines] or ["- (해설 없이 화면만)"]
        md.append("")
    return "\n".join(md)


def plain(s: str) -> str:
    return " ".join(s.replace("[[", "").replace("]]", "").split())


def timeline(sh: Sheet, name: str, starts: dict[str, float]) -> str:
    md = [
        f"# {name} 타임라인",
        "",
        "원본 시각은 각 촬영의 처음부터 잰 초다. 건너뛴 시간에는 모델의 판단과 서버 대기, 보이지 않은 일이 들어 있다.",
        "",
    ]
    md += ["| 영상 시각 | 장면 | 화면 문구 | 원본 | 배속 | 앞에서 건너뜀 |", "| --- | --- | --- | --- | --- | --- |"]
    for s in sh.shots:
        src = (
            "<br>".join(f"{r.take} {r.a - starts[r.take]:.1f}~{r.b - starts[r.take]:.1f}" for r in s.runs)
            or "편집 그래픽"
        )
        speed = "<br>".join("정지" if not r.speed else f"{r.speed:g}" for r in s.runs)
        skip = f"{s.skipped:.0f}초" if s.skipped >= 1 else ""
        md.append(
            f"| {short(s.start / FPS)}~{short(s.end / FPS)} | {s.id} ({s.component}) | {plain(s.spec.title)} | {src} | {speed} | {skip} |"
        )
    return "\n".join([*md, ""])


def chapters(sh: Sheet) -> list[str]:
    """유튜브 챕터. 유튜브는 0:00 에서 시작하고, 셋 이상이고, 모두 10초를 넘어야 받아 준다."""
    marks = [(s.start / FPS, s.spec.chapter) for s in sh.shots if s.spec.chapter]
    if not marks:
        return []
    ends = [t for t, _ in marks[1:]] + [sh.seconds]
    short_ones = [name for (t, name), end in zip(marks, ends, strict=True) if end - t < 10]
    why = (
        "첫 장면에도 chapter 를 적어 주세요."
        if marks[0][0]
        else "셋 이상이어야 합니다."
        if len(marks) < 3
        else f"10초가 안 되는 챕터가 있습니다: {', '.join(short_ones)}"
        if short_ones
        else ""
    )
    if why:
        raise Bad(f"{sh.target}: 유튜브가 받지 않는 챕터입니다. {why}")
    return [f"{short(t)} {name}" for t, name in marks]


def description(show: Show, sh: Sheet) -> str:
    from .settings import fill

    e = show.episode
    out = [sh.film.title, "", *sh.film.intro, ""]
    if marks := chapters(sh):
        out += ["챕터", *marks, ""]
    out += ["알려 드립니다", *(f"- {s}" for s in fill(e.notices, show.material.fields)), ""]
    return "\n".join([*out, " ".join(f"#{t}" for t in sh.film.tags), ""])


def save(sh: Sheet, starts: dict[str, float]) -> str:
    return json.dumps(sh.dump(starts), ensure_ascii=False, indent=1)
