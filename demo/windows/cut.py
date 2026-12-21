# ruff: noqa: E501 (화면 문구는 한 줄로 둔다)
"""film.py 가 찍은 것으로 시연 영상을 만든다. 사용법: .venv\\Scripts\\python.exe demo\\windows\\cut.py [demo|shorts]

만드는 방법과 디자인은 demo/exaone/edit.py 를 그대로 쓴다. 시각, 호출 수, 비용, 자막은 모두 실행 기록에서 읽는다.
여기서는 문구를 바꾸고, 개인 폴더 이름이 보일 수 있는 자리를 가린다.
"""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "exaone"))
import edit as E  # noqa: E402, N812

VEIL = (43, 48, 46)  # 가림막 색
SPAN = 0.12  # 창이 뜨고 사라지는 순간에는 가림막을 이만큼 먼저 치고 늦게 걷는다(초)


class Take(E.Take):
    def __init__(self, stem: str) -> None:
        super().__init__(stem)
        if self.log["strangers"]:
            raise SystemExit(f"{stem}: 비서의 것이 아닌 창이 찍혀 쓰지 않습니다. {self.log['strangers'][:3]}")
        self.last_live = self.end + 3.5  # 이 PC 의 화면은 작업이 끝난 뒤에도 그대로 있다


class Desktop(E.Desktop):
    """찍은 화면에서 개인 폴더 목록을 가려 준다. 그 위에 겹친 비서의 창은 가리지 않는다."""

    def __init__(self, take: Take, size: tuple[int, int]) -> None:
        super().__init__(take, size)
        c = take.log["covers"]
        ends = [t for t, _ in c[1:]] + [float("inf")]
        # 화면을 통째로 덮은 창은 LG 화면 관리 프로그램의 투명 창이다. 그 밑이 그대로 보이므로 겹친 창으로 치지 않는다
        real = lambda o: not (o[0] <= 0 and o[1] <= 0 and o[2] >= E.SRC[0] and o[3] >= E.SRC[1])  # noqa: E731
        self.covers = [
            (a, b, [(tuple(r), [tuple(o) for o in over if real(o)]) for r, over in rows]) for (a, rows), b in zip(c, ends, strict=True)
        ]
        self.src: Image.Image | None = None
        self.key: list = []
        self.out: Image.Image | None = None

    def hidden(self, t: float) -> dict[tuple, set]:
        """가릴 자리와, 그 위에 내내 겹쳐 있던 창들."""
        got: dict[tuple, set] = {}
        for a, b, rows in self.covers:
            if a <= t + SPAN and b >= t - SPAN:
                for r, over in rows:
                    if min(r[2:]) < 4:  # 아직 그려지지 않은 목록
                        continue
                    got[r] = got[r] & set(over) if r in got else set(over)
        return got

    def at(self, t: float) -> Image.Image | None:
        img = super().at(t)
        hide = self.hidden(min(t, self.take.last_live))
        if img is None or not hide:
            return img
        key = sorted((r, sorted(o)) for r, o in hide.items())
        if self.src is not img or self.key != key:
            self.src, self.key, self.out = img, key, img.copy()
            k = self.size[0] / E.SRC[0]
            for (x, y, w, h), over in key:
                box = tuple(round(v * k) for v in (x, y, x + w, y + h))
                full = Image.new("RGB", (max(1, box[2] - box[0]), max(1, box[3] - box[1])), VEIL)
                if full.width > 120 and full.height > 80:
                    ImageDraw.Draw(full).multiline_text((14, 14), "개인 폴더\n목록 가림", font=E.font(20, 500), fill=E.SOFT, spacing=6)
                self.out.paste(full, box[:2])
                for ox, oy, ow, oh in over:
                    part = (max(box[0], round(ox * k)), max(box[1], round(oy * k)), min(box[2], round((ox + ow) * k)), min(box[3], round((oy + oh) * k)))
                    if part[0] < part[2] and part[1] < part[3]:
                        self.out.paste(img.crop(part), part[:2])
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


def check(stem: str) -> str:
    """가릴 자리가 정말 가려졌는지 0.1초마다 그림으로 확인한다. 하나라도 비치면 영상을 만들지 않는다."""
    take, size = Take(stem), (1200, 900)
    d, k, seen = Desktop(take, size), size[0] / E.SRC[0], 0
    t = take.start
    while t < take.last_live:
        im = d.at(t)
        for (x, y, w, h), over in d.hidden(min(t, take.last_live)).items() if im else ():
            # 네 귀와 가운데에서 겹친 창이 없는 점은 모두 가림막 색이어야 한다. 글씨가 있는 왼쪽 위는 뺀다
            for fx, fy in ((0.97, 0.03), (0.97, 0.97), (0.03, 0.97), (0.5, 0.6), (0.8, 0.5)):
                px, py = x + w * fx, y + h * fy
                if not (0 <= px < E.SRC[0] - 2 and 0 <= py < E.SRC[1] - 2) or any(ox - 2 <= px <= ox + ow + 2 and oy - 2 <= py <= oy + oh + 2 for ox, oy, ow, oh in over):
                    continue
                if im.getpixel((int(px * k), int(py * k))) != VEIL:
                    raise SystemExit(f"{stem}: {t - take.start:.1f}초에 가려지지 않은 자리가 있습니다.")
                seen += 1
        t += 0.1
    d.p.kill()
    return f"{stem}: 가림막 {seen}곳 확인"


def wide(job: tuple[str, int]) -> Path:
    return E.wide_scene(job)


def tall(job: tuple) -> Path:
    return E.tall_scene(job)


def main(what: str) -> None:
    pick = json.loads((HERE / "cuts.json").read_text("utf-8"))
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
