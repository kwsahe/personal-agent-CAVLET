# ruff: noqa: E501 (좌표와 문구는 한 줄로 둔다)
"""Computer Use 영상의 구성 요소. 장면 하나가 구성 요소 하나이고, 실제 화면 위의 표시는 기록에 있는 것만 그린다.

장면:   ComputerUseIntro AgentArchitecture RequestCard ScreenDemo ResultComparison VerificationReport FeatureList
        ExecutionMetrics ComputerUseOutro
덧그림: ActionIndicator CursorHighlight ClickRipple FocusZoom TaskProgress
"""

import re
from collections.abc import Iterator
from itertools import groupby, islice
from typing import Any

from PIL import Image, ImageDraw

from .board import FPS, Run, Sheet, Shot
from .pen import Pen, biggest, ease, mix
from .record import STATES, Action, Grid, Reader, Recording, changed, find_table, reading
from .settings import Bad, RowTag, Show, View

BLINK = 1.5  # 영상에서 이보다 짧게 떴다 사라지는 작은 창은 카메라가 따라가지 않는다(초)

# ── 덧그림 ───────────────────────────────────────────────────


class TaskProgress:
    """지금이 전체의 어디쯤인지. 막대이거나 단계 이름이다."""

    @staticmethod
    def draw(pen: Pen, im: Image.Image, steps: list[str], now: str, done: float) -> None:
        look, c = pen.layout.progress, pen.c
        x, y, w, h = look.box
        if look.style == "bar":
            pen.put(im, pen.shape(w, h, h // 2, c.text, alpha=0.16), (x, y))
            if (full := round(w * done)) > h:
                pen.put(im, pen.shape(full, h, h // 2, c.accent), (x, y))
            return
        if not steps or not now:
            return
        size, at, right = 26, steps.index(now), x + w
        for i in range(len(steps) - 1, -1, -1):
            weight, color = (800, c.accent) if i == at else (500, c.text if i < at else c.muted)
            wide = pen.font(size, weight).getlength(steps[i])
            pen.text(im, (right, y + h / 2), steps[i], size, weight, color, "rm")
            if i == at:
                pen.put(im, pen.shape(round(wide), 4, 2, c.accent), (right - wide, y + h - 4))
            right -= wide
            if i:
                pen.put(im, pen.shape(28, 3, 1, c.line), (right - 42, y + h / 2 - 1))
                right -= 56


class ActionIndicator:
    """실행 기록으로 확인되는 상태와 하던 일, 그리고 배속."""

    COLORS = {"PLANNING": "planning", "WAITING": "wait", "EXECUTING": "accent", "TYPING": "accent", "VERIFYING": "good", "COMPLETED": "good"}  # fmt: skip

    @classmethod
    def draw(cls, pen: Pen, im: Image.Image, box: tuple[int, int, int, int], state: str, doing: str, speed: str, fast: bool, skip: str, sec: float) -> None:  # fmt: skip
        (x, y, w, h), size, c = box, pen.layout.status.size, pen.c
        mid = y + h / 2
        right = x + w
        if pen.layout.status.chips == "below":
            low, at = y + h + 34, float(x)
            if speed:
                at += pen.chip(im, at, low, speed, size, c.on_accent if fast else c.text, c.accent if fast else c.line)
            if skip:
                pen.chip(im, at + 12, low, skip, size * 0.86, c.text, c.line, 500)
            speed = skip = ""
        if speed:
            right -= pen.chip(im, right, mid, speed, size, c.on_accent if fast else c.text, c.accent if fast else c.line, right=True)  # fmt: skip
        if skip:
            right -= 12 + pen.chip(im, right - 12, mid, skip, size * 0.86, c.text, c.line, 500, right=True)
        if not state:
            return
        color = getattr(c, cls.COLORS[state])
        a, b = pen.font(size, 800), pen.font(size, 500)
        for say in filter(None, (doing, STATES[state])):  # 자리가 좁으면 하던 일 대신 상태의 뜻을 적는다
            wide = round(size * 1.7 + a.getlength(state) + (size * 0.5 + b.getlength(say) if say else 0) + size * 0.7)
            if x + wide <= right - 8:
                break
        else:  # 그것도 길면 상태만
            say, wide = "", round(size * 2.4 + a.getlength(state))
        pen.put(im, pen.shape(wide, h, 14, c.panel, c.line, 2), (x, y))
        waits = state in ("PLANNING", "WAITING")
        lit = 0.35 + 0.65 * abs((sec / 0.7) % 2 - 1) if waits else 1.0
        r = round(size * 0.28)
        pen.put(im, pen.disc(r, color), (x + size * 0.85 - r, mid - r), lit)
        pen.text(im, (x + size * 1.5, mid), state, size, 800, color)
        pen.text(im, (x + size * 1.5 + a.getlength(state) + size * 0.5, mid), say, size, 500)


class CursorHighlight:
    """마우스 커서의 후광. 커서 자체는 녹화된 것이다. 움직이지 않으면 사라진다."""

    REST = 0.9  # 멈춘 뒤 이만큼 남아 있는다(영상의 초)

    @classmethod
    def draw(cls, pen: Pen, im: Image.Image, rec: Recording, t: float, speed: float, place: Any, k: float, later: float = 0.0) -> None:  # fmt: skip
        """later 는 녹화가 끝나 화면이 멈춘 뒤 지난 시간(영상의 초)."""
        here = rec.cursor(t)
        if not here or later >= cls.REST:
            return
        still = later + next((n * 0.1 for n in range(1, 10) if rec.cursor(t - n * 0.1 * speed) != here), cls.REST)
        if still >= cls.REST and not rec.clicked(t, cls.REST * speed):
            return
        r = max(22, min(48, round(26 * k)))  # 크게 확대해도 글자를 덮지 않게 한다
        x, y = place(*here)
        pen.put(im, pen.disc(r, pen.c.accent, alpha=0.34), (x - r, y - r), min(1.0, (cls.REST - still) / 0.3 + 0.2))


class CaretHighlight:
    """글자를 넣고 있는 자리. 기록된 글자 커서 바로 앞의 글자에 밑줄을 긋는다."""

    @staticmethod
    def draw(pen: Pen, im: Image.Image, rec: Recording, t: float, place: Any, k: float) -> None:
        act, at = rec.doing(t), rec.caret(t)
        if not at or not act or act.state != "TYPING":
            return
        (x, y), long = place(at[0], at[1] + at[2]), at[2] * 2.6 * k
        pen.put(im, pen.shape(round(long), max(5, round(4 * k)), 3, pen.c.accent), (x - long, y - 2 * k))


class ClickRipple:
    """실제로 누른 자리에서 퍼지는 파동과, 누른 단추의 테두리."""

    @staticmethod
    def draw(pen: Pen, im: Image.Image, rec: Recording, t: float, speed: float, place: Any, k: float, later: float = 0.0) -> None:  # fmt: skip
        life = pen.theme.motion.ripple
        shown = rec.clicked(t + 0.08 * speed, (life + 0.08) * speed) if later <= life else []
        shown = [c for c in shown if not rec.frozen(c.at)]
        if not shown:
            return
        c = shown[-1]
        w, h = rec.targets.get(c.app, (0, 0))
        if w and (now := rec.window(t)) and now[0] == c.app:  # 누른 창이 닫혔으면 단추도 없다
            bw, bh = round(w * k), round(h * k)
            x, y = place(c.x, c.y)
            pen.put(im, pen.shape(bw, bh, max(6, round(6 * k)), pen.c.accent, pen.c.accent, max(3, round(2 * k)), 0.2), (x - bw / 2, y - bh / 2))  # fmt: skip
        for c in shown[-2:]:
            age = ((t - c.at) / speed + later) / life
            if 0 <= age <= 1:
                r = round((12 + 46 * ease(age)) * max(1.0, k * 0.8))
                x, y = place(c.x, c.y)
                pen.put(
                    im,
                    pen.disc(r, line=pen.c.accent, width=max(3, round(6 * (1 - age * 0.6)))),
                    (x - r, y - r),
                    1 - age,
                )


class FocusZoom:
    """원본의 어디를 잘라 보일지 프레임마다 정한다. 가린 뒤의 화면에서 자르므로 확대해도 가림이 풀리지 않는다.

    clear 는 카드의 왼쪽부터 유튜브 단추에 덮이지 않는 몫이다. 볼 것은 그 안에 맞추고, 나머지에는 옆 화면이 이어진다.
    """

    def __init__(self, show: Show, shot: Shot, size: tuple[int, int], clear: float = 1.0) -> None:
        self.takes, self.shot, self.size, self.clear = show.material.takes, shot, size, clear
        self.pull = show.theme.motion.zoom
        self.rects = list(self._path())

    def _views(self, n: int) -> list[View]:
        clips = getattr(self.shot.spec, "clips", None)
        return clips[n].views if clips else self.shot.spec.views

    def aim(self, view: View, rec: Recording, t: float) -> tuple[float, float, float] | None:
        """(가운데 x, 가운데 y, 폭). 지금 볼 것이 없으면 None."""
        ratio, (sw, sh) = self.size[0] * self.clear / self.size[1], rec.size
        if isinstance(view.aim, tuple):
            x, y, w, h = view.aim
            return x + w / 2, y + h / 2, view.width or max(w, h * ratio)
        if view.aim == "full":
            return sw / 2, sh / 2, min(sw, sh * ratio)
        if view.aim in ("table", "changed"):
            grid = grid_at(self.shot, t)
            if grid:
                x, y, w, h = grid.box
                if view.aim == "changed" and (cols := {c for _, _, c in self.shot.cells}):
                    x, w = grid.xs[min(cols)], grid.xs[max(cols) + 1] - grid.xs[min(cols)]  # 고친 칸이 있는 열만
                wide = view.width or max(w * 1.05, h * ratio * 1.1)
                return x + w / 2, self._inside(rec, y + h / 2, wide / ratio), wide
            view = view.model_copy(update={"aim": "caret"})
        if view.aim == "cursor" and (c := rec.cursor(t)):
            return c[0], c[1], view.width or 800
        front = rec.window(t)
        if not front:
            return None
        x, y, w, h = front[1]
        if view.aim == "display":  # 창의 윗부분. 계산기라면 결과가 나오는 곳이다
            wide = view.width or max(w * 1.02, h * 0.36 * ratio)
            return x + w / 2, y - 6 + wide / ratio / 2, wide
        if view.aim == "caret" and (c := rec.typing(t)) and w > sw * 0.6:
            wide, mid = view.width or 1000, x + w / 2
            if not rec.page:  # 표에는 가운데가 없다. 쓰는 칸이 왼쪽에 오게 둔다
                return c[0] + wide * 0.2, c[1], wide
            # 넓게 볼 때는 문서 가운데를 지키고, 좁게 볼 때만 글 쓰는 자리를 따라간다
            return (mid if abs(c[0] - mid) < wide * 0.5 else c[0]), self._inside(rec, c[1], wide / ratio), wide
        return x + w / 2, y + h / 2, view.width or max(w * 1.05, h * ratio * 1.05)

    @staticmethod
    def _inside(rec: Recording, y: float, high: float) -> float:
        """문서를 따라갈 때 창의 아래 띠가 들어오지 않게 한다."""
        if not rec.page or high > rec.page[3]:
            return y
        return min(max(y, rec.page[1] + high / 2), rec.page[1] + rec.page[3] - high / 2)

    def _steady(self) -> list[float]:
        """프레임마다 카메라가 기준으로 삼을 때. 잠깐 떴다 사라지는 작은 창은 없던 것으로 친다. 따라가면 화면이 튄다."""
        frames = [(r.take, r.at(i)) for r in self.shot.runs for i in range(r.frames)]

        def kind(n: int) -> tuple[str, str, bool] | None:
            take, t = frames[n]
            front = self.takes[take].window(t)
            return (take, front[0], front[1][2] <= self.takes[take].size[0] * 0.6) if front else None

        kinds, out, n = [kind(i) for i in range(len(frames))], [t for _, t in frames], 0
        for k, group in groupby(kinds):
            many = len(list(group))
            if k and k[2] and many < BLINK * FPS:
                same = (i for i in (*range(n - 1, -1, -1), *range(n + many, len(frames))) if kinds[i] == (*k[:2], False))
                out[n : n + many] = [frames[i][1] for i in islice(same, 1)] * many or out[n : n + many]
            n += many
        return out

    def _path(self) -> Any:
        steady = iter(self._steady())
        ratio = self.size[0] / self.size[1]
        x = y = w = 0.0
        before, held, first, app = "", False, True, ""
        table: Grid | None = None
        shown: View | None = None
        for n, run in enumerate(self.shot.runs):
            rec = self.takes[run.take]
            sw, sh = rec.size
            views = self._views(n if getattr(self.shot.spec, "clips", None) else 0)
            base = 0 if getattr(self.shot.spec, "clips", None) else sum(r.frames for r in self.shot.runs[:n])
            fresh = first or run.take != before or bool(getattr(self.shot.spec, "clips", None))
            for i in range(run.frames):
                t, sec, calm = run.at(i), (base + i) / FPS, next(steady)
                front = rec.window(t)
                if front and front[0] != app:  # 다른 창이 앞에 왔다. 화면이 통째로 바뀌므로 카메라도 바로 옮긴다
                    held, app = held or bool(app), front[0]
                now = grid_at(self.shot, t)
                if now and table and shown and shown.aim in ("table", "changed") and abs(now.ys[0] - table.ys[0]) > 20:
                    y += now.ys[0] - table.ys[0]  # 문서가 넘어갔다. 표를 놓치지 않게 카메라도 그만큼 옮긴다
                table = now or table
                if rec.frozen(t) and not first:
                    held = True  # 화면이 멈춰 있는 동안에는 카메라도 서 있다가 함께 바뀐다
                else:
                    view = [v for v in views if v.at <= sec + 1e-6][-1:] or views[:1]
                    fresh = fresh or (view[0].cut and view[0] is not shown)
                    shown = view[0]
                    if got := self.aim(view[0], rec, t if view[0].aim == "cursor" else calm):
                        tx, ty, tw = got
                        tw = min(tw / self.clear, sw, sh * ratio)
                        tx += tw * (1 - self.clear) / 2
                        if fresh or held:
                            x, y, w, fresh, held = tx, ty, tw, False, False
                        else:
                            w += (tw - w) * self.pull
                            if view[0].aim != "caret" or rec.page or abs(tx - x) > w * 0.3:  # 표에서는 옆 칸으로 갈 때마다 흔들지 않는다
                                x += (tx - x) * self.pull
                            if view[0].aim != "caret" or abs(ty - y) > w / ratio * 0.16 or abs(tw - w) > 8:
                                y += (ty - y) * self.pull
                    elif first:
                        x, y, w, fresh = sw / 2, sh / 2, min(sw, sh * ratio), False
                first = False
                h = w / ratio
                # 원본을 통째로 담을 때는 소수점 끝자리 때문에 원본보다 아주 조금 커질 수 있다
                left, top = max(min(x - w / 2, sw - w), 0), max(min(y - h / 2, sh - h), 0)
                yield left, top, min(left + w, sw), min(top + h, sh)
            before = run.take


def laid(text: str, f: Any, room: float, most: int) -> list[str]:
    """글자 단위로 줄을 나눈다. 수식은 어절이 없다. 줄이 넘치면 들어가는 만큼만 두고 줄임표로 끝낸다."""
    wide = lambda s: sum(map(f.getlength, s))  # noqa: E731
    out: list[str] = []
    for part in text.split("\n"):
        line = ""
        for word in re.findall(r"\d+\D?|.", part):  # 숫자의 한가운데서는 줄을 나누지 않는다
            if line and wide(line) + f.getlength(word) > room:
                out.append(line)
                line = ""
            line += word
        out.append(line)
        if len(out) > most:
            last = out[most - 1]
            while last and wide(last + "…") > room:
                last = last[:-1]
            return [*out[: most - 1], last + "…"]
    return out


def grid_at(shot: Shot, t: float) -> Grid | None:
    got = None
    for at, g in shot.tables:
        if at > t + 1e-6:
            break
        got = g
    return got


# ── 장면 ─────────────────────────────────────────────────────


class Stage:
    """장면 하나. frame(i) 는 i 만으로 정해져, 끊겼다가 이어도 같은 그림이 나온다(실제 화면은 앞에서부터 읽는다)."""

    titled = True

    def __init__(self, pen: Pen, show: Show, sheet: Sheet, shot: Shot, blank: bool = False) -> None:
        self.pen, self.show, self.sheet, self.shot, self.blank = pen, show, sheet, shot, blank
        self.spec, self.takes = shot.spec, show.material.takes
        self.base = pen.background()
        self._brand(self.base)
        if pen.layout.progress.style == "steps":
            TaskProgress.draw(pen, self.base, sheet.film.steps, self.spec.step, 0)
        self.titles = []
        if self.titled:
            for s, box, boxed in ((self.spec.title, pen.layout.title, True), (self.spec.note, pen.layout.note, False)):
                if s:
                    self.titles.append(pen.words(s, box, boxed))
        self.setup()

    def setup(self) -> None: ...

    def paint(self, im: Image.Image, i: int) -> None: ...

    def close(self) -> None: ...

    def _brand(self, im: Image.Image) -> None:
        look, c, e = self.pen.layout.brand, self.pen.c, self.show.episode
        x, y = look.at[0], look.at[1] + look.size / 2 + 4
        if look.badge:
            x += self.pen.chip(im, x, y, self.show.theme.badge, look.size * 0.86, c.text, c.badge) + 18
        x += self.pen.text(im, (x, y), e.project, look.size, 800) + 14
        self.named = x + self.pen.text(im, (x, y), e.brand, look.size, 500, c.muted)  # 이름이 끝나는 곳. 모델의 이름은 그 뒤에 적는다

    def canvas(self, i: int) -> Image.Image:
        """장면의 내용이 없는 바탕. 바뀌는 사이에 글이 여기로 사라졌다가 나타난다."""
        im = self.base.copy()
        if self.pen.layout.progress.style == "bar":
            done = (self.shot.start + i + 1) / self.sheet.shots[-1].end
            TaskProgress.draw(self.pen, im, [], "", done)
        return im

    def frame(self, i: int) -> Image.Image:
        im = self.canvas(i)
        self.paint(im, i)
        m = self.pen.theme.motion
        up = m.rise * (1 - ease(i / FPS / m.text)) if m.text else 0
        for lay, (x, y) in self.titles:
            self.pen.put(im, lay, (x, y + up))
        if self.show.material.mark:
            w, h = im.size  # 내용을 가리지 않는 빈 곳. 가로는 맨 위 가운데, 세로는 자막 아래
            self.pen.chip(im, w / 2 + 150, h * 0.84 if h > w else 48, self.show.material.mark, 40, self.pen.c.on_accent, self.pen.c.wait, 800, right=True)  # fmt: skip
        return im

    def card(self, im: Image.Image, picture: Image.Image, box: tuple[int, int, int, int]) -> None:
        """실제 화면은 늘 테두리가 있는 카드에 넣어 편집 그래픽과 가른다."""
        x, y, w, h = box
        f = self.pen.theme.frame
        im.paste(picture, (x, y), self.pen.shape(w, h, f.radius, "#ffffff").getchannel("A"))
        if f.border:
            self.pen.put(im, self.pen.shape(w, h, f.radius, line=self.pen.c.line, width=f.border), (x, y))

    def shown(self, i: int, order: int, step: float = 0.14, first: float = 0.1) -> float:
        """차례로 나타나는 것들의 진하기."""
        return ease((i / FPS - first - order * step) / 0.3)


class Footage(Stage):
    """실제로 녹화한 화면."""

    def setup(self) -> None:
        self.area = self.screen_box()
        x, _, w, h = self.area
        clear = min(1.0, (self.pen.layout.safe[2] - x) / w)
        self.focus = FocusZoom(self.show, self.shot, (w, h), clear) if self.shot.runs else None
        self.reader: Reader | None = None
        self.on: tuple[str, float] = ("", 0)
        if self.titled and self.shot.runs:
            self.who(self.shot.runs[0].take)

    def who(self, take: str) -> None:
        """여러 모델을 견주는 영상이면 지금 보는 것이 누구의 화면인지 늘 적어 둔다."""
        v, mine = self.show.material.versus, self.takes[take].key.rsplit(".", 1)[0]
        if not v or self.pen.layout.tall:  # ponytail: 세로 영상은 나란히 놓는 장면만 쓰고, 그 장면은 칸마다 이름을 적는다
            return
        x, y = self.named + 56, self.pen.layout.brand.at[1] + 20
        for r in v.rivals:
            if r.id == mine:
                self.pen.put(self.base, self.pen.disc(11, r.color, "#ffffff", 2), (x, y - 11))
                self.pen.text(self.base, (x + 34, y), r.name, 34, 800)

    def screen_box(self) -> tuple[int, int, int, int]:
        return self.pen.layout.screen

    def close(self) -> None:
        if self.reader:
            self.reader.close()
            self.reader = None

    def run_at(self, i: int) -> tuple[Run, float]:
        for r in self.shot.runs:
            if i < r.frames:
                return r, r.at(i)
            i -= r.frames
        r = self.shot.runs[-1]
        return r, r.at(r.frames - 1)

    def source(self, take: str, t: float) -> Image.Image | None:
        if self.blank:
            return Image.new("RGB", self.takes[take].size, "#dbe7e2")
        name, at = self.on
        if not self.reader or name != take or t < at or t - at > 4:
            self.close()
            ahead = [x for r in self.shot.runs if r.take == take for x in map(r.at, range(r.frames)) if x >= t]
            self.reader = reading(self.takes[take], [t, *ahead])
        self.on = (take, t)
        return self.reader.at(t)

    def picture(self, i: int, later: float = 0.0) -> Image.Image:
        run, t = self.run_at(i)
        rec, (w, h) = self.takes[run.take], self.area[2:]
        rect = self.focus.rects[i]
        src = self.source(run.take, t)
        if src is None:
            return Image.new("RGB", (w, h), self.pen.c.panel)
        out = src.resize((w, h), Image.Resampling.LANCZOS, box=rect)
        if run.speed and not rec.frozen(t):
            k = w / (rect[2] - rect[0])
            place = lambda x, y: ((x - rect[0]) * k, (y - rect[1]) * k)  # noqa: E731
            self.cells(out, t, place, k)
            self.spotted(out, rec, t, i / FPS, place, k)
            if run.kind == "hold" and (tags := getattr(self.spec, "tags", [])):
                self.tagged(out, t, tags, (t - run.a), place, k)
            self.veiled(out, rec, t, rect, k)
            if self.show.material.versus:
                CaretHighlight.draw(self.pen, out, rec, t, place, k)
            CursorHighlight.draw(self.pen, out, rec, t, run.speed, place, k, later)
            ClickRipple.draw(self.pen, out, rec, t, run.speed, place, k, later)
        return out

    def cells(self, out: Image.Image, t: float, place: Any, k: float) -> None:
        """글자 커서가 들어간 표의 칸. 기록된 커서와 화면에서 찾은 표의 선으로 정한다."""
        grid = grid_at(self.shot, t) if self.spec.marks else None
        been = [(at, r, c) for at, r, c in self.shot.cells if at <= t]
        if been and self.spec.marks == "cell" and been[-1][1:] < max(b[1:] for b in been):
            return  # 다 채운 뒤 서식을 맞추려고 앞 칸으로 돌아간 것이다. 글을 쓰는 칸이 아니다
        if not grid or not been:
            return
        boxes = {(r, c): b for r, c, b in grid.cells()}
        last = been[-1]
        old = {(r, c) for _, r, c in been[:-1]} if self.spec.marks == "changed" else set()
        for key in [*old - {last[1:]}, last[1:]]:
            if key in boxes:
                x, y, w, h = boxes[key]
                now = key == last[1:]
                px, py = place(x, y)
                box = round(px), round(py), round(w * k), round(h * k)
                self.pen.mark(out, box, *((0.75, "#F0A800", 4) if now else (0.45, self.pen.c.accent, 3)))

    def spotted(self, out: Image.Image, rec: Recording, t: float, sec: float, place: Any, k: float) -> None:
        front = rec.window(t)
        for s in getattr(self.spec, "spots", []):
            if s.at <= sec < s.until and front and front[0] == s.app:
                (x, y), (_, _, w, h) = place(*s.box[:2]), s.box
                self.pen.mark(out, (round(x), round(y), round(w * k), round(h * k)), 0.9, self.pen.c.accent, 5)

    def tagged(self, out: Image.Image, t: float, tags: list[RowTag], sec: float, place: Any, k: float) -> None:
        """표의 줄 묶음에 이름표. 편집하며 붙인 것임이 보이게 문서에 없는 색과 모양을 쓴다."""
        grid = grid_at(self.shot, t)
        if not grid:
            raise Bad(f"{self.shot.id}: 이름표를 달 표를 찾지 못했습니다.")
        for tag in (g for g in tags if sec >= g.at):
            if max(tag.rows) >= len(grid.ys) - 1:
                raise Bad(f"{self.shot.id}: 표에 없는 줄입니다: {tag.rows}")
            color = getattr(self.pen.c, tag.tone)
            top, low = grid.ys[min(tag.rows)], grid.ys[max(tag.rows) + 1]
            (x0, y0), (x1, y1) = place(grid.xs[0], top), place(grid.xs[-1], low)
            self.pen.mark(out, (round(x0), round(y0), round(x1 - x0), round(y1 - y0)), 0.55, color, 4, color)
            a = ease((sec - tag.at) / 0.25)
            w = self.pen.chip(out, x1 + 18, (y0 + y1) / 2, tag.text, 30, self.pen.c.on_accent, color, 800, alpha=a)
            if x1 + 18 + w > out.width:
                raise Bad(
                    f"{self.shot.id}: 이름표가 화면 카드를 벗어납니다. 짧게 적거나 views 의 width 를 늘려 주세요: {tag.text}"
                )

    def veiled(self, out: Image.Image, rec: Recording, t: float, rect: tuple[float, ...], k: float) -> None:
        """가린 자리가 크게 보이면 가렸다고 적는다. 원본에 적어 둔 안내가 이미 보이면 또 적지 않는다."""
        for x, y, w, h in rec.veils(t):
            x0, y0, x1, y1 = max(x, rect[0]), max(y, rect[1]), min(x + w, rect[2]), min(y + h, rect[3])
            if x0 == x and y0 == y or (x1 - x0) * k < 420 or (y1 - y0) * k < 220:
                continue
            f = self.pen.font(26, 500)
            at = ((x0 - rect[0]) * k + 28, (y0 - rect[1]) * k + 40)
            ImageDraw.Draw(out).text(at, "개인 폴더 목록은 가렸습니다", font=f, fill=self.pen.c.muted, anchor="lm")
            return

    def paint(self, im: Image.Image, i: int) -> None:
        self.card(im, self.picture(i), self.area)
        self.status(im, i)

    def status_box(self) -> tuple[int, int, int, int]:
        return self.pen.layout.status.box

    def status(self, im: Image.Image, i: int) -> None:
        run, t = self.run_at(i)
        rec, sec = self.takes[run.take], i / FPS
        state, act = rec.state(t), rec.doing(t)
        fast = run.speed != 1
        if self.spec.preview:
            speed = "미리 보기" + (f" {run.speed:g}배속" if fast else "")
        else:
            speed = f"{run.speed:g}배속" if fast else "실제 속도"
        skip = f"{self.shot.skipped:.0f}초 건너뜀" if self.shot.skipped >= 1 and sec < 2 else ""
        ActionIndicator.draw(self.pen, im, self.status_box(), state, act.text if act else "", speed, fast, skip, sec)
        if self.pen.layout.clock and not self.spec.preview and not self.pen.layout.side:
            self.clock(im, rec, t)

    def clock(self, im: Image.Image, rec: Recording, t: float) -> None:
        """요청한 뒤 실제로 지난 시간. 배속이나 생략과 상관없는 진짜 시간이다."""
        x, y, w, h = self.pen.layout.status.box
        right, mid, c = x + w, y + h + 38, self.pen.c
        rows = (("비용", rec.cost(t)), ("모델 호출", f"{rec.called(t)}번"), ("요청 뒤", rec.elapsed(t)))
        for label, value in rows:
            right -= self.pen.text(im, (right, mid), value, 28, 700, anchor="rm") + 10
            right -= self.pen.text(im, (right, mid), label, 26, 500, c.muted, "rm") + 28


def steady(pen: Pen, costs: set[str], room: float) -> int:
    """작업하는 동안 나온 비용이 모두 들어가는 크기. 끝의 0 은 적지 않으므로 마지막 비용이 가장 길지는 않다."""
    sizes = (32, 30, 28, 26, 24)
    return next((z for z in sizes if all(pen.font(z, 800).getlength(s) <= room for s in costs)), sizes[-1])


class ScreenDemo(Footage):
    def setup(self) -> None:
        super().setup()
        self.panel = self.side_panel() if self.pen.layout.side else None

    def screen_box(self) -> tuple[int, int, int, int]:
        x, y, w, h = self.pen.layout.screen
        if self.aside and self.pen.layout.tall:
            return x, y, w, h - 264
        return (x, y, round(w * 0.59), h) if self.aside else (x, y, w, h)

    @property
    def aside(self) -> str:
        """보낸 값을 크게 적는 옆 칸의 제목. 고른 도구를 적는 칸이 따로 있는 편에서는 그 칸에 적는다."""
        return "" if self.pen.layout.side else self.spec.aside

    def side_panel(self) -> Image.Image:
        """옆 칸의 바뀌지 않는 부분. 이 장면에서 실제로 쓰인 기술."""
        x, y, w, h = self.pen.layout.side
        c, pen = self.pen.c, self.pen
        im = self.base.crop((x, y, x + w, y + h))
        pen.put(im, pen.shape(w, h, pen.theme.frame.radius, c.panel, c.line, 2, 0.92), (0, 0))
        pen.text(im, (28, 44), "모델이 고른 도구", 26, 500, c.muted)
        pen.put(im, pen.shape(w - 56, 2, 1, c.line), (28, 300))
        pen.text(im, (28, 340), "이 장면에 쓰인 기술", 26, 500, c.muted)
        top = 378
        for key in self.spec.tech:
            tech = self.show.episode.tech[key]
            pen.text(im, (28, top + 14), tech.name, 30, 700, room=w - 56)
            pen.chip(im, 28, top + 54, tech.by, 22, c.on_accent if tech.own else c.text, c.accent if tech.own else c.line, 700)  # fmt: skip
            top += 94
        if top > h - 130:
            raise Bad(f"{self.shot.id}: tech 가 너무 많아 옆 칸에 다 들어가지 않습니다.")
        return im

    def paint(self, im: Image.Image, i: int) -> None:
        super().paint(im, i)
        run, t = self.run_at(i)
        if self.panel:
            self.side(im, self.takes[run.take], t)
        if self.aside:
            self.beside(im, self.takes[run.take], t)

    def beside(self, im: Image.Image, rec: Recording, t: float) -> None:
        """모델이 보낸 값을 옆에(세로 영상은 아래에) 크게. 이미 누른 글자까지 강조색이 된다."""
        pen, c, (x, y, w, h) = self.pen, self.pen.c, self.area
        act = rec.last_sent(t) if rec.state(t) != "COMPLETED" else None
        run, _ = self.run_at(0)
        if run.kind == "plan" and act and act.at < self.shot.runs[1].a - 0.01:
            act = None
        if pen.layout.tall:
            top = y + h + 24
            pen.put(im, pen.shape(w, 240, pen.theme.frame.radius, c.panel, c.line, 2), (x, top))
            pen.text(im, (x + 32, top + 38), self.aside, 30, 500, c.muted)
            if act:
                self.typed(im, (x + 32, top + 92), act, t, 40, w - 64, 3)
            else:
                pen.text(im, (x + 32, top + 110), "아직 정하는 중", 44, 500, c.muted)
            return
        left, wide = x + w + 24, pen.layout.screen[2] - w - 24
        pen.put(im, pen.shape(wide, h, pen.theme.frame.radius, c.panel, c.line, 2), (left, y))
        pen.text(im, (left + 48, y + 76), self.aside, 36, 700)
        if not act:
            pen.text(im, (left + 48, y + 160), "아직 정하는 중", 48, 500, c.muted)
            return
        n = self.typed(im, (left + 48, y + 168), act, t, 62, wide - 96, 6)
        if act.pressed:
            pen.text(im, (left + 48, y + 168 + n * 84 + 12), "노란 글자까지 단추를 눌렀습니다", 30, 500, c.muted)

    def typed(self, im: Image.Image, at: tuple[float, float], act: Action, t: float, size: int, room: float, most: int, color: str = "") -> int:  # fmt: skip
        """보낸 값을 한 글자씩 적는다. 이미 누른 글자는 강조색이다."""
        pen, f = self.pen, self.pen.font(size, 700)
        done = sum(p <= t for p in act.pressed)
        d, i, lines = ImageDraw.Draw(im), 0, laid(act.args, f, room, most)
        for n, line in enumerate(lines):
            x, y = at[0], at[1] + n * round(size * 1.35)
            for ch in line:
                lit = act.pressed and i < done
                d.text((x, y), ch, font=f, fill=pen.c.accent if lit else color or pen.c.text, anchor="lm")
                x, i = x + f.getlength(ch), i + (not ch.isspace())
        return len(lines)

    def side(self, im: Image.Image, rec: Recording, t: float) -> None:
        x, y, w, h = self.pen.layout.side
        c, pen = self.pen.c, self.pen
        im.paste(self.panel, (x, y))
        act = rec.doing(t)
        if act:
            pen.text(im, (x + 28, y + 96), act.tool, 32, 800, c.accent, room=w - 56)
            self.typed(im, (x + 28, y + 150), act, t, 28, w - 56, 4)
        else:
            pen.text(im, (x + 28, y + 96), STATES.get(rec.state(t), ""), 32, 700, c.planning)
        at = x + 28
        size = steady(pen, {rec.cost(s) for s in (rec.end, *(a.at for a in rec.actions))}, w - 28 * 2 - 304)
        for label, value in (
            ("요청 뒤", rec.elapsed(t)),
            ("모델 호출", f"{rec.called(t)}번"),
            ("API 비용", rec.cost(t)),
        ):
            pen.text(im, (at, y + h - 84), label, 24, 500, c.muted)
            pen.text(im, (at, y + h - 46), value, size, 800, room=x + w - 28 - at)
            at += 152


class ComputerUseIntro(Footage):
    """무엇을 만들었는지 한눈에. 세로 화면은 글 아래, 가로 화면은 글 옆에 실제 화면이 나온다."""

    titled = False

    def screen_box(self) -> tuple[int, int, int, int]:
        x, y, w, h = self.pen.layout.screen
        return (x, y + 190, w, h - 190) if self.pen.layout.tall else (960, 190, 900, 700)

    def status_box(self) -> tuple[int, int, int, int]:
        box = self.pen.layout.status.box
        x, y, w, h = self.area
        return box if self.pen.layout.tall else (x, y + h + 24, w, box[3])

    def setup(self) -> None:
        super().setup()
        pen, s, tall = self.pen, self.spec, self.pen.layout.tall
        x, y, w, _ = pen.layout.title.box
        if tall:
            rows = [(s.lead, 60, 700, 1.3), (f"[[{s.name}]]", 112, 800, 1.36), (s.tail, 74, 800, 1.3)]
            top, align = y + 6, "center"
        else:
            x, w = (60, 860) if s.clips else (160, 1600)
            align = "left" if s.clips else "center"
            big = 124 if s.clips else 168
            first, big = ((150, 800, 1.2), 82) if s.hero == "lead" else ((56, 700, 1.36), big)
            rows = [(s.lead, *first), (f"[[{s.name}]]", big, 800, 1.4), (s.tail, 60, 800, 1.36), (s.sub, 38, 500, 1.5)]  # fmt: skip
            top = 0
        self.blocks = []
        for text, size, weight, gap in rows:
            if text:
                color, most = pen.c.muted if size == 38 else "", 1 if size > 80 else 3
                lay = biggest(range(size, size * 3 // 4, -2), lambda z: pen.rich(text, w, z, weight, most, align, color=color, gap=gap))  # noqa: B023  # fmt: skip
                self.blocks.append((lay, x - lay.info["edge"], top, lay.info["edge"]))
                top += lay.height - 2 * lay.info["edge"] + (18 if size > 100 else 12)
        if tall and self.focus and top > self.area[1] - 10:
            raise Bad(
                f"{self.shot.id}: 첫 화면의 글이 화면 카드를 {top - self.area[1] + 10:.0f}픽셀 덮습니다. 줄여 주세요."
            )
        if not tall:
            shift = (pen.layout.size[1] - top) / 2
            self.blocks = [(a, b, t + shift, e) for a, b, t, e in self.blocks]
        self.small = pen.words(s.sub, pen.layout.note, False) if tall and s.sub else None

    def paint(self, im: Image.Image, i: int) -> None:
        if self.focus:
            self.card(im, self.picture(i), self.area)
            self.status(im, i)
        for n, (lay, x, y, e) in enumerate(self.blocks):
            a = self.shown(i, n, 0.12, 0) if self.shot.start else 1.0  # 영상의 첫 화면은 처음부터 다 보인다
            self.pen.put(im, lay, (x, y - e + 14 * (1 - a)), a)
        if self.small:
            self.pen.put(im, *self.small)


class Board(Stage):
    """글과 도형으로만 된 장면."""

    @property
    def room(self) -> tuple[int, int, int, int]:
        """글과 도형을 놓을 자리. 세로 화면에서는 안전 영역 안, 설명 자막의 위까지다."""
        x, y, w, h = self.pen.layout.body
        if self.pen.layout.tall and self.spec.note:
            h = self.pen.layout.note.box[1] - 28 - y
        return x, y, w, h

    def panel(self, w: int, h: int, own: bool = False, lit: bool = False) -> Image.Image:
        c = self.pen.c
        fill = mix(c.panel, c.badge, 0.35) if lit else c.panel
        return self.pen.shape(w, h, 24, fill, c.accent if own else c.line, 4 if own else 2)


class AgentArchitecture(Board):
    """누가 판단하고 누가 움직이는지. 신호가 한 바퀴 도는 차례대로 보인다."""

    def setup(self) -> None:
        x, y, w, h = self.room
        n, tall = len(self.spec.nodes), self.pen.layout.tall
        if tall:
            side, gap = 96 if self.spec.back else 0, 62
            each = (h - gap * (n - 1)) // n
            self.boxes = [(x, y + i * (each + gap), w - side, each) for i in range(n)]
        else:
            gap, foot = 76 if n < 5 else 52, 170 if self.spec.back else 0
            weights = [1.24 if s.own else 1.12 if s.by else 0.92 for s in self.spec.nodes]
            unit = (w - gap * (n - 1)) / sum(weights)
            high = min(400, h - foot - 40)
            top, at = y + (h - foot - high) // 2, float(x)
            self.boxes = []
            for k in weights:
                self.boxes.append((round(at), top, round(unit * k), high))
                at += unit * k + gap
        sizes = (56, 52, 48) if tall else (44, 40, 37, 34, 32)
        # 모든 칸이 같은 크기를 쓴다. 가장 긴 글이 들어가는 크기를 고른다
        self.cards = biggest(sizes, lambda big: [self._card(s, b, big) for s, b in zip(self.spec.nodes, self.boxes, strict=True)])  # fmt: skip

    def _card(self, s: Any, box: tuple[int, int, int, int], big: int) -> list[Image.Image]:
        """보통 때와 신호가 닿았을 때."""
        pen, c, tall = self.pen, self.pen.c, self.pen.layout.tall
        _, _, w, h = box
        out = []
        for lit in (False, True):
            im = self.panel(w, h, s.own, lit).copy()
            pad, small = (32, round(big * 0.68)) if tall else (18, max(28, round(big * 0.7)))
            rows = [pen.rich(s.title, w - 2 * pad, big, 800, 1, "center", color=c.accent if s.own else "", gap=1.24)]
            if s.text:
                rows.append(pen.rich(s.text, w - 2 * pad, small, 500, 3, "center", boxed=False, gap=1.42))
            for t in s.items:
                rows.append(pen.rich(t, w - 2 * pad, small - 2, 500, 2, "center", color=c.muted, boxed=False, gap=1.36))
            chip = round(small * 1.62) + 16 if s.by else 0
            tall_all = sum(r.height - 2 * r.info["edge"] for r in rows) + 12 * (len(rows) - 1) + chip
            if tall_all > h - 24:
                raise Bad(f"{self.shot.id}: ‘{s.title}’ 칸의 글이 {tall_all - h + 24}픽셀 넘칩니다. 줄여 주세요.")
            y = (h - tall_all) / 2
            if s.by:
                f = pen.font(small * 0.86, 700)
                cw = f.getlength(s.by) + f.size
                pen.chip(im, (w - cw) / 2, y + small * 0.8, s.by, small * 0.86, c.on_accent if s.own else c.text, c.accent if s.own else c.line)  # fmt: skip
                y += chip
            for r in rows:
                e = r.info["edge"]
                im.alpha_composite(r, (max(0, round(pad - e)), max(0, round(y - e))), (max(0, round(e - pad)), max(0, round(e - y))))  # fmt: skip
                y += r.height - 2 * e + 12
            out.append(im)
        return out

    def paint(self, im: Image.Image, i: int) -> None:
        pen, c, n, tall = self.pen, self.pen.c, len(self.boxes), self.pen.layout.tall
        sec, step = i / FPS, 0.34
        turn = n * step + 0.5  # 다 나타난 뒤 신호가 돈다
        lit = -1 if sec < turn else int((sec - turn) / 0.55) % n
        for k, (box, card) in enumerate(zip(self.boxes, self.cards, strict=True)):
            a = ease((sec - k * step) / 0.3)
            x, y, w, h = box
            pen.put(im, card[k == lit], (x, y + 12 * (1 - a)), a)
            if k < n - 1:
                nx, ny, nw, nh = self.boxes[k + 1]
                line = [(x + w / 2, y + h + 6), (x + w / 2, ny - 6)] if tall else [(x + w + 8, y + h / 2), (nx - 8, ny + nh / 2)]  # fmt: skip
                pen.arrow(im, line, c.accent if lit == k else c.muted, 6, ease((sec - k * step - 0.2) / 0.3))
        if self.spec.back:
            a, b = (self.boxes[k] for k in self.spec.back)
            grown = ease((sec - n * step) / 0.6)
            color = c.accent if lit == n - 1 else c.planning
            if tall:
                right = a[0] + a[2]
                pen.arrow(im, [(right + 4, a[1] + a[3] / 2), (right + 62, a[1] + a[3] / 2), (right + 62, b[1] + b[3] / 2), (right + 10, b[1] + b[3] / 2)], color, 6, grown)  # fmt: skip
            else:
                low = a[1] + a[3] + 74
                pen.arrow(im, [(a[0] + a[2] / 2, a[1] + a[3] + 6), (a[0] + a[2] / 2, low), (b[0] + b[2] / 2, low), (b[0] + b[2] / 2, b[1] + b[3] + 10)], color, 6, grown)  # fmt: skip
                if self.spec.back_text:
                    lay = pen.rich(self.spec.back_text, 1100, 34, 700, 1, "center", boxed=False)
                    mid = (a[0] + a[2] / 2 + b[0] + b[2] / 2) / 2
                    pen.put(im, lay, (mid - lay.width / 2, low + 16), grown)
        if self.spec.legend and not tall:
            x, y, w, h = pen.layout.body
            at = x + w
            for text, own in reversed(self.spec.legend):
                at -= pen.text(im, (at, y + h - 22), text, 26, 500, anchor="rm") + 14
                pen.put(im, self.panel(30, 30, own), (at - 30, y + h - 37))
                at -= 62


class RequestCard(Board):
    """사용자가 실제로 적은 말. 고른 줄만 보일 때는 일부라고 적는다."""

    def setup(self) -> None:
        pen, c, tall = self.pen, self.pen.c, self.pen.layout.tall
        x, y, w, h = self.room
        said = self.takes[self.spec.take].request
        rows = [s for s in said if not self.spec.pick or any(k in s for k in self.spec.pick)]
        if not rows or (lost := [k for k in self.spec.pick if not any(k in s for s in said)]):
            raise Bad(f"{self.shot.id}: 요청에 없는 낱말입니다: {', '.join(lost) if rows else '전부'}")
        side, gap = (52, 26) if tall else (90, 18)
        cols = 1 if tall or len(rows) <= 8 else 2  # 긴 원문은 두 단으로 나눠 다 보인다
        per = -(-len(rows) // cols)
        inner = (w - 2 * side - 60 * (cols - 1)) // cols

        def fit(size: int) -> tuple[list[Image.Image], list[list[int]], int]:
            lays = [pen.rich(self.marked(s), inner, size, 700 if tall else 500, 3, boxed=False, gap=1.32) for s in rows]
            highs = [[r.height - 2 * r.info["edge"] for r in lays[c * per : (c + 1) * per]] for c in range(cols)]
            high = max(sum(c) + gap * (len(c) - 1) for c in highs)
            if high > h - 180:
                raise Bad("요청이 카드보다 깁니다. pick 으로 줄을 골라 주세요.")
            return lays, highs, high

        lays, highs, high = biggest(range(66 if tall else 46, 27, -2), fit)
        if tall:
            h = min(h, high + 220)
        self.at0 = (x, y)
        self.card_im = self.panel(w, h).copy()
        label = "사용자의 요청" + (" (원문 일부)" if len(rows) < len(said) else " (원문)")
        pen.chip(self.card_im, side, 72, label, 32 if tall else 28, c.text, c.badge)
        self.rows, self.at = lays, []
        for n, col in enumerate(highs):
            top = y + 120 + (h - 150 - high) / 2
            for r, tall_one in zip(lays[n * per :], col, strict=False):
                self.at.append((x + side + n * (inner + 60) - r.info["edge"], top - r.info["edge"]))
                top += tall_one + gap

    def marked(self, s: str) -> str:
        for k in self.spec.mark:
            s = s.replace(k, f"[[{k}]]")
        return s

    def paint(self, im: Image.Image, i: int) -> None:
        self.pen.put(im, self.card_im, self.at0)
        for n, (r, at) in enumerate(zip(self.rows, self.at, strict=True)):
            self.pen.put(im, r, at, self.shown(i, n, min(0.18, 1.4 / len(self.rows))))


class ResultComparison(Board):
    """처음 표와 고친 표를 같은 자리에 번갈아 놓는다. 달라진 칸은 두 그림을 견줘 찾는다."""

    def setup(self) -> None:
        tall, (x, y, w, _) = self.pen.layout.tall, self.pen.layout.screen
        if not tall:
            x, y, w, _ = self.room
        pics, grids = [], []
        for run in self.shot.runs:
            rec = self.takes[run.take]
            if self.blank:
                pics.append(Image.new("RGB", rec.size, "#ffffff"))
                sw, sh = rec.size
                grids.append(Grid((sw // 4, sw // 2, sw * 3 // 4), tuple(sh // 2 + n * sh // 60 for n in range(7))))
                continue
            reader = rec.open(run.a)
            im = reader.at(run.a)
            reader.close()
            grid = find_table(im, rec.page) if im is not None and rec.page else None
            if not grid:
                raise Bad(f"{self.shot.id}: {run.take} 화면에서 표를 찾지 못했습니다. 표가 다 보이는 때를 골라 주세요.")
            pics.append(im)
            grids.append(grid)
        self.y = y + (92 if tall else 84)
        # 줄이 많은 표는 폭을 줄여, 아래에 놓일 숫자와 항목의 자리를 남긴다
        below = 440 + 62 * len(self.spec.items) if tall else 400 if self.spec.items else 290
        room = (self.pen.layout.safe[3] if tall else sum(self.room[1::2])) - below - self.y
        slim = min((g.box[2] + 16) / (g.box[3] + 16) for g in grids)
        self.wide = min(w if tall else 1560, round(room * slim))
        cuts = []
        for im, g in zip(pics, grids, strict=True):
            gx, gy, gw, gh = g.box
            pad = 8
            k = self.wide / (gw + 2 * pad)
            cuts.append(im.resize((self.wide, round((gh + 2 * pad) * k)), Image.Resampling.LANCZOS, box=(gx - pad, gy - pad, gx + gw + pad, gy + gh + pad)))  # fmt: skip
        self.high = min(c.height for c in cuts)
        self.cuts = [c.crop((0, 0, self.wide, self.high)) for c in cuts]
        g, k = grids[1], self.wide / (grids[1].box[2] + 16)
        self.marks = [(round((bx - g.box[0] + 8) * k), round((by - g.box[1] + 8) * k), round(bw * k), round(bh * k)) for _, _, (bx, by, bw, bh) in changed(pics[0], grids[0], pics[1], g)]  # fmt: skip
        self.x = x + (w - self.wide) // 2

    def paint(self, im: Image.Image, i: int) -> None:
        pen, c, tall, sec = self.pen, self.pen.c, self.pen.layout.tall, i / FPS
        turn = self.shot.frames / FPS * 0.32
        k = ease((sec - turn) / 0.3)
        pic = Image.blend(*self.cuts, k)
        if k >= 1:
            for n, (x, y, w, h) in enumerate(self.marks):
                if sec > turn + 0.3 + n * 0.1:
                    pen.mark(pic, (x, y, w, h), 0.75, "#F0A800", 4)
        now = k >= 0.5
        size = 40 if tall else 34
        mid = self.y - (50 if tall else 44)
        at = self.x
        for n, label in enumerate(self.spec.labels):
            on = n == now
            at += pen.chip(im, at, mid, label, size, c.on_accent if on else c.muted, c.accent if on else c.panel) + 14
        pen.chip(im, self.x + self.wide, mid, "멈춘 화면", size * 0.74, c.text, c.line, 500, right=True)
        self.card(im, pic, (self.x, self.y, self.wide, self.high))
        self.numbers(im, sec, turn)

    def numbers(self, im: Image.Image, sec: float, turn: float) -> None:
        pen, c, tall = self.pen, self.pen.c, self.pen.layout.tall
        old, new = self.spec.values
        a = ease((sec - turn) / 0.35)
        top = self.y + self.high
        if tall:
            x, _, w, _ = pen.layout.safe[0], 0, pen.layout.safe[2] - pen.layout.safe[0], 0
            mid = x + w / 2
            pen.text(im, (mid, top + 92), old, 84, 700, c.muted, "mm", room=w)
            if a > 0:
                pen.arrow(im, [(mid, top + 150), (mid, top + 210)], c.accent, 9, a)
                lay = pen.rich(f"[[{new}]]", w, 138, 800, 1, "center")
                pen.put(im, lay, (mid - lay.width / 2, top + 218 - lay.info["edge"] + 18 * (1 - a)), a)
            for n, (name, diff) in enumerate(self.spec.items):
                y = top + 440 + n * 62
                b = ease((sec - turn - 0.4 - n * 0.12) / 0.25)
                if b > 0:
                    row = Image.new("RGBA", (w, 60))
                    pen.text(row, (90, 30), name, 42, 500)
                    pen.text(row, (w - 90, 30), diff, 42, 800, c.accent if diff[0] in "+-" else c.muted, "rm")
                    pen.put(im, row, (x, y), b)
            return
        rows = 230 if self.spec.items else 120
        y = top + (sum(self.room[1::2]) - top - rows) / 2 + 60
        a0, b0 = pen.font(72, 700).getlength(old), pen.font(112, 800).getlength(new) + 112 * 0.28
        at = self.x + (self.wide - a0 - 176 - b0) / 2
        pen.text(im, (at, y), old, 72, 700, c.muted)
        if a > 0:
            pen.arrow(im, [(at + a0 + 36, y), (at + a0 + 138, y)], c.accent, 9, a)
            lay = pen.rich(f"[[{new}]]", 900, 112, 800, 1)
            pen.put(im, lay, (at + a0 + 172 - lay.info["edge"], y - lay.height / 2), a)
        each = self.wide / max(1, len(self.spec.items))
        for n, (name, diff) in enumerate(self.spec.items):
            b = ease((sec - turn - 0.4 - n * 0.12) / 0.25)
            if b > 0:
                row = Image.new("RGBA", (round(each), 70))
                left = (each - pen.font(38, 500).getlength(name) - 20 - pen.font(42, 800).getlength(diff)) / 2
                left += pen.text(row, (left, 35), name, 38, 500) + 20
                pen.text(row, (left, 35), diff, 42, 800, c.accent if diff[0] in "+-" else c.muted)
                pen.put(im, row, (self.x + n * each, y + 100), b)


class VerificationReport(Board):
    """앱이 스스로 한 검사와, 촬영이 끝난 뒤 저장된 파일을 따로 채점한 것을 나눠 보인다."""

    def setup(self) -> None:
        pen, c, tall = self.pen, self.pen.c, self.pen.layout.tall
        x, y, w, h = self.room
        checks = self.takes[self.spec.take].checks
        if not checks:
            raise Bad(f"{self.shot.id}: 기록에 앱의 검사 결과가 없습니다.")
        two = bool(self.spec.grades)
        half = w if tall or not two else (w - 40) // 2
        high = h if not (tall and two) else (h - 30) // 2
        if not tall:
            high = min(h, 150 + 92 * len(checks))
            y += (h - high) // 2
        self.boxes = [(x, y, half, high)]
        if two:
            self.boxes.append((x, y + high + 30, half, high) if tall else (x + half + 40, y, half, high))
        self.sheets = []
        for box, heading in zip(self.boxes, (self.spec.heading, self.spec.grade_heading), strict=False):
            im = self.panel(box[2], box[3]).copy()
            pen.text(im, (44, 58), heading, 38, 800, room=box[2] - 88)
            self.sheets.append(im)
        self.items: list[tuple[Image.Image, float, float]] = []
        step = min(92, (high - 130) / len(checks))
        for n, (name, ok) in enumerate(checks):
            self.items.append((self.line(name, ok, half - 88), x + 44, y + 118 + n * step))
        if two:
            bx, by, bw, _ = self.boxes[1]
            top = by + 118
            missed: list[str] = []
            for key, name in self.spec.grades:
                if key not in self.show.material.grades:
                    raise Bad(f"{self.shot.id}: 채점 기록이 없습니다: {key}")
                good, total, miss = self.show.material.grades[key]
                missed += [m for m in miss if m not in missed]
                row = Image.new("RGBA", (bw - 88, 130))
                pen.text(row, (0, 60), name, 34, 500)
                w2 = pen.text(row, (bw - 88, 60), f" / {total}", 44, 500, c.muted, "rm")
                pen.text(row, (bw - 88 - w2, 60), str(good), 88, 800, c.accent if good < total else c.good, "rm")
                self.items.append((row, bx + 44, top))
                top += 136
            for m in missed:
                lay = pen.rich("떨어진 항목: " + self.spec.misses.get(m, m), bw - 88, 30, 500, 3, color=c.wait, boxed=False, gap=1.4)  # fmt: skip
                self.items.append((lay, bx + 44 - lay.info["edge"], top + 14 - lay.info["edge"]))
                top += lay.height - 2 * lay.info["edge"] + 10

    def line(self, name: str, ok: bool, w: int) -> Image.Image:
        pen, c = self.pen, self.pen.c
        im = Image.new("RGBA", (w, 64))
        pen.put(im, pen.disc(21, c.good if ok else c.wait), (0, 11))
        d = ImageDraw.Draw(im)
        if ok:
            d.line([(11, 33), (18, 40), (31, 24)], fill=c.on_accent, width=5, joint="curve")
        else:
            d.line([(14, 25), (28, 39)], fill=c.on_accent, width=5)
            d.line([(28, 25), (14, 39)], fill=c.on_accent, width=5)
        pen.text(im, (62, 32), name, 36, 500)
        return im

    def paint(self, im: Image.Image, i: int) -> None:
        for sheet, (x, y, *_) in zip(self.sheets, self.boxes, strict=True):
            self.pen.put(im, sheet, (x, y))
        for n, (lay, x, y) in enumerate(self.items):
            self.pen.put(im, lay, (x, y), self.shown(i, n, 0.12))


class FeatureList(Board):
    def setup(self) -> None:
        pen, c, tall = self.pen, self.pen.c, self.pen.layout.tall
        x, y, w, h = self.room
        cols = 1 if tall else self.spec.columns
        lines = -(-len(self.spec.items) // cols)
        gap = 24
        bw, bh = (w - gap * (cols - 1)) // cols, min(190, (h - gap * (lines - 1)) // lines)
        top = y + (h - (bh * lines + gap * (lines - 1))) // 2
        self.cards = []
        for n, s in enumerate(self.spec.items):
            im = self.panel(bw, bh, s.own).copy()
            used = 0
            if s.by:
                used = pen.chip(im, bw - 30, bh / 2, s.by, 26, c.on_accent if s.own else c.text, c.accent if s.own else c.line, right=True) + 24  # fmt: skip
            room = bw - 72 - used
            pen.text(im, (36, bh * (0.36 if s.text else 0.5)), s.title, 38, 800, room=room)
            if s.text:
                pen.text(im, (36, bh * 0.70), s.text, 28, 500, c.muted, room=room)
            self.cards.append((im, (x + (n % cols) * (bw + gap), top + n // cols * (bh + gap))))

    def paint(self, im: Image.Image, i: int) -> None:
        for n, (card, (x, y)) in enumerate(self.cards):
            a = self.shown(i, n, 0.12)
            self.pen.put(im, card, (x, y + 12 * (1 - a)), a)


class ExecutionMetrics(Board):
    """실제로 걸린 시간, 부른 횟수, 비용. 영상의 길이가 아니라 기록에서 읽은 값이다."""

    def setup(self) -> None:
        pen, c, tall = self.pen, self.pen.c, self.pen.layout.tall
        x, y, w, h = self.room
        n, gap = len(self.spec.items), 28
        foot = 90 if self.spec.small else 0
        bw, bh = (w, (h - foot - gap * (n - 1)) // n) if tall else ((w - gap * (n - 1)) // n, min(460, h - foot))
        top = y if tall else y + (h - foot - bh) // 2
        self.cards = []
        for k, s in enumerate(self.spec.items):
            im = self.panel(bw, bh).copy()
            hot = c.accent if k == n - 1 else c.text
            if tall:
                pen.text(im, (48, bh / 2 - (26 if s.text else 0)), s.label, 50, 700)
                if s.text:
                    pen.text(im, (48, bh / 2 + 34), s.text, 30, 500, c.muted)
                pen.text(im, (bw - 48, bh / 2), s.value, 104, 800, hot, "rm", room=bw * 0.62)
            else:
                pen.text(im, (bw / 2, bh * 0.22), s.label, 38, 500, anchor="mm", room=bw - 60)
                pen.text(im, (bw / 2, bh * 0.50), s.value, 104, 800, hot, "mm", room=bw - 60)
                if s.text:
                    lay = pen.rich(s.text, bw - 80, 28, 500, 2, "center", boxed=False, color=c.muted, gap=1.4)
                    im.alpha_composite(lay, (40 - lay.info["edge"], round(bh * 0.72) - lay.info["edge"]))
            self.cards.append((im, (x, top + k * (bh + gap)) if tall else (x + k * (bw + gap), top)))
        self.small = None
        if self.spec.small:
            lay = pen.rich(self.spec.small, w, 32, 500, 2, "center", boxed=False, color=c.muted, gap=1.4)
            low = top + (n * (bh + gap) if tall else bh + 34)
            self.small = (lay, (x - lay.info["edge"], low - lay.info["edge"]))

    def paint(self, im: Image.Image, i: int) -> None:
        for n, (card, (x, y)) in enumerate(self.cards):
            a = self.shown(i, n)
            self.pen.put(im, card, (x, y + 12 * (1 - a)), a)
        if self.small:
            self.pen.put(im, *self.small, self.shown(i, len(self.cards)))


class ComputerUseOutro(Board):
    titled = False

    def setup(self) -> None:
        pen, c, tall, e = self.pen, self.pen.c, self.pen.layout.tall, self.show.episode
        x, w = (pen.layout.safe[0], pen.layout.safe[2] - pen.layout.safe[0]) if tall else (160, 1600)
        rows = [(e.project, 170, 800, 1.16, True), (f"[[{e.brand}]]", 104, 800, 1.36, True)]
        rows += [(f"Powered by {e.model}", 40, 500, 1.4, True)]
        rows += [(self.spec.message, 54 if tall else 52, 700, 1.4, False), (self.spec.small, 34, 500, 1.4, False)]
        self.rows, top = [], 0.0
        for s, size, weight, gap, boxed in rows:
            if not s:
                continue
            color = c.muted if size < 45 else ""
            lay = pen.rich(s, w, size, weight, 3, "center", boxed, color, gap)
            edge = lay.info["edge"]
            top += 44 if size in (54, 52) else 16
            self.rows.append((lay, x - edge, top - edge))
            top += lay.height - 2 * edge
        high = pen.layout.safe[3] - pen.layout.safe[1] if tall else pen.layout.size[1]
        shift = (pen.layout.safe[1] if tall else 0) + (high - top) / 2
        self.rows = [(a, b, t + shift) for a, b, t in self.rows]

    def paint(self, im: Image.Image, i: int) -> None:
        for n, (lay, x, y) in enumerate(self.rows):
            a = self.shown(i, n, 0.12, 0)
            self.pen.put(im, lay, (x, y + 14 * (1 - a)), a)


COMPONENTS: dict[str, type[Stage]] = {
    k.__name__: k
    for k in (ComputerUseIntro, AgentArchitecture, RequestCard, ScreenDemo, ResultComparison, VerificationReport, FeatureList, ExecutionMetrics, ComputerUseOutro)
}  # fmt: skip


def stage(pen: Pen, show: Show, sheet: Sheet, shot: Shot, blank: bool = False) -> Stage:
    from . import space, versus  # noqa: F401, PLC0415  3D 장면과 모델을 견주는 장면. 이 파일의 것을 쓰므로 여기서 부른다

    try:
        return COMPONENTS[shot.component](pen, show, sheet, shot, blank)
    except LookupError as e:
        raise Bad(f"{show.path.name} {sheet.target}.{shot.id}: {e}") from None
    except Bad as e:
        raise Bad(f"{show.path.name} {sheet.target}.{shot.id}: {e}") from None


def turn(before: Image.Image, now: Image.Image, base: Image.Image, screen: Image.Image | None, k: float) -> Image.Image:
    """장면이 바뀌는 사이. 화면끼리는 서로 녹아들고, 글은 앞 글이 사라진 뒤에 나타나 겹치지 않는다."""
    words = Image.blend(before, base, ease(k * 2)) if k < 0.5 else Image.blend(base, now, ease(k * 2 - 1))
    return words if screen is None else Image.composite(Image.blend(before, now, ease(k)), words, screen)


def frames(show: Show, sheet: Sheet, n: int) -> Iterator[Image.Image]:
    """n번째 장면의 모든 프레임. 앞 장면에서 넘어오는 것까지 스스로 그려, 장면마다 따로 만들어도 이어 붙는다."""
    pen = Pen(show.theme, show.layouts[sheet.target])
    last = screen = None
    now = stage(pen, show, sheet, sheet.shots[n])
    try:
        if n:
            prev = stage(pen, show, sheet, sheet.shots[n - 1])
            last = prev.frame(prev.shot.frames - 1)
            prev.close()
            if isinstance(prev, Footage) and isinstance(now, Footage) and prev.area == now.area:
                x, y, w, h = now.area
                screen = Image.new("L", last.size)
                screen.paste(pen.shape(w, h, show.theme.frame.radius, "#ffffff").getchannel("A"), (x, y))
        cut = round(show.theme.motion.cut * FPS)
        for i in range(now.shot.frames):
            im = now.frame(i)
            yield turn(last, im, now.canvas(i), screen, (i + 1) / (cut + 1)) if last and i < cut else im
    finally:
        now.close()


def still(show: Show, sheet: Sheet, n: int, i: int, blank: bool = False) -> Image.Image:
    """장면의 한 프레임. blank 면 원본을 읽지 않고 글과 자리만 그려 본다."""
    one = stage(Pen(show.theme, show.layouts[sheet.target]), show, sheet, sheet.shots[n], blank)
    try:
        return one.frame(i)
    except Bad as e:
        raise Bad(f"{show.path.name} {sheet.target}.{sheet.shots[n].id}: {e}") from None
    finally:
        one.close()
