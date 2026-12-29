# ruff: noqa: E501 (좌표 계산은 한 줄로 둔다)
"""글자, 상자, 화살표를 그리는 붓. 색과 글꼴은 테마에서, 자리는 레이아웃에서 온다."""

import os
import re
from collections.abc import Callable, Iterable
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

from .settings import Bad, Layout, TextBox, Theme

FOLDERS = (
    Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Windows/Fonts",
)
SMOOTH = 3  # 도형은 이만큼 크게 그려 줄인다. 가장자리가 매끈해진다


def ease(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def rgb(c: str) -> tuple[int, int, int]:
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def mix(a: str, b: str, k: float) -> str:
    return "#" + "".join(f"{round(x + (y - x) * k):02x}" for x, y in zip(rgb(a), rgb(b), strict=True))


def fade(layer: Image.Image, a: float) -> Image.Image:
    if a >= 1:
        return layer
    out = layer.copy()
    out.putalpha(layer.getchannel("A").point(lambda v: round(v * max(0.0, a))))
    return out


@lru_cache(maxsize=8)
def _found(faces: tuple[tuple[str, str | None], ...]) -> tuple[Path, Path | None]:
    for regular, bold in faces:
        for folder in FOLDERS:
            if (folder / regular).exists():
                return folder / regular, folder / bold if bold and (folder / bold).exists() else None
    raise Bad(f"한글 글꼴이 없습니다. 테마의 fonts 가운데 하나를 설치해 주세요: {', '.join(r for r, _ in faces)}")


@lru_cache(maxsize=256)
def _font(faces: tuple[tuple[str, str | None], ...], size: int, weight: int) -> ImageFont.FreeTypeFont:
    regular, bold = _found(faces)
    f = ImageFont.truetype(str(bold if bold and weight >= 600 else regular), size)
    if not bold:
        try:
            f.set_variation_by_axes([weight])
        except OSError:
            pass  # 굵기를 바꿀 수 없는 글꼴이다. 한 가지 굵기로 쓴다
    return f


def biggest[T](sizes: Iterable[int], make: Callable[[int], T]) -> T:
    """큰 글자부터 해 보고 자리에 들어가는 첫 크기를 쓴다. 가장 작은 크기로도 넘치면 알린다."""
    wrong: Bad | None = None
    for size in sizes:
        try:
            return make(size)
        except Bad as e:
            wrong = e
    raise wrong or Bad("글자 크기가 없습니다.")


def fold(s: str, f: ImageFont.FreeTypeFont, room: float) -> list[str]:
    """어절에서만 줄을 나눈다. 붙임 빈칸(\\u00a0)은 나누지 않는다."""
    out = []
    for part in s.split("\n"):
        line = ""
        for w in part.split(" "):
            longer = f"{line} {w}" if line else w
            if line and f.getlength(longer) > room:
                out.append(line)
                longer = w
            line = longer
        out.append(line)
    return out


class Pen:
    def __init__(self, theme: Theme, layout: Layout) -> None:
        self.theme, self.layout, self.c = theme, layout, theme.colors
        self.faces = tuple((f.regular, f.bold) for f in theme.fonts)
        self.k = layout.scale
        self.shapes: dict[tuple, Image.Image] = {}

    def font(self, size: float, weight: int = 500) -> ImageFont.FreeTypeFont:
        return _font(self.faces, round(size * self.k), weight)

    # ── 바탕과 도형 ──

    def background(self) -> Image.Image:
        """남색 바탕, 위쪽의 은은한 빛, 흰 격자."""
        w, h = self.layout.size
        small = Image.new("L", (64, 64))
        px = small.load()
        for y in range(64):
            for x in range(64):
                d = ((x / 63 - 0.5) ** 2 / 0.42 + (y / 63 - 0.12) ** 2 / 0.30) ** 0.5
                px[x, y] = round(max(0.0, 1 - d) * 150)
        im = Image.composite(Image.new("RGB", (w, h), self.c.glow), Image.new("RGB", (w, h), self.c.background), small.resize((w, h), Image.Resampling.BICUBIC))  # fmt: skip
        g = self.theme.grid
        lines = Image.new("L", (w, h))
        d = ImageDraw.Draw(lines)
        ink = round(255 * g.opacity)
        for x in range(w // 2 % g.step, w, g.step):
            d.rectangle((x, 0, x + g.width - 1, h), fill=ink)
        for y in range(h // 2 % g.step, h, g.step):
            d.rectangle((0, y, w, y + g.width - 1), fill=ink)
        im.paste(Image.new("RGB", (w, h), "#ffffff"), (0, 0), lines)
        return im

    def shape(self, w: int, h: int, r: int, fill: str = "", line: str = "", width: int = 0, alpha: float = 1) -> Image.Image:  # fmt: skip
        """모서리가 둥근 상자."""
        key = (w, h, r, fill, line, width, alpha)
        if key not in self.shapes:
            s = SMOOTH
            im = Image.new("RGBA", (w * s, h * s))
            box = (0, 0, w * s - 1, h * s - 1)  # Pillow 는 테두리를 상자 안쪽으로 그린다
            inner = (*rgb(fill), round(255 * alpha)) if fill else None
            edge = (*rgb(line), 255) if line and width else None
            ImageDraw.Draw(im).rounded_rectangle(box, r * s, fill=inner, outline=edge, width=width * s if edge else 0)
            self.shapes[key] = im.resize((w, h), Image.Resampling.LANCZOS)
        return self.shapes[key]

    def mark(
        self, im: Image.Image, box: tuple[int, int, int, int], strong: float, line: str, width: int, color: str = ""
    ) -> None:
        """형광펜. 곱해서 칠하므로 밑의 글자가 흐려지지 않는다. 테두리는 칸의 바깥에 둔다."""
        x, y, w, h = box
        x0, y0, x1, y1 = max(0, x), max(0, y), min(im.width, x + w), min(im.height, y + h)
        if x1 <= x0 or y1 <= y0:
            return
        under = im.crop((x0, y0, x1, y1))
        im.paste(
            ImageChops.multiply(under, Image.new("RGB", under.size, mix("#ffffff", color or self.c.accent, strong))),
            (x0, y0),
        )
        self.put(
            im, self.shape(w + 2 * width, h + 2 * width, width + 3, line=line, width=width), (x - width, y - width)
        )

    def disc(self, r: int, fill: str = "", line: str = "", width: int = 0, alpha: float = 1) -> Image.Image:
        return self.shape(r * 2, r * 2, r, fill, line, width, alpha)

    @staticmethod
    def put(im: Image.Image, patch: Image.Image, xy: tuple[float, float], alpha: float = 1) -> None:
        patch = fade(patch, alpha)
        im.paste(patch, (round(xy[0]), round(xy[1])), patch)

    def arrow(self, im: Image.Image, points: list[tuple[float, float]], color: str, width: int, grown: float = 1, head: bool = True) -> None:  # fmt: skip
        """꺾인 화살표. grown 은 얼마나 자랐는지(0~1)."""
        if grown <= 0:
            return
        long = [abs(b[0] - a[0]) + abs(b[1] - a[1]) for a, b in zip(points, points[1:], strict=False)]
        left, drawn = sum(long) * grown, [points[0]]
        for a, b, n in zip(points, points[1:], long, strict=False):
            if left <= 0:
                break
            f = min(1.0, left / n) if n else 1.0
            drawn.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
            left -= n
        pad = width * 4
        x0, y0 = min(p[0] for p in drawn) - pad, min(p[1] for p in drawn) - pad
        x1, y1 = max(p[0] for p in drawn) + pad, max(p[1] for p in drawn) + pad
        s = SMOOTH
        lay = Image.new("RGBA", (round(x1 - x0) * s, round(y1 - y0) * s))
        d = ImageDraw.Draw(lay)
        at = [((x - x0) * s, (y - y0) * s) for x, y in drawn]
        (ax, ay), (bx, by) = at[-2], at[-1]
        n = max(1e-6, ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5)
        ux, uy, tip = (bx - ax) / n, (by - ay) / n, width * 3.2 * s
        if head:
            at[-1] = (bx - ux * tip * 0.7, by - uy * tip * 0.7)
        d.line(at, fill=rgb(color), width=width * s, joint="curve")
        if head:
            base = (bx - ux * tip, by - uy * tip)
            d.polygon([(bx, by), (base[0] - uy * tip * 0.62, base[1] + ux * tip * 0.62), (base[0] + uy * tip * 0.62, base[1] - ux * tip * 0.62)], fill=rgb(color))  # fmt: skip
        lay = lay.resize((round(x1 - x0), round(y1 - y0)), Image.Resampling.LANCZOS)
        im.paste(lay, (round(x0), round(y0)), lay)

    # ── 글 ──

    def text(self, im: Image.Image, xy: tuple[float, float], s: str, size: float, weight: int = 500, color: str = "", anchor: str = "lm", room: float = 0) -> float:  # fmt: skip
        """한 줄. room 보다 길면 자르지 않고 알린다. 문장을 줄이는 것이 먼저다."""
        f = self.font(size, weight)
        w = f.getlength(s)
        if room and w > room + 1:
            raise Bad(f"문구가 자리보다 {w - room:.0f}픽셀 깁니다. 줄여 주세요: {s}")
        ImageDraw.Draw(im).text(xy, s, font=f, fill=color or self.c.text, anchor=anchor)
        return w

    def rows(self, s: str, size: float, weight: int, room: float, most: int, pad: float = 0) -> list[list[tuple[str, bool]]]:  # fmt: skip
        """실제 글자 폭으로 어절마다 줄을 나눈다. [[ ]] 안은 한 덩어리로 묶고, 줄 길이는 고르게 맞춘다."""
        f, room = self.font(size, weight), room - 2 * pad * ("[[" in s)
        bits = [x for x in re.split(r"(\[\[.*?\]\])", s) if x]
        flat, strong = "", []
        for x in bits:
            hot = x.startswith("[[") and x.endswith("]]")
            x = x[2:-2].replace(" ", "\u00a0") if hot else x
            flat, strong = flat + x, strong + [hot] * len(x)
        words = re.split(r"[ \n]", flat)
        if long := next((w for w in words if f.getlength(w) > room), None):
            raise Bad(f"한 낱말이 한 줄보다 깁니다. 줄여 주세요: {long}")
        lines = fold(flat, f, room)
        if len(lines) > most:
            raise Bad(f"문구가 {most}줄을 넘습니다. 줄여 주세요: {s}")
        low, high = room * 0.4, room  # 줄 수를 지키는 가장 좁은 폭. 마지막 줄에 한 어절만 남지 않는다
        for _ in range(8):
            mid = (low + high) / 2
            ok = max(map(f.getlength, words)) <= mid and len(fold(flat, f, mid)) == len(lines)
            low, high = (low, mid) if ok else (mid, high)
        out, at = [], 0
        for line in fold(flat, f, high):
            at = flat.index(line, at)
            row: list[tuple[str, bool]] = []
            for ch, hot in zip(line, strong[at : at + len(line)], strict=True):
                if row and row[-1][1] == hot:
                    row[-1] = (row[-1][0] + ch, hot)
                else:
                    row.append((ch, hot))
            out.append(row)
            at += len(line)
        return out

    def rich(self, s: str, room: int, size: float, weight: int, most: int, align: str = "left", boxed: bool = True, color: str = "", gap: float = 1.3) -> Image.Image:  # fmt: skip
        """강조가 든 여러 줄. boxed 면 노란 상자에 짙은 글자로, 아니면 노란 글자로 강조한다."""
        f = self.font(size, weight)
        size = f.size
        pad = size * 0.14 if boxed else 0
        rows = self.rows(s, size / self.k, weight, room, most, pad)
        step, edge = round(size * gap), round(size * 0.3)
        lay = Image.new("RGBA", (room + 2 * edge, step * len(rows) + 2 * edge))
        d = ImageDraw.Draw(lay)
        for i, row in enumerate(rows):
            wide = sum(f.getlength(t) + 2 * pad * hot for t, hot in row)
            x = edge + ((room - wide) / 2 if align == "center" else 0)
            base = edge + i * step + round(size * 0.98)
            for t, hot in row:
                w = f.getlength(t)
                if hot and boxed:
                    box = self.shape(round(w + 2 * pad), round(size * 1.18), round(size * 0.14), self.c.accent)
                    lay.paste(box, (round(x), round(base - size * 0.94)), box)
                    x += pad
                d.text((x, base), t, font=f, fill=(self.c.on_accent if boxed else self.c.accent) if hot else color or self.c.text, anchor="ls")  # fmt: skip
                x += w + pad * hot
        lay.info["edge"] = edge
        return lay

    def words(self, s: str, t: TextBox, boxed: bool) -> tuple[Image.Image, tuple[int, int]]:
        """레이아웃의 자리에 놓을 글. 줄 수가 적으면 자리의 가운데 높이에 둔다."""
        x, y, w, h = t.box
        lay = self.rich(s, w, t.size, t.weight, t.lines, t.align, boxed)
        e = lay.info["edge"]
        if lay.height - 2 * e > h + 6:
            raise Bad(f"문구의 높이({lay.height - 2 * e})가 자리({h})를 넘습니다: {s}")
        return lay, (x - e, round(y - e + (h - (lay.height - 2 * e)) / 2))

    def chip(self, im: Image.Image, x: float, y: float, s: str, size: float, fg: str, bg: str, weight: int = 700, right: bool = False, alpha: float = 1) -> int:  # fmt: skip
        """둥근 이름표. x 는 왼쪽 끝(right 면 오른쪽 끝), y 는 가운데 높이. 폭을 돌려준다."""
        f = self.font(size, weight)
        w, h = round(f.getlength(s) + f.size * 1.0), round(f.size * 1.62)
        x = x - w if right else x
        self.put(im, self.shape(w, h, round(h * 0.28), bg, alpha=alpha), (x, y - h / 2))
        ImageDraw.Draw(im).text((x + w / 2, y), s, font=f, fill=fg, anchor="mm")
        return w
