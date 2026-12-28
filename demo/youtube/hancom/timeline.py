# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""녹화와 실행 기록으로 편집 계획을 세운다. 무엇을, 몇 배속으로, 어디를 크게 보일지가 모두 기록에서 나온다.

화면이나 마우스를 새로 만들지 않는다. 원본에서 고르고, 빠르게 돌리고, 확대할 뿐이다. 빠르게 돌린 구간과 건너뛴 시간은
계획에 남고, 영상에도 적힌다.
"""

import bisect
import json
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from itertools import groupby
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = ROOT / "demo/youtube/exaone-hwp"
sys.path[:0] = [str(HERE), str(ROOT / "demo/windows")]
import cut as C  # noqa: E402, N812

E = C.E
FPS = E.FPS
SPEEDS = (1, 2, 3, 4, 6, 8, 12, 16)
EDGE, CURTAIN = 1880, (219, 231, 226)  # 비서의 창은 여기까지 오지 않는다. 걸쳐 뜬 Windows 알림을 배경막 색으로 덮는다
BAR = range(262, 320)  # 글자 크기 칸이 있는 높이. 촬영할 때 한글의 자리와 크기를 늘 같게 둔다
SHORT = 1.0  # 이보다 짧은 틈은 앞 장면에 이어 붙인다. 배속 표시가 깜박이지 않게
LEAD = 0.4  # 화면이 바뀌기 이만큼 전에 카메라가 먼저 움직인다(영상의 초)
WAIT = 16  # 모델의 답을 기다리는 동안의 배속
SCENES = {
    "desktop_enter_keys": "calc", "desktop_invoke_element": "calc",
    "hancom_open": "open", "hancom_write": "write", "hancom_table": "table", "hancom_edit": "edit", "hancom_save": "save",
}  # fmt: skip
CALLED = {"hancom": "한컴오피스 한글", "calculator": "계산기", "files": "파일 탐색기"}
THINK, BUSY = "K-EXAONE이 다음 할 일을 정하는 중", "K-EXAONE 서버가 붐벼 기다리는 중"


@dataclass
class Cut:
    stem: str
    a: float  # 원본의 시각
    b: float
    speed: int
    scene: str  # ask calc open write table edit save wait done
    text: str = ""
    skipped: float = 0.0  # 이 조각 바로 뒤에서 건너뛴 원본의 초
    part: str = ""  # 어느 단계의 조각인지. 기다림도 다음에 할 일의 단계에 든다

    @property
    def seconds(self) -> float:
        return (self.b - self.a) / self.speed


def wide(box: list[int]) -> bool:
    """한글의 본 창만 한 창인가. 표 만들기 창도 본 창과 같은 크기로 뜬다."""
    return box[2] > 1200


class Take(C.Take):
    def __init__(self, stem: str) -> None:
        super().__init__(stem)
        self.track = self.log.get("track") or []
        self.times = [r[0] for r in self.track]
        self.last_live = self.end + 3.9
        self.typed = [
            (r[0], r[4]) for r in self.track if r[4] and r[4][1] not in BAR and r[3] and r[3][0] == "hancom" and wide(r[3][1])
        ]  # fmt: skip

    def acts(self) -> list[tuple[float, float, str, str]]:
        """(시작, 끝, 장면, 설명). 읽기만 한 일은 화면에 보이는 것이 없어 뺀다."""
        told = [(at, p.get("text") or "") for at, ty, p in self.events if ty == "action"]
        out = []
        for r in self.log["tools"]:
            a, b = E.ts(r["created_at"]), E.ts(r["updated_at"])
            scene = SCENES.get(r["tool"], "")
            if r["tool"] == "desktop_launch_application":
                scene = "calc" if "calculator" in str(r["args"]) else "open"
            if r["tool"] == "desktop_invoke_element" and (self.seen(a)[2] or ("",))[0] != "calculator":
                scene = "open"  # 탐색기에서 폴더와 파일을 연다
            if scene and b - a > 0.3 and r["status"] != "DENIED":  # 정책에 막힌 일은 화면에서 일어나지 않았다
                text = next((s for at, s in reversed(told) if a - 1 <= at <= b), "")
                head, _, app = text.partition(": ")
                text = f"{head}: {CALLED.get(app, app)}" if head == "프로그램 열기" else text
                out.append((a, b, scene, f"{text} (실패)" if r["status"] == "FAILED" else text))
        return out

    def seen(self, t: float) -> tuple:
        """그 시각의 커서, 앞 창, 글자 커서."""
        i = bisect.bisect_right(self.times, t) - 1
        return tuple(self.track[max(i, 0)][1:]) if self.track else ([960, 720], False, None, None)

    def typing(self, t: float) -> list[int] | None:
        """한글에서 글을 쓰는 자리. 칸을 고르거나 단추를 누르는 동안에는 글자 커서가 잡히지 않아 가장 가까운 때의 것을 쓴다."""
        key = lambda r: r[0]  # noqa: E731
        near = self.typed[
            bisect.bisect_left(self.typed, t - 0.3, key=key) : bisect.bisect_right(self.typed, t + 0.3, key=key)
        ]
        if near:  # 커서가 잠깐 다른 곳에 잡히는 일이 있어 가운데 것을 쓴다
            return sorted((r[1] for r in near), key=lambda c: c[1])[len(near) // 2]
        return min(self.typed, key=lambda r: abs(r[0] - t))[1] if self.typed else None

    def burst(self, a: float, b: float) -> float | None:
        """그 사이에 글자를 가장 오래 이어서 친 때의 시작."""
        runs = [list(g) for v, g in groupby((r for r in self.track if a <= r[0] < b), key=lambda r: bool(r[4])) if v]
        return max(runs, key=lambda g: g[-1][0] - g[0][0])[0][0] if runs else None

    def clicked(self, t: float, within: float) -> list[int] | None:
        """바로 앞에 실제로 누른 자리."""
        i = bisect.bisect_right(self.times, t) - 1
        while i >= 0 and self.times[i] >= t - within:
            if self.track[i][2]:
                return self.track[i][1]
            i -= 1
        return None


class Desktop(C.Desktop):
    """가릴 곳을 가린 원본을 원하는 시각부터 읽는다."""

    def __init__(self, take: Take, start: float, size: tuple[int, int] = E.SRC) -> None:
        super().__init__(take, size)
        self.p.kill()
        first = max(0, int((start - take.start) * FPS) - 1)
        cmd = ["ffmpeg", "-v", "error", "-ss", f"{first / FPS:.4f}", "-i", str(E.RAW / f"{take.stem}_desktop.mkv")]
        self.p = subprocess.Popen([*cmd, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
        self.n = first - 1

    def setup(self, take: Take, size: tuple[int, int]) -> None:
        """한글이 켜지는 동안은 직전 화면에 멈춰 둔다. 창은 그려지기 전부터 떠 있다고 기록되고, 시작 화면에는 최근 문서가 있을 수 있다."""
        super().setup(take, size)
        track = take.log.get("track") or []
        ours = [bool(r[3]) and r[3][0] == "hancom" for r in track]
        front = [(r[0], tuple(r[3][1])) for r, mine in zip(track, ours, strict=True) if mine]
        if front:
            first, spot = front[0][0], max((b for _, b in front), key=lambda b: b[2] * b[3])
            opened = next(t for t, b in front if b == spot)
            # 시작 그림도 본 창과 같은 자리를 차지한다. 그것이 사라지고 다시 앞에 온 창이 본 창이다
            again = [r[0] for r, was, mine in zip(track[1:], ours, ours[1:], strict=False) if mine and not was]
            opened = max([opened, *(t for t in again if t < first + 5)])
            c = take.log["covers"]
            blank = [b for (_, rows), (b, _) in zip(c, c[1:], strict=False) if any(tuple(r) == spot for r, _ in rows)]
            self.arrivals.append((first - C.SPAN, max([opened, *blank]) + C.ARRIVE))

    def veiled(self, img: Image.Image | None, t: float) -> Image.Image | None:
        out = super().veiled(img, t)
        if out:
            out.paste(CURTAIN, (round(EDGE * self.size[0] / E.SRC[0]), 0, *self.size))
        return out


def plan(take: Take, want: dict[str, float], cap: int, think: float) -> list[Cut]:
    """장면마다 바라는 길이에 맞게 배속을 고른다. 가장 빠르게 해도 길면 뒤를 건너뛰고 그만큼을 적어 둔다.

    want 는 장면별로 바라는 초, cap 은 행동의 가장 빠른 배속, think 는 한 번의 기다림을 보여 줄 가장 긴 시간(초)이다.
    """
    acts = [x for x in take.acts() if want.get(x[2], 0)]
    total: dict[str, float] = {}
    for a, b, scene, _ in acts:
        total[scene] = total.get(scene, 0) + b - a
    rate = {s: next((v for v in SPEEDS if v <= cap and sec / v <= want[s]), cap) for s, sec in total.items()}
    keep = {s: min(1.0, want[s] * rate[s] / sec) for s, sec in total.items()}

    out: list[Cut] = []
    first = max(take.start, take.ui[0][0])
    if want.get("ask"):
        speed = next((v for v in SPEEDS if (take.asked + 0.8 - first) / v <= want["ask"]), SPEEDS[-1])
        out.append(Cut(take.stem, first, take.asked + 0.8, speed, "ask", "사용자가 할 일을 적어 맡깁니다", part="ask"))
    now = take.asked + 0.8
    for a, b, scene, text in [*acts, (take.end - 0.4, take.end + want.get("done", 2), "done", "")]:
        a = max(a, now)
        gap = a - now
        if 0 < gap <= SHORT and out and not out[-1].skipped:
            out[-1].b = a
        elif gap > 0:
            shown = min(gap, think * WAIT)
            out.append(Cut(take.stem, now, now + shown, WAIT, "wait", THINK, gap - shown, part=scene))
        if scene == "done":
            text = "작업을 마쳤습니다" if take.log["status"] == "COMPLETED" else "작업을 끝내지 못했습니다"
            out.append(Cut(take.stem, a, min(b, take.last_live), 1, "done", text, part="done"))
            break
        till = a + (b - a) * keep[scene]
        out.append(Cut(take.stem, a, till, rate[scene], scene, text, b - till, part=scene))
        now = b
    return [c for c in out if c.b - c.a > 1 / FPS]


def aim(take: Take, t: float, view: tuple[int, int], zoom: float) -> tuple[float, float, float]:
    """크게 보일 자리의 가운데와 폭. 한글은 지금 쓰는 곳을, 계산기와 대화상자는 창 전체를 담는다."""
    cursor, _, front, _ = take.seen(t)
    ratio, (sw, sh) = view[0] / view[1], E.SRC
    if not front:
        return sw / 2, sh / 2, min(sw, sh * ratio)
    app, (x, y, w, h) = front
    if app == "hancom" and wide(front[1]):
        at, mid = take.typing(t) or cursor, x + w / 2
        return (mid if abs(at[0] - mid) < zoom * 0.45 else at[0]), at[1], zoom
    return x + w / 2, y + h / 2, max(h * ratio * 1.06, w * 1.06, min(zoom, 1000))


def path(
    take: Take, cuts: list[Cut], view: tuple[int, int], zoom: float, waiting: Callable[[float], bool] = lambda t: False
) -> list[tuple[float, float, float, float]]:
    """나가는 프레임마다 원본에서 잘라 낼 자리. 위아래로는 목표가 가운데 가까이 있으면 움직이지 않아 흔들리지 않는다.

    waiting 은 화면이 직전 장면에 멈춰 있는 때다. 그동안은 카메라도 서 있다가 화면이 바뀔 때 함께 바뀐다."""
    ratio, (sw, sh) = view[0] / view[1], E.SRC
    x, y, w = aim(take, cuts[0].a, view, zoom)
    out, held = [], False
    for c in cuts:
        for i in range(frames(c)):
            t = c.a + i / FPS * c.speed
            if waiting(t) and out:
                out.append(out[-1])
                held = True
                continue
            soon = min(t + LEAD * c.speed, c.b)
            soon = t if waiting(soon) else soon
            if not out or take.seen(soon)[2]:  # 창이 바뀌는 사이에는 앞에 아무 창도 없다. 그때는 보던 곳을 본다
                tx, ty, tw = aim(take, soon, view, zoom)
                tw = min(tw, sw, sh * ratio)
            if held:
                x, y, w, held = tx, ty, tw, False
            w += (tw - w) * 0.10
            x += (tx - x) * 0.10
            if abs(ty - y) > w / ratio * 0.18 or abs(tw - w) > 8:
                y += (ty - y) * 0.10
            h = w / ratio
            left, top = min(max(x - w / 2, 0), sw - w), min(max(y - h / 2, 0), sh - h)
            out.append((left, top, left + w, top + h))
    return out


def read_text(pictures: Path) -> dict[str, str]:
    """폴더의 그림을 읽는다. 넷으로 나눠 동시에 돌린다."""
    files = sorted(pictures.glob("*.jpg"))

    def some(i: int) -> list[str]:
        part = pictures / f"part{i}"
        part.mkdir()
        for f in files[i::4]:
            f.rename(part / f.name)
        out = pictures / f"read{i}.txt"
        ps = [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(HERE / "ocr.ps1"),
            str(part),
            str(out),
        ]
        subprocess.run(ps, check=True, capture_output=True)
        return out.read_text("utf-8").splitlines()

    with ThreadPoolExecutor(4) as pool:
        return {n: s for rows in pool.map(some, range(4)) for n, _, s in (r.partition("\t") for r in rows)}


def frames(c: Cut) -> int:
    return max(1, round(c.seconds * FPS))


def use(folder: Path) -> None:
    """이 촬영의 원본과 기록을 쓴다."""
    E.RAW = E.LOGS = folder


def newest() -> Path:
    shot = [p for p in sorted((OUT / "raw").glob("*")) if list(p.glob("film_*_take*.json"))]
    if not shot:
        raise SystemExit("녹화한 것이 없습니다. 먼저 scripts\\hwp-demo.ps1 로 촬영해 주세요.")
    return shot[-1]


def stems(folder: Path) -> list[str]:
    """요청마다 끝까지 마친 마지막 촬영."""
    out = {}
    for p in sorted(folder.glob("film_*_take*.json"), key=lambda p: p.stat().st_mtime):
        o = json.loads(p.read_text("utf-8"))
        if o["status"] == "COMPLETED":
            out[o["scenario"]] = p.stem
    return [out[k] for k in sorted(out)]


def retakes(folder: Path, used: dict[str, str]) -> dict[str, tuple[int, int]]:
    """요청마다 (지금 쓰는 것이 몇 번째 촬영인지, 그 앞에 끝내지 못한 횟수). 촬영 폴더의 기록을 모두 센다."""
    out = {}
    for key, stem in used.items():
        mine = folder / f"{stem}.json"
        logs = [p for d in sorted(folder.parent.glob("*")) for p in sorted(d.glob(f"film_{key}_take*.json"))]
        before = logs[: logs.index(mine)]
        lost = sum(json.loads(p.read_text("utf-8"))["status"] != "COMPLETED" for p in before)
        out[key] = (len(before) + 1, lost)
    return out


def dump(cuts: list[Cut], where: Path) -> None:
    where.parent.mkdir(parents=True, exist_ok=True)
    where.write_text(json.dumps([asdict(c) for c in cuts], ensure_ascii=False, indent=1), "utf-8")
