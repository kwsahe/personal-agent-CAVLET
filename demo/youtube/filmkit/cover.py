# ruff: noqa: E501 (안내 문구는 한 줄로 둔다)
"""썸네일. 실제 녹화에서 꺼낸 화면 위에 큰 글자를 얹는다. 작은 화면에서도 읽히게 글은 세 줄, 화면은 둘까지만 쓴다.

python demo/youtube/filmkit/cover.py excel_ai_battle_v2
"""

import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from filmkit.pen import Pen, biggest  # noqa: E402
from filmkit.record import Rival  # noqa: E402
from filmkit.settings import Bad, Cover, CoverPane, Show, fill  # noqa: E402

SIZE, EDGE = (1280, 720), 36


def seen(show: Show, p: CoverPane, size: tuple[int, int]) -> Image.Image:
    """가린 녹화의 한 장면을 칸의 비율로 잘라 낸다."""
    if p.take not in show.material.takes:
        raise Bad(f"covers: 없는 촬영입니다: {p.take} (있는 것: {', '.join(show.material.takes)})")
    rec = show.material.takes[p.take]
    src = rec.open(rec.asked + p.at)
    try:
        im = src.at(rec.asked + p.at)
    finally:
        src.close()
    if im is None:
        raise Bad(f"covers: {p.take} 의 {p.at:g}초 화면을 읽지 못했습니다.")
    (x, y, w, h), (tw, th) = p.box, size
    if w * th > h * tw:  # 넓으면 좌우를, 높으면 아래를 덜 쓴다
        x, w = x + (w - h * tw // th) // 2, h * tw // th
    else:
        h = w * th // tw
    if x < 0 or y < 0 or x + w > im.width or y + h > im.height:
        raise Bad(f"covers: {p.take} 에서 자를 자리가 화면({im.width}×{im.height})을 벗어납니다.")
    return im.convert("RGB").crop((x, y, x + w, y + h)).resize(size, Image.Resampling.LANCZOS)


def cover(show: Show, c: Cover) -> Image.Image:
    look = next(iter(show.layouts.values())).model_copy(update={"size": SIZE})
    pen = Pen(show.theme, look)
    im = pen.background()
    w, h = SIZE
    if c.place == "top":
        words, area = (EDGE + 8, 26, w - 2 * EDGE - 16, 290), (EDGE, 340, w - 2 * EDGE, h - 340 - EDGE)
    else:
        words, area = (EDGE + 8, 60, 720, h - 120), (792, EDGE, w - 792 - EDGE, h - 2 * EDGE)
    line = words[3] // len(c.words)

    def fit(size: int) -> list[Image.Image]:
        rows = [pen.rich(s, words[2], size, 900, 1, boxed=False, gap=1.16) for s in c.words]
        if size * 1.2 > line:
            raise Bad(f"썸네일의 문구가 자리보다 깁니다: {' / '.join(c.words)}")
        return rows

    rows = biggest(range(150, 79, -2), fit)
    line = min(line, round(rows[0].height * 0.92))  # 줄이 셋이어도 한 덩어리로 읽히게 붙인다
    top = words[1] + (words[3] - line * len(rows)) / 2
    for n, lay in enumerate(rows):
        pen.put(im, lay, (words[0] - lay.info["edge"], top + n * line + (line - lay.height) / 2))
    gap, many = 24, len(c.panes)
    wide = (area[2] - gap * (many - 1)) // many
    for n, p in enumerate(c.panes):
        x, y = area[0] + n * (wide + gap), area[1]
        inner = (wide - 12, area[3] - 12)
        pen.put(im, pen.shape(wide, area[3], 22, pen.c.accent if many == 1 else show_color(show, p.take, pen.c.line)), (x, y))
        mask = pen.shape(*inner, 16, "#ffffff").getchannel("A")
        im.paste(seen(show, p, inner), (x + 6, y + 6), mask)
        if p.name:
            pen.chip(im, x + 22, y + area[3] - 52, called(show, p.take), 40, "#ffffff", pen.c.background, 800)
    if many == 2:
        r, mid = 58, (w // 2, area[1] + area[3] // 2)
        pen.put(im, pen.disc(r, pen.c.accent, pen.c.background, 8), (mid[0] - r, mid[1] - r))
        pen.text(im, mid, "VS", 48, 900, pen.c.on_accent, "mm")
    return im


def rival(show: Show, take: str) -> Rival | None:
    v = show.material.versus
    return next((r for r in v.rivals if take.startswith(f"{r.id}.")), None) if v else None


def show_color(show: Show, take: str, other: str) -> str:
    r = rival(show, take)
    return r.color if r else other


def called(show: Show, take: str) -> str:
    r = rival(show, take)
    return r.name if r else show.episode.model


def save(show: Show) -> None:
    where = show.out / "final"
    where.mkdir(parents=True, exist_ok=True)
    for c in fill(show.episode.covers, show.material.fields):
        cover(show, c).save(where / f"{c.file}.png")
        print("썸네일:", where / f"{c.file}.png", flush=True)


if __name__ == "__main__":
    try:
        save(Show(sys.argv[1]))
    except Bad as e:
        sys.exit(str(e))
