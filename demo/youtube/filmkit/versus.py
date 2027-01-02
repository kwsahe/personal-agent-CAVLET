# ruff: noqa: E501 (좌표와 문구는 한 줄로 둔다)
"""여러 모델을 견주는 장면. 모델의 이름, 색, 값은 모두 Material.versus(실험 결과)에서 온다. 설정에는 적지 않는다.

장면: ModelCards SplitScreen ModelChart ModelTable

시험하지 않은 모델은 나오지 않고, 녹화가 없는 칸에는 그 까닭이, 재지 못한 값에는 '미측정'이 적힌다.
"""

from typing import Any

from PIL import Image, ImageDraw

from .board import FPS, Run, Shot
from .parts import COMPONENTS, Board, Footage
from .pen import biggest, ease
from .record import Rival, Score, Versus
from .settings import Bad, ScreenDemo


def seconds(s: float) -> str:
    m, s = divmod(int(s), 60)
    return f"{m}:{s:02}"


class Rivals(Board):
    """모델마다 칸이나 줄이 하나씩인 장면."""

    @property
    def versus(self) -> Versus:
        if not (v := self.show.material.versus) or not v.rivals:
            raise Bad("견줄 결과가 없는 자료입니다. 어댑터가 versus 를 채워야 합니다.")
        return v

    def name(self, im: Image.Image, x: float, y: float, r: Rival, size: float, room: float = 0) -> float:
        """색 점과 이름. 색만으로 가르지 않게 이름을 늘 함께 적는다."""
        dot = round(size * 0.3)
        self.pen.put(im, self.pen.disc(dot, r.color, "#ffffff", 2), (x, y - dot))
        gap = dot * 2 + size * 0.35
        return gap + self.pen.text(im, (x + gap, y), r.name, size, 800, room=room - gap if room else 0)

    def foot(self, text: str) -> None:
        """그래프와 표 아래의 작은 글. 표본이 몇 개인지 적는 자리다."""
        self.small = None
        if text:
            x, y, w, h = self.room
            lay = self.pen.rich(text, w, 30, 500, 2, "center", boxed=False, color=self.pen.c.muted, gap=1.4)
            e = lay.info["edge"]
            self.small = (lay, (x - e, y + h - lay.height + e))

    def paint(self, im: Image.Image, i: int) -> None:
        if self.small:
            self.pen.put(im, *self.small)


class ModelCards(Rivals):
    """실제로 시험한 모델만 소개한다."""

    def setup(self) -> None:
        pen, c, tall, rivals = self.pen, self.pen.c, self.pen.layout.tall, self.versus.rivals
        self.foot(self.spec.small)
        if lost := [r.id for r in rivals if r.id not in self.spec.about]:
            raise Bad(f"about 에 소개가 없는 모델입니다: {', '.join(lost)}")
        x, y, w, h = self.room
        h -= 90 if self.small else 0
        n, gap = len(rivals), 30
        bw, bh = (w, min(300, (h - gap * (n - 1)) // n)) if tall else ((w - gap * (n - 1)) // n, min(460, h))
        top = y + (h - (bh * n + gap * (n - 1) if tall else bh)) // 2
        self.cards = []
        for k, r in enumerate(rivals):
            about, im = self.spec.about[r.id], self.panel(bw, bh).copy()
            pen.put(im, pen.shape(bw - 80, 8, 4, r.color), (40, 40))
            used = (
                pen.chip(im, bw - 40, 92, about.by, 26, c.text, c.badge, right=True) + 20 if tall else 0
            )  # 세로에서는 이름 옆에 둔다
            pen.text(im, (40, 92 if tall else 118), r.name, 46 if tall else 52, 800, room=bw - 80 - used)
            if not tall:
                pen.chip(im, 40, 190, about.by, 28, c.text, c.badge)
            lay = pen.rich(about.text, bw - 80, 34, 500, 2 if tall else 4, boxed=False, gap=1.4)
            if (low := 134 if tall else 232) + lay.height - 2 * lay.info["edge"] > bh - 20:
                raise Bad(f"소개가 칸보다 깁니다. 줄여 주세요: {about.text}")
            im.alpha_composite(lay, (40 - lay.info["edge"], low - lay.info["edge"]))
            self.cards.append((im, (x, top + k * (bh + gap)) if tall else (x + k * (bw + gap), top)))

    def paint(self, im: Image.Image, i: int) -> None:
        super().paint(im, i)
        for n, (card, (x, y)) in enumerate(self.cards):
            a = self.shown(i, n, 0.2)
            self.pen.put(im, card, (x, y + 12 * (1 - a)), a)


class Pane(Footage):
    """분할 화면의 한 칸. 저마다의 녹화를 저마다의 배속으로 보인다."""

    titled = False

    def __init__(self, box: tuple[int, int, int, int], *a: Any) -> None:
        self.box = box
        super().__init__(*a)

    def screen_box(self) -> tuple[int, int, int, int]:
        return self.box

    def picture(self, i: int, later: float = 0.0) -> Image.Image:
        last = self.shot.frames - 1  # 먼저 끝난 칸은 마지막 화면에 멈춘다. 누른 표시는 얼지 않고 사라진다
        return super().picture(min(i, last), max(0, i - last) / FPS)


class SplitScreen(Rivals):
    """같은 일을 하는 녹화를 나란히. 처음부터 끝까지 볼 때는 모두 같은 배속이라 누가 먼저 끝나는지가 실제와 같다."""

    def setup(self) -> None:
        self.foot("")
        s, tall, lost = self.spec, self.pen.layout.tall, self.shot.lost
        x, y, w, h = self.room
        gap = 24 if tall else 30
        shown = [r for r in self.versus.rivals if r.id not in lost]
        if len(shown) < 2:  # 견줄 것이 남지 않으면 빈 칸도 그대로 두고 그 안에 까닭을 적는다
            shown = self.versus.rivals
        self.away = ", ".join(f"{r.name}: {lost[r.id]}" for r in self.versus.rivals if r not in shown)
        h -= 46 if tall and self.away else 0
        n = len(shown)
        self.panes: list[tuple[Rival, tuple[int, int, int, int], Pane | None]] = []
        runs = {r.take: r for r in self.shot.runs}
        for k, r in enumerate(shown):
            if tall:
                high = (h - gap * (n - 1)) // n
                box = (x, y + k * (high + gap), round(w * 0.66), high)
            else:
                wide = (w - gap * (n - 1)) // n
                box = (x + k * (wide + gap), y + 62, wide, h - 62 - 116)
            run, pane = runs.get(f"{r.id}.{s.case}"), None
            if run:
                spec = ScreenDemo.model_validate({"component": "ScreenDemo", "id": s.id, "seconds": run.frames / FPS, "take": run.take, "pick": {"event": "start", "from": 0, "to": 1}, "views": [v.model_dump() for v in s.views], "step": s.step})  # fmt: skip
                pane = Pane(box, self.pen, self.show, self.sheet, Shot(s.id, "ScreenDemo", spec, 0, run.frames, [run], tables=self.shot.panes.get(run.take, [])), self.blank)  # fmt: skip
            self.panes.append((r, box, pane))

    def close(self) -> None:
        for _, _, pane in self.panes:
            if pane:
                pane.close()

    def paint(self, im: Image.Image, i: int) -> None:
        for r, box, pane in self.panes:
            x, y, w, h = box
            if pane:
                pane.card(im, pane.picture(i), box)
            else:
                self.pen.put(im, self.panel(w, h), (x, y))
                lay = self.pen.rich(self.shot.lost[r.id], w - 60, 32, 500, 4, "center", boxed=False, color=self.pen.c.muted, gap=1.45)  # fmt: skip
                self.pen.put(im, lay, (x + 30 - lay.info["edge"], y + (h - lay.height) / 2))
            (self.beside if self.pen.layout.tall else self.around)(im, i, r, box, pane)
        if self.away:
            look, c = self.pen.layout, self.pen.c
            x, y, w, h = self.room
            at = (x + w / 2, y + h - 18) if look.tall else (look.safe[2], look.note.box[1] + 25)
            self.pen.text(im, at, self.away, 26, 500, c.muted, "mm" if look.tall else "rm")

    def facts(self, i: int, pane: Pane) -> tuple[Run, float, bool, str]:
        """(조각, 원본의 시각, 멈췄는지, 배속 표시)."""
        run, frames = pane.shot.runs[0], pane.shot.frames
        t = run.at(min(i, frames))  # 멈춘 뒤에는 조각의 끝 시각
        return (
            run,
            t,
            i >= frames,
            "멈춘 화면" if i >= frames or not run.speed else f"{run.speed:g}배속" if run.speed != 1 else "실제 속도",
        )

    def state(self, run: Run, t: float) -> tuple[str, str]:
        """(지금 상태, 색). 끝난 뒤에는 채점 결과를 적는다."""
        c, rec = self.pen.c, self.takes[run.take]
        if t >= rec.end - (run.speed or 1) / FPS:
            return (rec.verdict or ("일을 마침" if rec.done else "끝내지 못함")), c.good if rec.passed else c.wait
        act = rec.doing(t)
        return (act.text, c.accent) if act else ("다음 일을 정하는 중", c.planning) if t >= rec.asked else ("", c.muted)

    def around(self, im: Image.Image, i: int, r: Rival, box: tuple[int, int, int, int], pane: Pane | None) -> None:
        pen, (x, y, w, h) = self.pen, box
        self.name(im, x + 4, y - 32, r, 34)
        if not pane:
            return
        run, t, stopped, speed = self.facts(i, pane)
        rec, fast = self.takes[run.take], run.speed != 1 and not stopped
        pen.chip(im, x + w, y - 32, speed, 26, pen.c.on_accent if fast else pen.c.text, pen.c.accent if fast else pen.c.line, right=True)  # fmt: skip
        low = y + h + 38
        said, color = self.state(run, t)
        used = pen.text(im, (x + w, low), rec.elapsed(t), 44, 800, anchor="rm") + 24
        size = next((z for z in (30, 27, 24) if pen.font(z, 700).getlength(said) <= w - used), 0)
        if not size:
            raise Bad(f"상태를 적을 자리가 모자랍니다: {said}")
        pen.text(im, (x + 4, low), said, size, 700, color)
        pen.text(im, (x + 4, low + 44), f"호출 {rec.called(t)}번, 비용 {rec.cost(t)}", 26, 500, pen.c.muted)

    def beside(self, im: Image.Image, i: int, r: Rival, box: tuple[int, int, int, int], pane: Pane | None) -> None:
        pen, (x, y, w, h) = self.pen, box
        left, room = x + w + 22, self.room[2] - w - 22
        size = biggest(range(38, 25, -2), lambda z: self._fits(r.name, z, room))
        self.name(im, left, y + 30, r, size)
        if not pane:
            return
        run, t, stopped, speed = self.facts(i, pane)
        rec, fast = self.takes[run.take], run.speed != 1 and not stopped
        pen.text(im, (left, y + h * 0.36), rec.elapsed(t), 72, 800)
        said, color = self.state(run, t)
        pen.text(im, (left, y + h * 0.36 + 54), f"호출 {rec.called(t)}번, {rec.cost(t)}", 24, 500, pen.c.muted, room=room)
        lay = pen.rich(said, room, 28, 700, 2, boxed=False, color=color, gap=1.3)
        pen.put(im, lay, (left - lay.info["edge"], y + h * 0.64 - lay.info["edge"]))
        pen.chip(im, left, y + h - 26, speed, 26, pen.c.on_accent if fast else pen.c.text, pen.c.accent if fast else pen.c.line)  # fmt: skip

    def _fits(self, name: str, size: int, room: float) -> int:
        if self.pen.font(size, 800).getlength(name) + size * 0.95 > room:
            raise Bad(f"모델 이름이 자리보다 깁니다: {name}")
        return size


class ModelChart(Rivals):
    """지표 하나나 둘을 막대로. 막대는 중앙값이고, 그 위의 점은 시험 하나하나다."""

    def setup(self) -> None:
        self.foot(self.spec.small)
        self.charts = []
        x, y, w, h = self.room
        h -= 100 if self.small else 0
        n, tall, gap = len(self.spec.metrics), self.pen.layout.tall, 40
        for k, key in enumerate(self.spec.metrics):
            title, scores = self.versus.metric(key)
            box = (x, y + k * ((h + gap) // n), w, (h - gap * (n - 1)) // n) if tall else (x + k * ((w + gap) // n), y, (w - gap * (n - 1)) // n, h)  # fmt: skip
            self.charts.append((title, scores, box))

    def paint(self, im: Image.Image, i: int) -> None:
        super().paint(im, i)
        for title, scores, box in self.charts:
            self.chart(im, i, title, scores, box)

    def chart(self, im: Image.Image, i: int, title: str, scores: dict[str, Score], box: tuple[int, int, int, int]) -> None:  # fmt: skip
        pen, c, (x, y, w, h), rivals = self.pen, self.pen.c, box, self.versus.rivals
        pen.put(im, self.panel(w, h), (x, y))
        pen.text(im, (x + 44, y + 54), title, 38, 800, room=w - 88)
        line = min(190, (h - 110) / len(rivals))
        top = y + 96 + (h - 110 - line * len(rivals)) / 2
        size = 52 if line > 120 else 40
        wide = max(pen.font(size, 800).getlength(s.text) for s in scores.values())
        room = w - 88 - wide - 34  # 가장 긴 막대 옆에도 값이 들어간다
        if room < 160:
            raise Bad(f"막대를 그릴 자리가 모자랍니다: {title}")
        most = max([v for s in scores.values() for v in (*s.runs, s.value or 0)], default=0) or 1
        for k, r in enumerate(rivals):
            s, low = scores[r.id], top + k * line
            self.name(im, x + 44, low + line * 0.24, r, 32, w - 88)
            mid, bar, a = low + line * 0.62, min(44, round(line * 0.3)), ease((i / FPS - 0.2 - k * 0.2) / 0.7)
            if s.whole:
                end = self.pips(im, x + 44, mid, room, bar, s, r.color, a)
            else:
                end = round(room * (s.value or 0) / most * a)
                if end >= 8:
                    pen.put(im, pen.shape(end, bar, 6, r.color), (x + 44, mid - bar / 2))
                for v in s.runs if a >= 1 else ():
                    pen.put(im, pen.disc(9, "#ffffff", c.background, 3), (x + 44 + room * v / most - 9, mid - 9))
                end = max(end, round(room * max(s.runs, default=0) / most + 8) if a >= 1 else 0)
            pen.text(im, (x + 44 + end + 24, mid), s.text, size, 800, c.text if s.value is not None else c.muted)

    def pips(self, im: Image.Image, x: float, mid: float, room: float, bar: int, s: Score, color: str, a: float) -> int:
        """'5개 가운데 4개'는 칸으로 보인다. 몇 번 하지 않았다는 것이 그대로 드러난다."""
        if s.whole > 12:  # 칸이 눈에 셀 수 없이 많으면 이어진 막대로 그린다
            self.pen.put(im, self.pen.shape(round(room), bar, 6, self.pen.c.background), (x, mid - bar / 2))
            if (done := round(room * (s.value or 0) / s.whole * a)) >= 8:
                self.pen.put(im, self.pen.shape(done, bar, 6, color), (x, mid - bar / 2))
            return round(room)
        gap = 8
        each = min(92.0, (room - gap * (s.whole - 1)) / s.whole)
        for n in range(s.whole):
            on = n < (s.value or 0) and a > n / s.whole
            patch = self.pen.shape(max(2, round(each)), bar, 6, color if on else self.pen.c.background, color, 2)  # fmt: skip
            self.pen.put(im, patch, (x + n * (each + gap), mid - bar / 2))
        return round(s.whole * (each + gap) - gap)


class ModelTable(Rivals):
    """지표를 줄로, 모델을 칸으로. 어느 쪽이 낫다고 색으로 말하지 않는다."""

    def setup(self) -> None:
        self.foot(self.spec.small)
        pen, c, rivals, tall = self.pen, self.pen.c, self.versus.rivals, self.pen.layout.tall
        x, y, w, h = self.room
        h -= 100 if self.small else 0
        rows = [self.versus.metric(k) for k in self.spec.rows]
        head = 96
        line = min(104, (h - head) // len(rows))
        high = head + line * len(rows) + 12
        first = round(w * (0.31 if tall else 0.28))
        each = (w - first - 24) // len(rivals)

        def fit(size: int) -> tuple[Image.Image, list[Image.Image]]:
            top = self.panel(w, high).copy()
            for k, r in enumerate(rivals):
                self.name(top, first + k * each + 12, head / 2 + 6, r, min(size, 36), each - 20)
            out = []
            for title, scores in rows:
                im = Image.new("RGBA", (w, line))
                ImageDraw.Draw(im).line([(32, 0), (w - 32, 0)], fill=c.line, width=2)
                pen.text(im, (32, line / 2), title, size * 0.86, 500, c.muted, room=first - 40)
                for k, r in enumerate(rivals):
                    s = scores[r.id]
                    pen.text(im, (first + k * each + 12, line / 2), s.text, size, 800, c.text if s.value is not None else c.muted, room=each - 20)  # fmt: skip
                out.append(im)
            return top, out

        self.top, self.lines = biggest(range(44, 21, -2), fit)
        self.at = (x, y + (h - high) // 2)
        self.head, self.line = head, line

    def paint(self, im: Image.Image, i: int) -> None:
        super().paint(im, i)
        self.pen.put(im, self.top, self.at)
        for n, lay in enumerate(self.lines):
            self.pen.put(im, lay, (self.at[0], self.at[1] + self.head + n * self.line), self.shown(i, n, 0.16))


COMPONENTS.update({k.__name__: k for k in (ModelCards, SplitScreen, ModelChart, ModelTable)})
