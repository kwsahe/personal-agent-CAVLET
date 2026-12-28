# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""녹화와 실행 기록으로 편집 계획을 세운다. 무엇을, 몇 배속으로, 어디를 크게 보일지가 모두 기록에서 나온다.

화면이나 마우스를 새로 만들지 않는다. 원본에서 고르고, 빠르게 돌리고, 확대할 뿐이다. 빠르게 돌린 구간과 건너뛴 시간은
계획에 남고, 영상에도 적힌다.
"""

import bisect
import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = ROOT / "demo/youtube/exaone-hwp"
sys.path[:0] = [str(HERE), str(ROOT / "demo/windows")]
import cut as C  # noqa: E402, N812

E = C.E
FPS = E.FPS
SPEEDS = (1, 2, 3, 4, 6, 8, 12, 16)
SHORT = 1.0  # 이보다 짧은 틈은 앞 장면에 이어 붙인다. 배속 표시가 깜박이지 않게
WAIT = 16  # 모델의 답을 기다리는 동안의 배속
SCENES = {
    "desktop_enter_keys": "calc", "desktop_invoke_element": "calc",
    "hancom_open": "open", "hancom_write": "write", "hancom_table": "table", "hancom_edit": "edit", "hancom_save": "save",
}  # fmt: skip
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


class Take(C.Take):
    def __init__(self, stem: str) -> None:
        super().__init__(stem)
        self.track = self.log.get("track") or []
        self.times = [r[0] for r in self.track]
        self.last_live = self.end + 3.9

    def acts(self) -> list[tuple[float, float, str, str]]:
        """(시작, 끝, 장면, 설명). 읽기만 한 일은 화면에 보이는 것이 없어 뺀다."""
        told = [(at, p.get("text") or "") for at, ty, p in self.events if ty == "action"]
        out = []
        for r in self.log["tools"]:
            a, b = E.ts(r["created_at"]), E.ts(r["updated_at"])
            scene = SCENES.get(r["tool"], "")
            if r["tool"] == "desktop_launch_application":
                scene = "calc" if "calculator" in str(r["args"]) else "open"
            if scene and b - a > 0.3 and r["status"] != "DENIED":  # 정책에 막힌 일은 화면에서 일어나지 않았다
                text = next((s for at, s in reversed(told) if a - 1 <= at <= b), "")
                out.append((a, b, scene, f"{text} (실패)" if r["status"] == "FAILED" else text))
        return out

    def seen(self, t: float) -> tuple:
        """그 시각의 커서, 앞 창, 글자 커서."""
        i = bisect.bisect_right(self.times, t) - 1
        return tuple(self.track[max(i, 0)][1:]) if self.track else ([960, 720], False, None, None)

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

    def __init__(self, take: Take, start: float) -> None:
        super().__init__(take, E.SRC)
        self.p.kill()
        first = max(0, int((start - take.start) * FPS) - 1)
        cmd = ["ffmpeg", "-v", "error", "-ss", f"{first / FPS:.4f}", "-i", str(E.RAW / f"{take.stem}_desktop.mkv")]
        self.p = subprocess.Popen([*cmd, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
        self.n = first - 1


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
    cursor, _, front, caret = take.seen(t)
    ratio, (sw, sh) = view[0] / view[1], E.SRC
    if not front:
        return sw / 2, sh / 2, min(sw, sh * ratio)
    app, (x, y, w, h) = front
    if app == "hancom" and w > 1200:
        at = caret or cursor
        return (x + w / 2 if zoom >= 1400 else at[0]), at[1], zoom
    return x + w / 2, y + h / 2, max(h * ratio * 1.06, w * 1.06, min(zoom, 1000))


def path(take: Take, cuts: list[Cut], view: tuple[int, int], zoom: float) -> list[tuple[float, float, float, float]]:
    """나가는 프레임마다 원본에서 잘라 낼 자리. 목표가 화면 가운데 가까이 있으면 움직이지 않아 흔들리지 않는다."""
    ratio, (sw, sh) = view[0] / view[1], E.SRC
    x, y, w = aim(take, cuts[0].a, view, zoom)
    out = []
    for c in cuts:
        for i in range(frames(c)):
            tx, ty, tw = aim(take, c.a + i * c.speed / FPS, view, zoom)
            tw = min(tw, sw, sh * ratio)
            w += (tw - w) * 0.10
            for_x, for_y = w * 0.22, w / ratio * 0.18
            if abs(tx - x) > for_x or abs(tw - w) > 8:
                x += (tx - x) * 0.10
            if abs(ty - y) > for_y or abs(tw - w) > 8:
                y += (ty - y) * 0.10
            h = w / ratio
            left, top = min(max(x - w / 2, 0), sw - w), min(max(y - h / 2, 0), sh - h)
            out.append((left, top, left + w, top + h))
    return out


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


def dump(cuts: list[Cut], where: Path) -> None:
    where.parent.mkdir(parents=True, exist_ok=True)
    where.write_text(json.dumps([asdict(c) for c in cuts], ensure_ascii=False, indent=1), "utf-8")
