# ruff: noqa: E501 (자리 계산은 한 줄로 둔다)
"""3D 물체에 붙일 그림과 장면에 넘길 값을 만든다. 글자는 2D 장면과 같은 붓(pen)으로 그려 글꼴과 색이 같다.

모델 이름과 색, 측정값은 실험 결과(Material.versus)에서, 시트의 내용은 실제 파일(Material.papers)에서 온다.
"""

import hashlib
from pathlib import Path
from typing import Any

from filmkit.board import Shot
from filmkit.pen import Pen, biggest, mix
from filmkit.record import Rival, Score, Versus
from filmkit.settings import Bad, Show
from PIL import Image, ImageDraw

UNIT = 520  # 3D 길이 1에 쓰는 픽셀. 가장 가까이 보일 때의 크기보다 조금 크다


def first_line(name: str) -> tuple[str, str]:
    """'Claude Haiku 5.5' 를 크게 쓸 말과 작게 쓸 말로 나눈다."""
    head, _, tail = name.rpartition(" ")
    return (head, tail) if head and tail[:1].isdigit() else (name, "")


class Look:
    def __init__(self, show: Show, target: str, shot: Shot, store: Path) -> None:
        self.show, self.shot, self.spec, self.store = show, shot, shot.spec, store
        self.pen = Pen(show.theme, show.layouts[target])
        self.c, self.tall = show.theme.colors, show.layouts[target].tall
        self.pictures: dict[str, str] = {}
        self.marks: list[str] = []
        store.mkdir(parents=True, exist_ok=True)

    # ── 그림 ──

    def keep(self, name: str, im: Image.Image) -> str:
        """내용이 같은 그림은 한 번만 적는다. 이름은 내용의 지문이다."""
        mark = hashlib.sha256(im.tobytes() + repr(im.size).encode()).hexdigest()[:20]
        p = self.store / f"{mark}.png"
        if not p.exists():
            half = p.with_suffix(".half")
            im.save(half, "PNG")
            half.replace(p)
        self.pictures[name] = str(p)
        self.marks.append(f"{name}:{mark}")
        return name

    def sheet(self, w: float, h: float) -> Image.Image:
        return Image.new("RGBA", (round(w * UNIT), round(h * UNIT)), (255, 255, 255, 0))

    def write(self, im: Image.Image, s: str, box: tuple[int, int, int, int], sizes: range, weight: int, color: str = "", lines: int = 1, align: str = "left") -> int:  # fmt: skip
        """상자에 들어가는 가장 큰 크기로 적는다. 아래 끝을 돌려준다."""
        x, y, w, h = box

        def fit(size: int) -> Image.Image:
            lay = self.pen.rich(s, w, size, weight, lines, align, boxed=False, color=color, gap=1.28)
            if lay.height - 2 * lay.info["edge"] > h:
                raise Bad(f"3D 장면의 글이 자리보다 깁니다. 줄여 주세요: {s}")
            return lay

        lay = biggest(sizes, fit)
        e = lay.info["edge"]
        im.alpha_composite(lay, (max(0, x - e), max(0, y - e)), (max(0, e - x), max(0, e - y)))
        return y + lay.height - 2 * e

    # ── 장면마다 쓰는 값 ──

    @property
    def versus(self) -> Versus:
        v = self.show.material.versus
        if not v or not v.rivals:
            raise Bad("견줄 결과가 없는 자료입니다. 어댑터가 versus 를 채워야 합니다.")
        return v

    def model(self, r: Rival, w: float, h: float) -> dict[str, Any]:
        about = self.spec.about.get(r.id)
        if not about:
            raise Bad(f"about 에 소개가 없는 모델입니다: {r.id}")
        im = self.sheet(w, h)
        big, small = first_line(r.name)
        room = im.width - 120
        low = self.write(im, big, (60, 96 if self.tall else 110, room if not small or not self.tall else room - 150, 300), range(104, 47, -4), 800)
        if small:
            if self.tall:
                self.pen.text(im, (im.width - 60, 96 + 60), small, 66, 500, self.c.muted, "rm")
            else:
                self.pen.text(im, (60, low + 46), small, 88, 500, self.c.muted)
                low += 106
        top, by = low + (30 if self.tall else 40), 48
        self.pen.chip(im, 60, top + by * 0.8, about.by, by, self.c.text, self.c.badge)
        self.write(im, about.text, (60, round(top + by * 2.2), room, round(im.height - top - by * 2.2 - 40)), range(62, 29, -2), 500, mix(self.c.text, self.c.muted, 0.3), 2 if self.tall else 4)
        return {"picture": self.keep(f"model.{r.id}", im), "color": r.color}

    def models(self) -> dict[str, Any]:
        w, h = (2.7, 0.98) if self.tall else (1.72, 1.3)
        return {"shape": (w, h), "cards": [self.model(r, w, h) for r in self.versus.rivals]}

    def unfold(self) -> dict[str, Any]:
        w, h = (2.5, 0.92) if self.tall else (1.9, 1.12)
        cards = []
        for n, card in enumerate(self.spec.cards):
            im = self.sheet(w, h)
            self.write(im, card.label, (56, 96, im.width - 112, 90), range(60, 33, -2), 500, self.c.muted)
            low = self.write(im, card.value, (56, 172, im.width - 112, 250), range(132 if self.tall else 184, 59, -4), 800)
            if card.text:
                self.write(im, card.text, (56, low + 14, im.width - 112, im.height - low - 30), range(46 if self.tall else 56, 27, -2), 500, self.c.muted, 1 if self.tall else 2)
            cards.append({"picture": self.keep(f"card.{n}", im), "color": getattr(self.c, card.tone)})
        return {"shape": (w, h), "cards": cards}

    def flow(self) -> dict[str, Any]:
        w, h = (1.12, 0.62) if self.tall else (1.62, 0.6)
        cards = []
        for r in self.versus.rivals:
            im = self.sheet(w, h)
            big, small = first_line(r.name)
            low = self.write(im, big, (40, 92, im.width - 80, 130), range(66 if self.tall else 98, 33, -2), 800, lines=2 if self.tall else 1)
            if small:
                self.pen.text(im, (40, low + 34), small, 44 if self.tall else 58, 500, self.c.muted)
            cards.append({"picture": self.keep(f"small.{r.id}", im), "color": r.color})
        hub = self.sheet(1.64, 1.06)
        self.write(hub, self.show.episode.project, (40, 130, hub.width - 80, 190), range(170, 99, -4), 800, align="center")
        self.write(hub, self.show.episode.brand, (40, 320, hub.width - 80, 80), range(66, 39, -2), 700, self.c.accent, align="center")
        self.keep("hub", hub)
        top = 1.45 + (len(cards) - 1) / 2 * (h + 0.14) + h / 2
        where = (
            {"ask": (0.0, -0.1, 5.2), "model": (0.0, -0.1, 4.98), "hub": (0.0, -0.4, 3.63), "app": (0.0, -0.45, 1.98), "check": (0.0, -0.6, -0.1)}
            if self.tall
            else {"ask": (-3.0, -0.1, top + 0.3), "model": (-3.0, -0.1, top + 0.3), "hub": (0.0, -0.1, 2.34), "app": (3.0, -0.1, 2.5), "check": (0.0, -0.65, 0.42)}
        )
        steps = []
        for n, s in enumerate(self.spec.steps):
            im = self.sheet(2.1, 0.34)
            self.write(im, s.text, (10, 26, im.width - 20, 120), range(84, 43, -2), 800, self.c.accent, align="center")
            steps.append({"picture": self.keep(f"step.{n}", im), "what": s.what, "from": s.at, "at": where[s.what], "size": (2.1, 0.34)})
        return {"shape": (w, h), "cards": cards, "steps": steps}

    def tables(self) -> dict[str, Any]:
        w, h = (1.55, 1.02) if self.tall else (1.78, 1.16)
        if lost := set(self.spec.sheets) - set(self.show.material.papers):
            raise Bad(f"자료에 없는 시트입니다: {', '.join(lost)}")
        return {"shape": (w, h), "sheets": [self.keep(f"sheet.{s}", self.paper(s, self.show.material.papers[s], w, h)) for s in self.spec.sheets]}

    def paper(self, name: str, rows: list[list[str]], w: float, h: float) -> Image.Image:
        """시트 이름과, 실제 파일의 앞부분."""
        im = Image.new("RGBA", (round(w * UNIT), round(h * UNIT)), "#F7F9FD")
        d, tab = ImageDraw.Draw(im), 110
        d.rectangle((0, 0, im.width, tab), fill="#1F6B45")
        self.write(im, name, (36, 24, im.width - 72, 80), range(60, 39, -2), 800, "#FFFFFF")
        line = 62
        shown = rows[: (im.height - tab) // line]
        cols = len(shown[0])
        each = im.width / cols
        for r, row in enumerate(shown):
            y = tab + r * line
            if not r:
                d.rectangle((0, y, im.width, y + line), fill="#DCE8E1")
            for c, s in enumerate(row):
                f = self.pen.font(29, 700 if not r else 500)
                while s and f.getlength(s) > each - 18:
                    s = s[:-1]
                d.text((c * each + 10, y + line / 2), s, font=f, fill="#1B2B24", anchor="lm")
                d.line((c * each, y, c * each, y + line), fill="#C9D3E2", width=2)
            d.line((0, y + line, im.width, y + line), fill="#C9D3E2", width=2)
        return im

    def grader(self) -> dict[str, Any]:
        w, h = (2.75, 0.34) if self.tall else (2.5, 0.38)
        out = []
        for n, s in enumerate(self.spec.items):
            im = self.sheet(w, h)
            mid, r = im.height / 2, 46
            self.pen.put(im, self.pen.disc(r, self.c.good), (44, mid - r))
            ImageDraw.Draw(im).line([(44 + r - 20, mid + 2), (44 + r - 5, mid + 18), (44 + r + 22, mid - 18)], fill=self.c.on_accent, width=11, joint="curve")
            f = next((z for z in range(62, 35, -2) if self.pen.font(z, 700).getlength(s) <= im.width - 200), 0)
            if not f:
                raise Bad(f"확인 항목이 자리보다 깁니다. 줄여 주세요: {s}")
            self.pen.text(im, (164, mid), s, f, 700)
            out.append(self.keep(f"item.{n}", im))
        return {"shape": (w, h), "items": out, **({"sweep": self.spec.sweep} if self.spec.sweep else {})}

    def bars(self) -> dict[str, Any]:
        _, scores = self.versus.metric(self.spec.metric)
        rows, whole = [], max((s.whole for s in scores.values()), default=0)
        wide = 1.27 if self.tall else 1.9
        for r in self.versus.rivals:
            s: Score = scores[r.id]
            name, value = self.sheet(wide, 0.27), self.sheet(wide, 0.46)
            self.write(name, r.name, (6, 20, name.width - 12, 110), range(84, 43, -2), 700, align="center")
            self.write(value, s.text, (6, 24, value.width - 12, 200), range(168, 63, -4), 800, self.c.text if s.value is not None else self.c.muted, align="center")
            rows.append({"value": s.value, "color": r.color, "name": self.keep(f"name.{r.id}", name), "name_size": (wide, 0.27), "text": self.keep(f"value.{r.id}", value), "text_size": (wide, 0.46)})
        same = {s.whole for s in scores.values() if s.value is not None}
        return {"bars": rows, "whole": whole if len(same) == 1 and 0 < whole <= 12 else 0}

    def logo(self) -> dict[str, Any]:
        return {"text": self.show.episode.project}

    def data(self) -> dict[str, Any]:
        """장면이 읽는 값. 화면만 보이는 장면은 따로 줄 것이 없다."""
        made = getattr(self, self.spec.scene, dict)()
        return made | ({"leave": True} if self.spec.leave else {})
