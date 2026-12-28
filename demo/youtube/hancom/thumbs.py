# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""썸네일에 쓸 실제 프레임 다섯 장과 1280×720 시안 두 장. 사용법: .venv\\Scripts\\python.exe demo\\youtube\\hancom\\thumbs.py [촬영 폴더]

장면은 실행 기록의 시각에서 고르고, 그림은 가림을 거친 녹화 프레임을 잘라 키우기만 한다. 화면에 없던 것을 그려 넣지 않는다.
"""

import sys
from pathlib import Path

import timeline as T
from PIL import Image, ImageDraw
from timeline import E, Take

SIZE = (1280, 720)
INK, PAPER, YELLOW = E.INK, E.PAPER, "#f3eb72"
PAGE = (540, 860)  # 한글 창에서 본문이 놓이는 가로 자리(왼쪽, 폭). 촬영 때 창 크기를 늘 같게 둔다


def shot(take: Take, t: float) -> Image.Image:
    desk = T.Desktop(take, t)
    im = desk.at(t)
    desk.p.kill()
    if im is None:
        raise SystemExit(f"{take.stem}: 프레임을 읽지 못했습니다.")
    return im


def moments(take: Take) -> dict[str, float]:
    acts = take.acts()
    a = {k: [(x, y) for x, y, scene, _ in acts if scene == k] for k in ("open", "write", "table", "save")}
    part = lambda k, i, f: a[k][i][0] + (a[k][i][1] - a[k][i][0]) * f  # noqa: E731
    return {
        "1_한글_실행": a["open"][0][1] + 0.8,
        "2_본문_작성": part("write", 0, 0.96),
        "3_예산_표_작성": part("table", -1, 0.92),
        "4_HWPX_저장": part("save", -1, 0.65),
        "5_완성된_문서": take.end - 8,
    }


def draft(im: Image.Image, top: int, words: tuple[str, str]) -> Image.Image:
    """위에는 글, 아래에는 실제 문서. top 은 문서를 자를 위쪽 자리."""
    out = Image.new("RGB", SIZE, INK)
    x, w = PAGE
    h = round(430 * w / SIZE[0])
    out.paste(im.crop((x, top, x + w, top + h)).resize((SIZE[0], 430), Image.Resampling.LANCZOS), (0, SIZE[1] - 430))
    d = ImageDraw.Draw(out)
    d.text((56, 26), words[0], font=E.font(98, 800), fill=PAPER)
    d.text((56, 146), words[1], font=E.font(98, 800), fill=YELLOW)
    return out


def main(argv: list[str]) -> None:
    folder = Path(argv[0]).resolve() if argv else T.newest()
    where = T.OUT / "screenshots" / folder.name
    if where.exists():
        raise SystemExit(f"이미 만든 그림이 있어 덮어쓰지 않습니다: {where}")
    T.use(folder)
    take = next(t for t in map(Take, T.stems(folder)) if t.key == "K1")
    where.mkdir(parents=True)
    got = {name: shot(take, t) for name, t in moments(take).items()}
    for name, im in got.items():
        im.save(where / f"{name}.png")
    draft(got["5_완성된_문서"], 500, ("LG 국산 AI에게", "한글을 맡겨 봤다")).save(where / "썸네일_시안_1_표.png")
    draft(got["2_본문_작성"], 420, ("이 기획서,", "AI가 한글로 썼다")).save(where / "썸네일_시안_2_본문.png")
    print(where)


if __name__ == "__main__":
    main(sys.argv[1:])
