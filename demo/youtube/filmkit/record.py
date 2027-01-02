# ruff: noqa: E501 (한 줄로 읽히는 계산은 나누지 않는다)
"""촬영 기록의 공통 모양. 앱마다 다른 기록은 어댑터가 이 모양으로 옮긴다. 시각은 모두 초다.

여기 있는 값은 모두 기록에서 온다. 누른 자리가 없으면 파동도 없고, 상태를 모르면 상태도 적지 않는다.
"""

import bisect
from collections.abc import Callable
from dataclasses import dataclass, field, fields
from typing import Any, Protocol

from PIL import Image

STATES = {
    "PLANNING": "다음 작업 판단 중",
    "WAITING": "모델 서버 대기 중",
    "EXECUTING": "Windows 조작 중",
    "TYPING": "문서 입력 중",
    "VERIFYING": "결과 확인 중",
    "COMPLETED": "작업 완료",
}
Box = tuple[int, int, int, int]  # 원본 좌표의 왼쪽, 위, 폭, 높이


@dataclass(frozen=True)
class Action:
    at: float
    end: float
    tool: str
    state: str  # STATES 의 열쇠
    text: str = ""
    args: str = ""
    pressed: tuple[float, ...] = ()  # args 의 글자(빈칸 제외)를 하나씩 누른 때. 기록과 수가 맞을 때만 넣는다


@dataclass(frozen=True)
class Click:
    at: float
    x: int
    y: int
    app: str


class Reader(Protocol):
    """가릴 곳을 이미 가린 화면. 시각은 앞으로만 간다."""

    def at(self, t: float) -> Image.Image | None: ...
    def close(self) -> None: ...


def reading(rec: "Recording", times: list[float]) -> Reader:
    """볼 시각을 아는 녹화를 연다. 건너뛰며 읽을 줄 아는 어댑터에는 미리 알려 준다."""
    r = rec.open(times[0])
    if only := getattr(r, "only", None):
        only(times)
    return r


@dataclass
class Recording:
    key: str
    size: tuple[int, int]
    start: float
    asked: float  # 사용자가 일을 맡긴 때
    end: float  # 일을 마친 때
    last: float  # 화면이 남아 있는 마지막 때
    request: list[str]
    actions: list[Action]
    clicks: list[Click]
    calls: list[float]  # 모델을 부른 때
    done: bool = True
    page: Box | None = None  # 문서가 놓이는 자리. 표는 여기에서만 찾는다
    targets: dict[str, tuple[int, int]] = field(default_factory=dict)  # 앱마다 누르는 단추의 크기
    busy: list[tuple[float, float]] = field(default_factory=list)  # 서버가 붐벼 기다린 때
    checking: list[tuple[float, float]] = field(default_factory=list)  # 앱이 결과를 검사한 때
    checks: list[tuple[str, bool]] = field(default_factory=list)  # 그 검사의 항목
    verdict: str = ""  # 저장된 결과를 따로 채점한 것을 한마디로. 비우면 마쳤는지만 적는다
    passed: bool = True  # 그 채점을 통과했는지
    cost: Callable[[float], str] = lambda t: "미확인"
    cursor: Callable[[float], tuple[int, int] | None] = lambda t: None
    caret: Callable[[float], tuple[int, int, int] | None] = lambda t: None  # 글자 커서의 자리와 높이
    typing: Callable[[float], tuple[int, int, int] | None] = lambda t: None  # 글을 쓰던 자리. 잠깐 놓쳐도 이어진다
    window: Callable[[float], tuple[str, Box] | None] = lambda t: None
    veils: Callable[[float], list[Box]] = lambda t: []  # 개인정보라 가린 자리
    frozen: Callable[[float], bool] = lambda t: False  # 개인정보 때문에 직전 화면에 멈춰 둔 때
    open: Callable[[float], Reader] = lambda t: _missing()
    seal: str = ""  # 녹화와, 그것을 읽고 가리는 코드의 지문. 적지 않으면 Material.stamp 를 쓴다

    def looks(self) -> str:
        """이 녹화를 보이는 장면의 그림을 바꿀 수 있는 모든 값. 장면의 지문에 들어간다."""
        told = [(f.name, v) for f in fields(self) if not callable(v := getattr(self, f.name))]
        return repr((told, [self.cost(t) for t in (self.end, *(a.at for a in self.actions))]))

    def state(self, t: float) -> str:
        if t >= self.end:
            return "COMPLETED" if self.done else ""
        for a in self.actions:
            if a.at <= t < a.end:
                return a.state
        if any(a <= t < b for a, b in self.checking):
            return "VERIFYING"
        if t < self.asked:
            return ""
        return "WAITING" if any(a <= t < b for a, b in self.busy) else "PLANNING"

    def doing(self, t: float) -> Action | None:
        """지금 하는 일. 판단하는 동안에는 없다."""
        return next((a for a in self.actions if a.at <= t < a.end), None)

    def last_sent(self, t: float) -> Action | None:
        """값을 보낸 마지막 일. 읽기처럼 보낸 값이 없는 일은 건너뛴다."""
        return next((a for a in reversed(self.actions) if a.at <= t and a.args), None)

    def clicked(self, t: float, within: float) -> list[Click]:
        """바로 앞에 실제로 누른 것들. 오래된 것부터."""
        key = lambda c: c.at  # noqa: E731
        return self.clicks[
            bisect.bisect_left(self.clicks, t - within, key=key) : bisect.bisect_right(self.clicks, t, key=key)
        ]

    def elapsed(self, t: float) -> str:
        s = max(0, int(min(t, self.end) - self.asked))
        return f"{s // 60}:{s % 60:02}"

    def called(self, t: float) -> int:
        return bisect.bisect_right(self.calls, t)

    def find(self, rule: dict[str, Any]) -> tuple[float, float]:
        """고르는 규칙에 맞는 원본의 구간. 규칙은 도구 이름과 순서이거나, 처음·끝에서 잰 시각이다."""
        if tool := rule.get("tool"):
            mine = [a for a in self.actions if a.tool == tool]
            try:
                hit = mine[rule.get("nth", 0)]
            except IndexError:
                raise LookupError(f"{self.key} 기록에 {tool} 이(가) {len(mine)}번 있습니다.") from None
            a, b = rule.get("part", (0, 1))
            return hit.at + (hit.end - hit.at) * a, hit.at + (hit.end - hit.at) * b
        base = {"start": self.start, "asked": self.asked, "end": self.end}[rule["event"]]
        a, b = base + rule["from"], base + rule["to"]
        if a < self.start - 0.05 or b > self.last + 0.05:
            raise LookupError(
                f"{self.key} 기록은 {rule['event']} 에서 {rule['from']}~{rule['to']}초를 담고 있지 않습니다."
            )
        return a, b

    def room(self, t: float) -> float:
        """t 뒤로 다음 행동까지 남은 시간. 결과를 읽을 시간으로 쓸 수 있다."""
        return min([a.at for a in self.actions if a.at > t + 0.01] + [self.last]) - t


@dataclass(frozen=True)
class Rival:
    """견주는 모델 하나. 색은 영상과 보고서에서 늘 같다."""

    id: str
    name: str
    color: str


@dataclass(frozen=True)
class Score:
    """한 모델의 한 지표."""

    text: str  # 화면에 적는 값. 재지 못했으면 '미측정'
    value: float | None = None  # 막대의 길이. 재지 못했으면 None 이다
    runs: tuple[float, ...] = ()  # 시험 하나하나의 값
    whole: int = 0  # '몇 개 가운데 몇 개'인 지표면 전체의 수


class Kept(dict[str, Any]):
    """읽은 이름을 적어 두는 사전. 장면이 지문에 없는 자료를 읽는지 본다(make.watched)."""

    def __init__(self, rows: dict[str, Any]) -> None:
        super().__init__(rows)
        self.read: set[str] = set()

    def __getitem__(self, key: str) -> Any:
        self.read.add(key)
        return super().__getitem__(key)


@dataclass
class Versus:
    """모델마다의 실험 결과. 실제로 시험한 모델만 든다."""

    rivals: list[Rival]
    metrics: dict[str, tuple[str, dict[str, Score]]]  # 이름 → (보일 이름, 모델 → 값)
    absent: dict[str, str] = field(default_factory=dict)  # 녹화가 없는 칸 '모델.시험' → 까닭

    def metric(self, key: str) -> tuple[str, dict[str, Score]]:
        if key not in self.metrics:
            raise LookupError(f"결과에 없는 지표입니다: {key} (있는 것: {', '.join(self.metrics)})")
        return self.metrics[key]


@dataclass
class Material:
    """한 에피소드의 촬영 자료."""

    takes: dict[str, Recording]
    fields: dict[str, str]  # 문구에 끼워 넣는 값. 모두 기록에서 읽는다
    stamp: str  # 제 지문(seal)이 없는 녹화가 대신 쓴다. 원본, 기록, 가림 코드가 하나라도 바뀌면 달라져야 한다
    grades: dict[str, tuple[int, int, list[str]]] = field(default_factory=dict)  # 저장된 파일을 따로 채점한 것
    veils: dict[str, str] = field(default_factory=dict)  # 가림을 볼 녹화의 이름 → 지문. 지문이 그대로면 다시 보지 않는다
    check: Callable[[list[str]], list[str]] = lambda names: []  # 그 녹화들의 모든 프레임에서 가림을 보고 한 줄씩 적는다
    versus: Versus | None = None  # 여러 모델을 견준 자료면 그 결과
    unlike: Callable[[], str] | None = None  # 공개한 보고서의 값이 이 자료와 다르면 그 까닭. 같으면 빈 글
    mark: str = ""  # 비어 있지 않으면 모든 장면에 적는다. 가상 자료에 쓴다
    papers: dict[str, list[list[str]]] = field(default_factory=dict)  # 이름 → 실제 파일에서 읽은 시트의 앞부분

    def __post_init__(self) -> None:
        for r in self.takes.values():
            r.seal = r.seal or self.stamp
        self.takes, self.grades = Kept(self.takes), Kept(self.grades)
        if self.versus:
            self.versus.metrics = Kept(self.versus.metrics)


def _missing() -> Reader:
    raise LookupError("이 기록에는 화면이 없습니다.")


# ── 화면 속의 표 ─────────────────────────────────────────────


@dataclass(frozen=True)
class Grid:
    """표의 가로줄과 세로줄이 있는 자리(원본 좌표)."""

    xs: tuple[int, ...]
    ys: tuple[int, ...]

    @property
    def box(self) -> Box:
        return self.xs[0], self.ys[0], self.xs[-1] - self.xs[0], self.ys[-1] - self.ys[0]

    def cells(self) -> list[tuple[int, int, Box]]:
        return [
            (r, c, (x, y, self.xs[c + 1] - x, self.ys[r + 1] - y))
            for r, y in enumerate(self.ys[:-1])
            for c, x in enumerate(self.xs[:-1])
        ]

    def cell(self, x: float, y: float) -> tuple[int, int, Box] | None:
        return next((k for k in self.cells() if k[2][0] <= x < k[2][0] + k[2][2] and k[2][1] <= y < k[2][1] + k[2][3]), None)  # fmt: skip


def _groups(at: list[int]) -> list[int]:
    """이어진 줄을 하나로. 선이 두 줄 굵기일 수 있다."""
    out: list[list[int]] = []
    for v in at:
        if out and v - out[-1][-1] <= 2:
            out[-1].append(v)
        else:
            out.append([v])
    return [(g[0] + g[-1]) // 2 for g in out]


def find_table(im: Image.Image, inside: Box, narrow: int = 400, dark: int = 150) -> Grid | None:
    """그 안에서 가장 큰 표의 선을 찾는다. 글자는 짧게 끊기고 표의 선은 길게 이어지는 것으로 가른다."""
    x0, y0, w, h = inside
    ink = im.crop((x0, y0, x0 + w, y0 + h)).convert("L").point(lambda v: 255 if v < dark else 0)
    step = 20
    # 20픽셀씩 묶어 거의 다 어두운 칸이 길게 이어지면 가로줄이다
    small = ink.resize((w // step, h), Image.Resampling.BOX, box=(0, 0, w // step * step, h)).tobytes()
    lines: list[tuple[int, int, int]] = []
    for y in range(h):
        row, run, best = small[y * (w // step) : (y + 1) * (w // step)], 0, (0, 0)
        for i, v in enumerate(row):
            run = run + 1 if v > 215 else 0
            if run > best[0]:
                best = (run, i)
        if best[0] * step >= narrow:
            lines.append((y, (best[1] - best[0] + 1) * step, (best[1] + 1) * step))
    if len(lines) < 2:
        return None
    left, right = min(a for _, a, _ in lines), max(b for _, _, b in lines)
    ys = _groups([y for y, a, b in lines if b - a >= (right - left) * 0.9])
    # 줄 사이가 갑자기 벌어지면 다른 것(글상자, 쪽 테두리)이다
    runs: list[list[int]] = [[ys[0]]] if ys else []
    for y in ys[1:]:
        if y - runs[-1][-1] <= 80:
            runs[-1].append(y)
        else:
            runs.append([y])
    ys = max(runs, key=len, default=[])
    if len(ys) < 3:
        return None
    a, b = max(0, left - step), min(w, right + step)
    down = ink.crop((a, ys[0], b, ys[-1])).resize((b - a, 1), Image.Resampling.BOX).tobytes()
    xs = _groups([a + i for i, v in enumerate(down) if v > 200])
    return Grid(tuple(x0 + x for x in xs), tuple(y0 + y for y in ys)) if len(xs) >= 2 else None


def changed(before: Image.Image, a: Grid, after: Image.Image, b: Grid) -> list[tuple[int, int, Box]]:
    """두 표에서 그림이 달라진 칸. 뒤의 표에서의 자리를 준다."""
    if (len(a.xs), len(a.ys)) != (len(b.xs), len(b.ys)):
        return []
    out = []
    for (r, c, p), (_, _, q) in zip(a.cells(), b.cells(), strict=True):
        cut = [im.convert("L").crop((x + 3, y + 3, x + w - 3, y + h - 3)).resize((96, 24), Image.Resampling.BOX).tobytes() for im, (x, y, w, h) in ((before, p), (after, q))]  # fmt: skip
        if sum(abs(m - n) > 24 for m, n in zip(*cut, strict=True)) > 12:
            out.append((r, c, q))
    return out
