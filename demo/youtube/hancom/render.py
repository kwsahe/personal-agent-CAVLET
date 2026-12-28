# ruff: noqa: E501 (화면 문구와 ffmpeg 옵션은 한 줄로 둔다)
"""촬영한 원본으로 영상을 만든다. 사용법: .venv\\Scripts\\python.exe demo\\youtube\\hancom\\render.py [demo|shorts|portfolio|raw] [촬영 폴더]
여러 영상은 demo,shorts 처럼 쉼표로 잇는다. 가림 확인을 한 번만 한다.

시각, 호출 수, 비용, 배속, 건너뛴 시간은 모두 timeline.py 의 계획과 실행 기록에서 읽는다. 손으로 적은 측정값은 없다.
소리는 넣지 않는다. 사용자가 나중에 자기 목소리를 얹는다.
"""

import re
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import timeline as T
from PIL import Image, ImageDraw
from timeline import Cut, E, Take

FPS, font = E.FPS, E.font
INK, DEEP, PAPER, SOFT, DESK, YELLOW = E.INK, E.DEEP, E.PAPER, E.SOFT, E.DESK, "#f3eb72"
MODEL = "LG K-EXAONE 2.5"


@dataclass(frozen=True)
class Look:
    size: tuple[int, int]
    view: tuple[int, int, int, int]  # 화면을 보일 자리
    zoom: float  # 한글 화면을 이 폭만큼 잘라 채운다. 작을수록 크게 보인다


WIDE = Look((1920, 1080), (0, 84, 1920, 912), 1500)
TALL = Look((1080, 1920), (0, 420, 1080, 1060), 880)
TABLE = (610, 528, 1330, 724)  # 완성된 표가 놓인 자리. 새로 찍으면 다시 확인한다(compare 가 합계를 읽어 본다)
BIG = {
    "ask": "할 일을 말로 적어 줬습니다",
    "calc": "계산기로 예산을 계산합니다",
    "open": "한컴오피스 한글을 엽니다",
    "write": "기획안을 직접 씁니다",
    "table": "진짜 표를 만들어 채웁니다",
    "edit": "인원과 금액을 고칩니다",
    "save": "한글 파일로 저장합니다",
    "done": "작업을 마쳤습니다",
}


def won(micro: str) -> str:
    return "0원" if micro == "$0" else micro


def badge(c: Cut) -> str:
    if c.scene == "wait":
        cut = f", {c.skipped:.0f}초 생략" if c.skipped >= 1 else ""
        return f"기다림 {c.speed}배속{cut}"
    return "실제 속도" if c.speed == 1 else f"{c.speed}배속"


def frame_wide(im: Image.Image, take: Take, c: Cut, t: float) -> None:
    d = ImageDraw.Draw(im)
    f = font(24, 700)
    E.pill(d, 1896, 20, badge(c), f, DESK if c.speed == 1 else YELLOW, INK)
    room = 1896 - 32 - int(f.getlength(badge(c))) - 24 - 60
    head = font(36, 700 if c.scene != "wait" else 400)
    d.text((24, 43), E.fit(c.text, head, room), font=head, fill=PAPER if c.scene != "wait" else SOFT, anchor="lm")
    x = 24
    for s, w, color in (("CAVLET", 800, PAPER), (MODEL, 500, SOFT), ("Windows Native", 500, SOFT)):
        d.text((x, 1038), s, font=font(26, w), fill=color, anchor="lm")
        x += font(26, w).getlength(s) + 32
    x = 1896
    for label, v in zip(("API 비용", "모델 호출", "요청 뒤"), reversed(take.stats(t)), strict=True):
        v = won(v)
        d.text((x, 1038), v, font=font(30, 700), fill=PAPER, anchor="rm")
        x -= font(30, 700).getlength(v) + 10
        d.text((x, 1039), label, font=font(24), fill=SOFT, anchor="rm")
        x -= font(24).getlength(label) + 34


def frame_tall(im: Image.Image, take: Take, c: Cut, t: float) -> None:
    d = ImageDraw.Draw(im)
    d.text((56, 150), "CAVLET", font=font(40, 800), fill=PAPER, anchor="lm")
    d.text((56 + font(40, 800).getlength("CAVLET") + 24, 151), MODEL, font=font(32, 500), fill=SOFT, anchor="lm")
    E.pill(d, 1024, 124, badge(c), font(28, 700), DESK if c.speed == 1 else YELLOW, INK)
    big = font(68, 800)
    for i, s in enumerate(E.wrap(BIG.get(c.part, c.text), big, 960)[:2]):
        d.text((56, 212 + i * 90), s, font=big, fill=PAPER)
    f = font(34, 500)
    d.text((56, 1520), E.fit(c.text, f, 860), font=f, fill=SOFT if c.scene == "wait" else PAPER, anchor="lm")
    x = 56
    for label, v in zip(("요청 뒤", "호출", "비용"), take.stats(t), strict=True):
        d.text((x, 1580), label, font=font(28), fill=SOFT, anchor="lm")
        x += font(28).getlength(label) + 10
        d.text((x, 1579), won(v), font=font(34, 700), fill=PAPER, anchor="lm")
        x += font(34, 700).getlength(won(v)) + 34


def asking(take: Take, t: float, look: Look, cache: dict) -> Image.Image:
    """요청을 적는 장면. 비서 화면은 찍은 그대로이고, 가로 영상은 옆에 요청 전체를 크게 옮겨 적는다."""
    w, h = look.view[2:]
    p = take.ui_at(t)
    if cache.get("p") != p:
        shot = Image.open(p).convert("RGB")
        if look == TALL:
            pic = shot.crop((0, 0, shot.width, round(shot.width * h / w))).resize((w, h), Image.Resampling.LANCZOS)
        else:
            pic = Image.new("RGB", (w, h), DESK)
            side = round(shot.width * h / shot.height)
            pic.paste(shot.resize((side, h), Image.Resampling.LANCZOS), (w - side, 0))
            lines = [s for s in take.goal.split("\n") if s.strip()]
            size = min(40, int((h - 150) / len(lines) / 1.42))
            d = ImageDraw.Draw(pic)
            d.text((56, 34), "사용자의 요청", font=font(30, 700), fill=E.JADE)
            for i, s in enumerate(lines):
                d.text(
                    (56, 92 + i * size * 1.42), E.fit(s, font(size, 500), w - side - 90), font=font(size, 500), fill=INK
                )
        cache |= {"p": p, "pic": pic}
    return cache["pic"]


def render(job: tuple) -> Path:
    """이어진 조각들을 한 파일로. 데스크톱 화면은 잘라 키우기만 한다."""
    folder, stem, cuts, rects, look, out = job
    T.use(folder)
    take = Take(stem)
    x0, y0, w, h = look.view
    desk = None
    enc = E.encoder(out, look.size)
    cache: dict = {}
    n = 0
    for c in cuts:
        for i in range(T.frames(c)):
            t = c.a + i * c.speed / FPS
            im = Image.new("RGB", look.size, DEEP)
            if c.scene == "ask":
                im.paste(asking(take, t, look, cache), (x0, y0))
            else:
                desk = desk or T.Desktop(take, c.a)
                img = desk.at(t)
                box = rects[n]
                if img is not None:
                    view = img.resize((w, h), Image.Resampling.LANCZOS, box=box)
                    # 실제로 누른 자리에만 고리를 두른다. 직전 장면에 멈춰 있는 동안에는 누른 창이 보이지 않으므로 두르지 않는다
                    if (spot := take.clicked(t, 0.3 * c.speed)) and not desk.arriving(t):
                        k = w / (box[2] - box[0])
                        cx, cy, r = (spot[0] - box[0]) * k, (spot[1] - box[1]) * k, 34
                        ImageDraw.Draw(view).ellipse((cx - r, cy - r, cx + r, cy + r), outline="#d6361f", width=6)
                    im.paste(view, (x0, y0))
            (frame_tall if look == TALL else frame_wide)(im, take, c, t)
            enc.stdin.write(im.tobytes())
            n += 1
    if desk:
        desk.p.kill()
    enc.stdin.close()
    if enc.wait():
        raise SystemExit(f"{out.name}을(를) 만들지 못했습니다.")
    return out


def split(folder: Path, stem: str, cuts: list[Cut], look: Look, where: Path, size: int = 900) -> list[tuple]:
    """나란히 만들 수 있게 나눈다. 확대 자리는 나누기 전에 통째로 정해 이음매에서 튀지 않는다."""
    T.use(folder)
    take = Take(stem)
    desk = T.Desktop(take, cuts[0].a)
    desk.p.kill()
    rects = T.path(take, cuts, look.view[2:], look.zoom, desk.arriving)
    jobs, at, group, start = [], 0, [], 0
    for c in cuts:
        if group and at - start + T.frames(c) > size:
            jobs.append((group, rects[start:at]))
            group, start = [], at
        group.append(c)
        at += T.frames(c)
    jobs.append((group, rects[start:at]))
    tag = f"{where.stem}_{stem}_{cuts[0].scene}"
    return [(folder, stem, g, r, look, where.parent / "parts" / f"{tag}_{i:02}.mp4") for i, (g, r) in enumerate(jobs)]


# ── 글로만 된 화면 ─────────────────────────────────────────────


def card(look: Look, head: str, lines: list[tuple[str, int, str]]) -> Image.Image:
    """제목과 줄들. 줄은 (글, 크기, 색)."""
    im = Image.new("RGB", look.size, DEEP)
    d = ImageDraw.Draw(im)
    tall = look == TALL
    x, room = (72, 880) if tall else (160, 1600)
    big = font(76 if tall else 84, 800)
    rows = [(s, big, PAPER, 1.3) for s in E.wrap(head, big, room)]
    rows += [("", font(30), PAPER, 1.0)]
    for s, size, color in lines:
        rows += [(part, font(size, 500), color, 1.55) for part in E.wrap(s, font(size, 500), room)]
    y = max(150, ((1500 if tall else look.size[1]) - sum(f.size * k for _, f, _, k in rows)) / 2)
    for s, f, color, k in rows:
        d.text((x, y), s, font=f, fill=color)
        y += f.size * k
    return im


def intro(look: Look) -> Image.Image:
    size = 40 if look == TALL else 38
    return card(
        look,
        "LG 국산 AI에게\n한글 기획서를\n맡겨 봤습니다"
        if look == TALL
        else "LG 국산 AI에게\n한글 기획서를 맡겨 봤습니다",
        [
            ("생각은 LG AI연구원의 K-EXAONE 2.5가 합니다.", size, SOFT),
            ("마우스와 키보드는 직접 만든 비서 CAVLET이 그 지시대로 움직입니다.", size, SOFT),
            ("누르는 순서와 문서 내용은 미리 정해 주지 않았습니다.", size, SOFT),
        ],
    )


def result(look: Look, takes: list[Take]) -> Image.Image:
    names = {"K1": "기획안 작성", "K2": "인원 변경과 수정본", "K4": "다시 열어 확인"}
    lines, cost, n = [], 0.0, 0
    for t in takes:
        spent, calls, money = t.stats(t.end + 1)
        lines.append((f"{names.get(t.key, t.key)}  {spent}, 모델 호출 {calls}", 44 if look == WIDE else 42, PAPER))
        cost += float(money[1:])
        n += len(t.calls)
    again = [
        (names.get(k, k), n, lost) for k, (n, lost) in T.retakes(E.RAW, {t.key: t.stem for t in takes}).items() if n > 1
    ]
    shot = ", ".join(f"‘{name}’은 {n}번째" for name, n, _ in again)
    lost = sum(x for *_, x in again)
    free = {c["provider"] for t in takes for c in t.log["calls"]} == {"exaone"} and not cost
    lines.append(
        (f"모두 {n}번 불렀고 API 비용은 {'0원' if free else f'${cost:g}'}입니다.", 44 if look == WIDE else 42, YELLOW)
    )
    small = 28 if look == WIDE else 30
    lines += [
        ("", 20, SOFT),
        ("걸린 시간에는 서버를 기다린 시간이 들어 있습니다. 영상에서는 빠르게 돌리거나 건너뛰고 그때마다 적었습니다.", small, SOFT),
        *([(f"{shot} 촬영입니다. {f'앞서 {lost}번은 끝내지 못했습니다.' if lost else '앞 촬영도 끝까지 마쳤지만 화면에 다른 창이 비쳐 다시 찍었습니다.'}", small, SOFT)] if again else []),
        ("한글이 켜지는 동안과 탐색기·저장 창의 폴더 목록은 개인정보라 가렸습니다.", small, SOFT),
        ("사용한 기술: UI Automation, SendInput(마우스·키보드), 단축키, 한글 공식 자동화(읽기와 글 고르기).", small, SOFT),
        ("개인이 만든 비상업 실험이며 LG AI연구원과 한글과컴퓨터의 공식 영상이 아닙니다.", small, SOFT),
    ]  # fmt: skip
    return card(look, "실제로 걸린 시간과 비용", lines)


def compare(look: Look, takes: list[Take]) -> Image.Image | None:
    """처음 만든 표와 고친 표. 찍힌 화면을 멈춰 표 자리만 크게 보인다. 채점한 합계가 그 그림에서 읽히지 않으면 만들지 않는다."""
    marks = E.RAW / "grade.json"
    edits = [b for t in takes if t.key == "K2" for _, b, scene, _ in t.acts() if scene == "edit"]
    if not edits or not marks.exists():
        return None
    rows = T.json.loads(marks.read_text("utf-8"))
    pics, sums = [], []
    for t, at, name in ((takes[0], takes[0].end - 2, "원본"), (takes[1], edits[-1] + 1, "수정본")):
        desk = T.Desktop(t, at)
        pics.append(desk.at(at).crop(TABLE))
        desk.p.kill()
        sums.append(re.sub(r"\D", "", next(seen for what, _, seen in rows[name] if what == "표: 합계").split()[-1]))
    with tempfile.TemporaryDirectory() as tmp:
        for i, p in enumerate(pics):
            p.resize((p.width * 3, p.height * 3), Image.Resampling.LANCZOS).save(Path(tmp) / f"{i}.jpg", quality=95)
        read = T.read_text(Path(tmp))
    for i, want in enumerate(sums):
        if want not in re.sub(r"[\s,.]", "", read[f"{i}.jpg"]):
            raise SystemExit("멈춘 화면에서 표의 합계를 읽지 못했습니다. 표가 있는 자리(TABLE)를 확인해 주세요.")
    im, tall = Image.new("RGB", look.size, DEEP), look == TALL
    d, wide = ImageDraw.Draw(im), 960 if tall else 1330
    high = round(wide * pics[0].height / pics[0].width)
    x, y, step = (look.size[0] - wide) // 2, 330 if tall else 160, high + (150 if tall else 74)
    d.text((x, y - (170 if tall else 110)), "처음 만든 표와 고친 표", font=font(76 if tall else 60, 800), fill=PAPER)
    for i, (p, s) in enumerate(zip(pics, ("30명일 때", "50명으로 바뀐 뒤"), strict=True)):
        d.text((x, y + i * step), s, font=font(40 if tall else 34, 700), fill=YELLOW if i else SOFT)
        im.paste(p.resize((wide, high), Image.Resampling.LANCZOS), (x, y + i * step + (64 if tall else 52)))
    d.text(
        (x, y + 2 * step + (20 if tall else 4)),
        "찍힌 화면을 멈춰 크게 보인 것입니다.",
        font=font(30 if tall else 26),
        fill=SOFT,
    )
    return im


# ── 영상별 구성 ────────────────────────────────────────────────

# 장면마다 바라는 초. 실제 길이에 맞춰 배속이 정해진다
WANT = {
    "demo": {
        "K1": {"ask": 14, "calc": 24, "open": 7, "write": 75, "table": 60, "edit": 12, "save": 12, "done": 2.5},
        "K2": {"ask": 9, "calc": 16, "open": 7, "write": 30, "table": 20, "edit": 45, "save": 12, "done": 2.5},
        "K4": {"ask": 0, "calc": 5, "open": 6, "write": 4, "table": 4, "edit": 4, "save": 4, "done": 3.8},
    },
    "portfolio": {
        "K1": {"ask": 5, "calc": 5, "open": 3, "write": 13, "table": 14, "edit": 4, "save": 5, "done": 1},
        "K2": {"ask": 3, "calc": 0, "open": 2, "write": 4, "table": 4, "edit": 8, "save": 4, "done": 1.5},
    },
    "shorts": {
        "K1": {"ask": 4.5, "calc": 4, "open": 3, "write": 17, "table": 14, "edit": 0, "save": 4.5, "done": 0.6},
        "K2": {"ask": 0, "calc": 0, "open": 0, "write": 0, "table": 0, "edit": 5, "save": 2, "done": 1},
    },
}
CAP = {"demo": 8, "portfolio": 12, "shorts": 12}
THINK = {"demo": 1.8, "portfolio": 0.4, "shorts": 0.25}
CARDS = {"demo": (7, 9, 6), "portfolio": (4, 7, 4), "shorts": (3, 4.5, 3)}  # 소개, 결과, 표 비교
NAME = {"demo": ("edited", "Demo"), "portfolio": ("portfolio", "Portfolio"), "shorts": ("shorts", "Shorts")}


def hook(take: Take, seconds: float, text: str) -> list[Cut]:
    """맨 앞의 짧은 장면. 표를 채우는 순간을 실제 속도로 보인다. 뒤에 나올 장면을 먼저 보이는 것이다."""
    best = max((a for a in take.acts() if a[2] == "table"), key=lambda a: a[1] - a[0], default=None)
    if not best:
        return []
    a = take.burst(*best[:2]) or (best[0] + best[1]) / 2
    return [Cut(take.stem, a, min(a + seconds, best[1]), 1, "hook", text, part="table")]


def compose(what: str, folder: Path) -> list[tuple[str, object]]:
    """[(종류, 내용)]. 종류는 cuts(조각들)나 card(그림과 초)."""
    T.use(folder)
    takes = [Take(s) for s in T.stems(folder)]
    want = {k: v for k, v in WANT[what].items()}
    look = TALL if what == "shorts" else WIDE
    first = takes[0]
    out: list[tuple[str, object]] = []
    if what != "portfolio" and (
        h := hook(first, 3 if what == "shorts" else 7, "지금 이 표를 채우는 것은 사람이 아니라 AI입니다")
    ):
        out.append(("cuts", h))
    out.append(("card", (intro(look), CARDS[what][0], "intro")))
    for t in takes:
        if t.key in want:
            out.append(("cuts", T.plan(t, want[t.key], CAP[what], THINK[what])))
    if both := compare(look, takes):
        out.append(("card", (both, CARDS[what][2], "compare")))
    out.append(("card", (result(look, takes), CARDS[what][1], "result")))
    return out


def make(what: str, folder: Path) -> Path:
    sub, title = NAME[what]
    where = T.OUT / sub / folder.name / f"CAVLET_EXAONE_HWP_{title}.mp4"
    if where.exists():
        raise SystemExit(f"이미 만든 영상이 있어 덮어쓰지 않습니다: {where}")
    (where.parent / "parts").mkdir(parents=True, exist_ok=True)
    look = TALL if what == "shorts" else WIDE
    jobs, order, plan, at = [], [], [], 0.0
    for i, (kind, body) in enumerate(compose(what, folder)):
        if kind == "card":
            im, sec, name = body
            order.append(E.still(im, sec, where.parent / "parts" / f"{where.stem}_{i}_{name}.mp4"))
            plan.append({"at": at, "seconds": sec, "scene": name})
            at += round(sec * FPS) / FPS
            continue
        some = split(folder, body[0].stem, body, look, where)
        jobs += some
        order += [j[-1] for j in some]
        for c in body:
            plan.append({"at": at, "seconds": T.frames(c) / FPS, **T.asdict(c)})
            at += T.frames(c) / FPS
    todo = [j for j in jobs if not j[-1].exists()]  # 끊겼다가 다시 하면 끝난 조각은 다시 만들지 않는다
    with ProcessPoolExecutor(4) as pool:
        list(pool.map(render_safely, todo))
    E.join(order, where)
    where.with_suffix(".json").write_text(T.json.dumps(plan, ensure_ascii=False, indent=1), "utf-8")
    print(f"{where}: {at:.1f}초")
    return where


def render_safely(job: tuple) -> Path:
    """다 만든 뒤에만 제 이름을 준다. 도중에 끊긴 조각이 다 만든 것처럼 남지 않는다."""
    out: Path = job[-1]
    half = out.with_name(f"half_{out.name}")
    render((*job[:-1], half))
    return half.replace(out)


def raw(folder: Path) -> Path:
    """편집하지 않은 원본을 이어 재생하기 쉬운 형식으로 바꾼다. 가리지 않은 화면이라 남에게 주지 않는다."""
    where = folder / "CAVLET_EXAONE_HWP_Raw.mp4"
    if where.exists():
        raise SystemExit(f"이미 만든 영상이 있어 덮어쓰지 않습니다: {where}")
    parts = []
    for s in T.stems(folder):
        out = folder / "parts" / f"{s}.mp4"
        out.parent.mkdir(exist_ok=True)
        if not out.exists():
            half = out.with_name(f"half_{out.name}")
            enc = "-c:v libx264 -preset fast -crf 16 -pix_fmt yuv420p -r 30".split()
            subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-i", str(folder / f"{s}_desktop.mkv"), *enc, str(half)], check=True
            )
            half.replace(out)
        parts.append(out)
    E.join(parts, where)
    return where


def covered(job: tuple[Path, str]) -> str:
    T.use(job[0])
    return T.C.check(job[1], lambda take, size: T.Desktop(take, take.start, size))


def main(argv: list[str]) -> None:
    what = argv[0] if argv else "demo"
    folder = Path(argv[1]).resolve() if len(argv) > 1 else T.newest()
    print("촬영:", folder.name)
    if what == "raw":
        print(raw(folder))
        return
    T.use(folder)
    with ProcessPoolExecutor(4) as pool:  # 가릴 곳이 한 프레임이라도 비치면 여기서 멈춘다
        print(*pool.map(covered, [(folder, s) for s in T.stems(folder)]), sep="\n", flush=True)
    for one in what.split(","):
        make(one, folder)


if __name__ == "__main__":
    main(sys.argv[1:])
