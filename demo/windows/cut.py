# ruff: noqa: E501 (화면 문구는 한 줄로 둔다)
"""film.py 가 찍은 것으로 시연 영상을 만든다. 사용법: .venv\\Scripts\\python.exe demo\\windows\\cut.py [demo|shorts|gif]

만드는 방법과 디자인은 demo/exaone/edit.py 를 그대로 쓴다. 시각, 호출 수, 비용, 자막은 모두 실행 기록에서 읽는다.
여기서는 문구를 바꾸고, 개인 폴더 이름이 보일 수 있는 자리를 가린다.
"""

import json
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "exaone"))
import edit as E  # noqa: E402, N812

VEIL = (43, 48, 46)  # 가림막 색
SPAN = 0.12  # 창이 뜨기 이만큼 전에 가림막을 친다(초)
ARRIVE = 0.6  # 폴더 목록이 있는 창은 다른 자리에 떴다가 옮겨진다. 자리를 잡을 때까지 직전 화면에 멈춰 둔다(초)
HOLD = 0.6  # 창이 사라졌다고 기록된 뒤 이만큼 더 가린다. Windows 가 창을 0.4초쯤 걸려 서서히 지운다


class Take(E.Take):
    def __init__(self, stem: str) -> None:
        super().__init__(stem)
        # Office 의 단축키 글자(글자 하나 크기)는 종류까지 읽힌 뒤 사라져 프로그램 이름이 빈 채로 남은 기록이 있다
        if odd := [s for s in self.log["strangers"] if (s["class"], s["exe"]) != ("MSO_KEYTIP_WINDOW_CLASS", "")]:
            raise SystemExit(f"{stem}: 비서의 것이 아닌 창이 찍혀 쓰지 않습니다. {odd[:3]}")
        self.last_live = self.end + 3.5  # 이 PC 의 화면은 작업이 끝난 뒤에도 그대로 있다


class Desktop(E.Desktop):
    """찍은 화면에서 개인 폴더 목록을 가려 준다. 그 위에 겹친 비서의 창은 가리지 않는다."""

    def __init__(self, take: Take, size: tuple[int, int]) -> None:
        super().__init__(take, size)
        self.setup(take, size)

    def setup(self, take: Take, size: tuple[int, int]) -> None:
        self.take, self.size = take, size
        c = take.log["covers"]
        ends = [t for t, _ in c[1:]] + [float("inf")]
        # 화면을 통째로 덮은 창은 LG 화면 관리 프로그램의 투명 창이다. 그 밑이 그대로 보이므로 겹친 창으로 치지 않는다
        real = lambda o: not (o[0] <= 0 and o[1] <= 0 and o[2] >= E.SRC[0] and o[3] >= E.SRC[1])  # noqa: E731
        self.covers = [
            (a, b, [(tuple(r), [tuple(o) for o in over if real(o)]) for r, over in rows]) for (a, rows), b in zip(c, ends, strict=True)
        ]
        # 폴더 목록은 세로로 길고 대화상자와 자동 완성 목록은 가로로 길다. 대화상자는 뜬 자리에서 옮기지 않는다
        lists = [{tuple(r) for r, _ in rows if 4 <= r[2] < r[3]} for _, rows in c]
        self.arrivals = [(c[i][0] - SPAN, c[i][0] + ARRIVE) for i, r in enumerate(lists) if r - (lists[i - 1] if i else set())]
        self.still = Image.new("RGB", size, VEIL)
        self.src: Image.Image | None = None
        self.key: list | None = None
        self.mask: tuple[Image.Image, Image.Image] | None = None
        self.out: Image.Image | None = None

    def hidden(self, t: float) -> dict[tuple, set]:
        """가릴 자리와, 그 위에 내내 겹쳐 있던 창들."""
        got: dict[tuple, set] = {}
        for a, b, rows in self.covers:
            if a <= t + SPAN and b >= t - HOLD:
                for r, over in rows:
                    if min(r[2:]) < 4:  # 아직 그려지지 않은 목록
                        continue
                    got[r] = got[r] & set(over) if r in got else set(over)
        there = {r for a, b, rows in self.covers if a <= t < b for r, _ in rows}
        inside = lambda o, r: o[0] >= r[0] and o[1] >= r[1] and o[0] + o[2] <= r[0] + r[2] and o[1] + o[3] <= r[1] + r[3]  # noqa: E731
        # 대화상자에서 보여 주는 칸은 그 대화상자가 떠 있는 동안에만 보인다
        return {r: over if r in there else {o for o in over if not inside(o, r)} for r, over in got.items()}

    def arriving(self, t: float) -> bool:
        return any(a <= t < b for a, b in self.arrivals)

    def listed(self, t: float) -> list[tuple]:
        """이때 창이 떠 있다고 기록된 자리. 앞뒤 여유는 뺀다."""
        return [r for a, b, rows in self.covers if a <= t < b for r, over in rows if min(r[2:]) >= 4 and not over]

    def box(self, r: tuple) -> tuple:
        k = self.size[0] / E.SRC[0]
        x, y, w, h = r
        return round(x * k), round(y * k), round((x + w) * k), round((y + h) * k)

    def at(self, t: float) -> Image.Image | None:
        img = super().at(t)
        if self.arriving(t):
            return self.still
        self.still = self.veiled(img, t) or self.still
        return self.still if img else None

    def cover(self, key: list) -> tuple[Image.Image, Image.Image]:
        """가림막 그림과, 그것을 칠할 자리. 한 가림이라도 막는 자리는 막는다. 뒤의 창이 앞의 가림에 구멍을 내지 못한다."""
        veil, mask = Image.new("RGB", self.size, VEIL), Image.new("L", self.size)
        for r, over in key:
            one, (x0, y0, x1, y1) = Image.new("L", self.size), self.box(r)
            fresh = not mask.getpixel((min(max(x0, 0), self.size[0] - 1), min(max(y0, 0), self.size[1] - 1)))  # 앞의 가림 안에는 또 적지 않는다
            one.paste(255, (x0, y0, x1, y1))
            for o in over:
                one.paste(0, self.box(o))
            mask = ImageChops.lighter(mask, one)
            if x1 - x0 > 120 and y1 - y0 > 150 and fresh:
                ImageDraw.Draw(veil).multiline_text((x0 + 14, y0 + 14), "개인 폴더\n목록 가림", font=E.font(20, 500), fill=E.SOFT, spacing=6)
        return veil, mask

    def veiled(self, img: Image.Image | None, t: float) -> Image.Image | None:
        hide = self.hidden(min(t, self.take.last_live))
        if img is None or not hide:
            return img
        key = sorted((r, sorted(o)) for r, o in hide.items())
        if self.key != key:
            self.key, self.src, self.mask = key, None, self.cover(key)
        if self.src is not img:
            self.src, self.out = img, img.copy()
            self.out.paste(self.mask[0], (0, 0), self.mask[1])
        return self.out


E.HERE, E.RAW, E.LOGS, E.SRC = HERE, HERE / "raw", HERE / "logs", (1920, 1440)
E.Take, E.Desktop = Take, Desktop
E.TITLES = {"A": "계산기 조작", "B": "한국어 문서 작성과 저장", "C": "탐색기에서 결과 확인"}
E.MODEL, E.BADGES = "K-EXAONE 2.5", ("Windows Native Computer Use",)
E.EMPTY, E.LAST = "이 PC의 화면", "작업을 마친 뒤의 화면"
E.HEAD = "K-EXAONE이 내 PC의\n마우스와 키보드를 씁니다"
E.SUB = "화면 그림 대신 접근성 정보를 글로 읽습니다.\n누르는 순서는 미리 정해 주지 않았습니다."
E.NOTICE = (
    "걸린 시간에는 서버를 기다린 시간이 들어 있습니다.\n"
    "모델 호출에는 서버가 붐벼 거절된 호출이 들어 있습니다.\n"
    "개인이 만든 비상업 시연이며 LG AI연구원의 공식 영상이 아닙니다.\n"
    "문서와 답은 K-EXAONE이 쓴 글입니다. 요청은 시연 스크립트가 대신 적었습니다.\n"
    "창은 찍기 좋은 자리로 옮겼고, 탐색기의 개인 폴더 목록은 가렸습니다."
)


def check(stem: str, make: Callable[[Take, tuple[int, int]], Desktop] = Desktop) -> str:
    """가릴 자리가 모든 프레임에서 정말 가려졌는지 그림으로 확인한다. 하나라도 비치면 영상을 만들지 않는다.

    창은 기록에서 사라진 뒤에도 화면에 잠시 남는다. 그래서 걷은 뒤에도 가렸던 그림이 보이는지, 아직 지워지는 중인지 본다.
    """
    take, size = Take(stem), (1200, 900)
    d, k, seen, t = make(take, size), size[0] / E.SRC[0], 0, take.start
    was: dict[tuple, Image.Image] = {}  # 가렸던 자리의 마지막 모습
    bare: dict[tuple, tuple[float, Image.Image]] = {}  # 걷은 때와 그때의 모습

    def differ(a: Image.Image, b: Image.Image) -> float:
        h = ImageChops.difference(a, b).convert("L").histogram()
        return sum(h[24:]) / sum(h)

    def stop(why: str) -> None:
        d.p.kill()
        raise SystemExit(f"{stem}: {t - take.start:.2f}초에 {why}")

    while t < take.last_live:
        im = d.at(t)
        if d.arriving(t):
            t += 1 / 30
            continue
        now = d.hidden(t) if im else {}
        for (x, y, w, h), over in now.items():
            # 네 귀와 가운데에서 겹친 창이 없는 점은 모두 가림막 색이어야 한다. 글씨가 있는 왼쪽 위는 뺀다
            for fx, fy in ((0.97, 0.03), (0.97, 0.97), (0.03, 0.97), (0.5, 0.6), (0.8, 0.5)):
                px, py = x + w * fx, y + h * fy
                if not (0 <= px < E.SRC[0] - 2 and 0 <= py < E.SRC[1] - 2) or any(ox - 2 <= px <= ox + ow + 2 and oy - 2 <= py <= oy + oh + 2 for ox, oy, ow, oh in over):
                    continue
                if im.getpixel((int(px * k), int(py * k))) != VEIL:
                    stop("가려지지 않은 자리가 있습니다.")
                seen += 1
        for r in d.listed(t) if im else ():
            was[r] = d.src.crop(d.box(r))
        for r, old in was.items() if im else ():
            # 겹친 창 때문에 걷은 자리도 본다. 목록을 가로로 잘라 글씨가 있던 조각이 그대로 보이면 멈춘다
            left, top, right, bottom = d.box(r)
            for i in range(12 if r[3] >= 150 else 0):  # 파일 이름의 자동 완성 줄은 뜨기 전에도 기록되어, 가린 적 없는 그림이 남는다
                part = (0, old.height * i // 12, old.width, old.height * (i + 1) // 12)
                was_part, new_part = old.crop(part), im.crop((left, top + part[1], right, top + part[3]))
                lo, hi = was_part.convert("L").getextrema()
                veiled = ImageChops.difference(new_part, Image.new("RGB", new_part.size, VEIL)).convert("L").histogram()[0]
                if veiled > new_part.width * new_part.height / 2:
                    continue
                if hi - lo > 60 and differ(was_part, new_part) < 0.004:
                    stop("가렸던 목록의 한 부분이 보입니다.")
            x, y, w, h = r
            if any(x < X + W and X < x + w and y < Y + H and Y < y + h for X, Y, W, H in now):
                bare.pop(r, None)
                continue
            new = im.crop(d.box(r))
            if differ(new, old) < 0.004:
                stop("가렸던 목록이 다시 보입니다.")
            since, first = bare.setdefault(r, (t, new))
            if t - since < 0.4 and differ(new, first) > 0.004:
                stop("창이 지워지는 중에 가림막을 걷었습니다.")
        t += 1 / 30
    d.p.kill()
    return f"{stem}: 가림막 {seen}곳, 걷은 뒤 {len(was)}자리 확인"


def wide(job: tuple[str, int]) -> Path:
    return E.wide_scene(job)


def tall(job: tuple) -> Path:
    return E.tall_scene(job)


def gif(name: str, a: float, b: float) -> str:
    """가림막 검사를 통과한 시연 영상의 한 구간을 README 에 넣을 GIF 로 바꾼다. 속도는 그대로 둔다."""
    out = HERE.parent.parent / "docs/media" / f"{name}.gif"
    out.parent.mkdir(exist_ok=True)
    look = "fps=8,scale=960:-1:flags=lanczos,split[x][y];[x]palettegen=max_colors=96:stats_mode=full[p];[y][p]paletteuse=dither=none:diff_mode=rectangle"
    src = HERE / "edited/CAVLET_Windows_EXAONE_Demo.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(a), "-to", str(b), "-i", src, "-filter_complex", look, out], check=True)
    return f"{out.name}: {b - a:.1f}초, {out.stat().st_size / 1e6:.1f}MB"


def main(what: str) -> None:
    pick = json.loads((HERE / "cuts.json").read_text("utf-8"))
    if what == "gif":
        print(*(gif(*g) for g in pick["gif"]), sep="\n")
        return
    takes = [Take(s) for s, _ in pick["demo"]]
    with ProcessPoolExecutor(3) as pool:
        print(*pool.map(check, sorted({s for s, _ in pick["demo"] + pick["shorts"]})), sep="\n", flush=True)
        if what == "demo":
            parts = list(pool.map(wide, [tuple(j) for j in pick["demo"]]))
            a = E.still(E.intro(E.WIDE), 5, HERE / "edited/parts/intro.mp4")
            z = E.still(E.outro(E.WIDE, takes), 8, HERE / "edited/parts/outro.mp4")
            E.join([a, *parts, z], HERE / "edited/CAVLET_Windows_EXAONE_Demo.mp4")
        else:
            jobs = [(s, fast, list(E.shorts_cuts(Take(s), fast))) for s, fast in pick["shorts"]]
            parts = list(pool.map(tall, jobs))
            a = E.still(E.intro(E.TALL), 2.5, HERE / "shorts/parts/intro.mp4")
            z = E.still(E.outro(E.TALL, takes), 5, HERE / "shorts/parts/outro.mp4")
            E.join([a, *parts, z], HERE / "shorts/CAVLET_Windows_EXAONE_Shorts.mp4")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "demo")
