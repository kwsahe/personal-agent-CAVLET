# ruff: noqa: E501 (안내 문구는 한 줄로 둔다)
"""설정(JSON)을 읽고 검사한다. 틀린 곳은 영상을 만들기 전에 파일과 자리를 짚어 알려 준다."""

import importlib.util
import json
import re
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .record import Material

HOME = Path(__file__).resolve().parents[1]
TARGETS = ("preview", "shorts", "demo", "portfolio")
# 문구에 측정값을 손으로 적으면 기록이 바뀌어도 옛 값이 남는다. {make.time} 처럼 필드로 적게 한다
MEASURED = re.compile(r"\d[\d,.]*\s*(만\s*)?(원|번|회|분|초|명|%)|\d+/\d+")
FIELD = re.compile(r"\{([^{}]+)\}")


class Bad(SystemExit):
    """설정이나 자료가 잘못됐다. 무엇을 고쳐야 하는지 적는다."""


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


Color = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]
Box4 = tuple[int, int, int, int]
Second = Annotated[float, Field(gt=0, le=60)]


# ── 테마와 레이아웃 ──────────────────────────────────────────


class Colors(Strict):
    background: Color
    glow: Color
    text: Color
    muted: Color
    accent: Color
    on_accent: Color
    badge: Color
    panel: Color
    line: Color
    planning: Color
    good: Color
    wait: Color


class Face(Strict):
    regular: str
    bold: str | None = None  # 굵기를 바꿀 수 없는 글꼴이면 굵은 파일을 따로 적는다


class LatticeLook(Strict):
    step: Annotated[int, Field(ge=8)]
    opacity: Annotated[float, Field(ge=0, le=0.3)]
    width: Annotated[int, Field(ge=1, le=6)]


class FrameLook(Strict):
    radius: Annotated[int, Field(ge=0, le=80)]
    border: Annotated[int, Field(ge=0, le=12)]


class Motion(Strict):
    cut: Annotated[float, Field(ge=0, le=0.35)]  # 장면이 바뀌는 시간
    text: Annotated[float, Field(ge=0, le=0.5)]
    rise: Annotated[int, Field(ge=0, le=60)]
    ripple: Annotated[float, Field(gt=0, le=1)]
    zoom: Annotated[float, Field(gt=0, le=1)]  # 한 프레임에 목표까지 남은 거리의 얼마를 가는지


class Theme(Strict):
    name: str
    colors: Colors
    fonts: Annotated[list[Face], Field(min_length=1)]
    grid: LatticeLook
    frame: FrameLook
    motion: Motion
    badge: str


class TextBox(Strict):
    box: Box4
    size: Annotated[int, Field(ge=16)]
    weight: int = 700
    lines: Annotated[int, Field(ge=1, le=4)] = 1
    align: Literal["left", "center"] = "left"


class Brand(Strict):
    at: tuple[int, int]
    size: int
    badge: bool = True


class ProgressLook(Strict):
    style: Literal["bar", "steps"]
    box: Box4


class StatusLook(Strict):
    box: Box4
    size: int
    chips: Literal["right", "below"] = "right"  # 배속과 생략 표시를 상태의 오른쪽에 둘지 아랫줄에 둘지


class Layout(Strict):
    size: tuple[int, int]
    seconds: tuple[float, float]  # 목표 길이
    safe: Box4  # 핵심 문구가 벗어나면 안 되는 자리 (왼쪽, 위, 오른쪽, 아래)
    brand: Brand
    progress: ProgressLook
    title: TextBox
    screen: Box4
    side: Box4 | None = None  # 도구 호출과 기술을 적는 옆 칸
    status: StatusLook
    note: TextBox
    body: Box4  # 글로만 된 장면이 쓰는 자리
    clock: bool
    scale: float = 1.0

    @model_validator(mode="after")
    def inside(self) -> "Layout":
        w, h = self.size
        if w % 2 or h % 2:
            raise ValueError("화면 크기는 짝수여야 합니다")
        for name in ("title", "note"):
            x, y, bw, bh = getattr(self, name).box
            if x < self.safe[0] or y < self.safe[1] or x + bw > self.safe[2] or y + bh > self.safe[3]:
                raise ValueError(f"{name} 자리가 안전 영역(safe)을 벗어납니다")
        for name in ("screen", "body", "side"):
            if (b := getattr(self, name)) and (b[0] < 0 or b[1] < 0 or b[0] + b[2] > w or b[1] + b[3] > h):
                raise ValueError(f"{name} 자리가 화면을 벗어납니다")
        return self

    @property
    def tall(self) -> bool:
        return self.size[1] > self.size[0]


# ── 장면 ─────────────────────────────────────────────────────


class ByTool(Strict):
    tool: str
    nth: int = 0
    part: tuple[float, float] = (0, 1)

    @model_validator(mode="after")
    def forward(self) -> "ByTool":
        if not 0 <= self.part[0] < self.part[1] <= 1:
            raise ValueError("part 는 0에서 1 사이의 앞뒤 순서여야 합니다")
        return self


class ByEvent(Strict):
    event: Literal["start", "asked", "end"]
    from_: float = Field(alias="from")
    to: float

    @model_validator(mode="after")
    def forward(self) -> "ByEvent":
        if self.from_ >= self.to:
            raise ValueError("from 은 to 보다 앞이어야 합니다")
        return self


Pick = ByTool | ByEvent


class View(Strict):
    """FocusZoom: 장면이 시작하고 at 초 뒤부터 어디를 얼마나 크게 보일지."""

    at: float = 0
    aim: Literal["full", "window", "caret", "cursor", "table", "changed", "display"] | Box4 = "window"
    width: Annotated[int, Field(ge=160)] | None = None  # 원본에서 이만큼의 폭을 담는다. 작을수록 크게 보인다
    cut: bool = False  # 미끄러지지 않고 바로 옮긴다. 화면이 통째로 바뀌는 때에 쓴다


class Clip(Strict):
    take: str
    pick: Pick
    seconds: Second
    speed: Annotated[float, Field(ge=0.25, le=16)] | None = None
    views: list[View] = [View()]


class SceneBase(Strict):
    id: Annotated[str, Field(pattern=r"^[a-z0-9_]+$")]
    seconds: Second
    title: str = ""  # [[ ]] 로 감싼 곳이 강조된다
    note: str = ""
    say: list[
        str | tuple[float, str]
    ] = []  # 해설 문장. 자막 파일과 대본이 된다. [초, 문장] 이면 장면의 그때부터 읽는다
    spill: Annotated[float, Field(ge=0, le=4)] = 0  # 해설의 끝이 다음 장면으로 이만큼(초) 넘어가도 된다. 짧은 장면을 이어 붙일 때 쓴다
    step: str = ""
    chapter: str = ""


class Shown(SceneBase):
    """실제 화면이 나오는 장면."""

    marks: Literal["", "cell", "changed"] = ""  # 글을 쓰는 표의 칸을 강조한다. changed 는 고친 칸을 끝까지 남긴다
    preview: bool = False  # 뒤에 나올 장면을 미리 보인다. 화면에 그렇게 적는다


class RowTag(Strict):
    """표의 몇 줄을 묶어 이름표를 단다. 결과를 읽는 시간(hold)에만 보인다."""

    rows: Annotated[list[int], Field(min_length=1)]  # 0이 첫 줄(제목 줄)
    text: str
    at: float = 0  # 결과를 읽기 시작하고 몇 초 뒤에 보일지
    tone: Literal["accent", "planning", "good"] = "accent"


class Spot(Strict):
    """화면의 한 곳을 강조한다. box 는 원본 좌표다. app 의 창이 앞에 있을 때만 보인다."""

    at: float  # 장면이 시작하고 몇 초 뒤부터
    until: float
    app: str  # 기록에 적힌 창의 이름
    box: Box4


class ScreenDemo(Shown):
    component: Literal["ScreenDemo"]
    take: str
    pick: Pick
    speed: Annotated[float, Field(ge=0.25, le=16)] | None = None  # 비우면 길이에 맞춰 고른다
    plan: Annotated[float, Field(ge=0, le=6)] = 0  # 앞의 판단 시간을 몇 초 보일지
    hold: Annotated[float, Field(ge=0, le=10)] = 0.6  # 끝난 뒤 결과를 읽을 시간
    views: Annotated[list[View], Field(min_length=1)] = [View()]
    tech: list[str] = []
    tags: list[RowTag] = []
    spots: list[Spot] = []
    aside: str = ""  # 옆에 모델이 보낸 값을 크게 보인다. 여기에는 그 제목을 적는다


class ComputerUseIntro(Shown):
    component: Literal["ComputerUseIntro"]
    lead: str = ""
    name: str
    tail: str = ""
    sub: str = ""
    hero: Literal["name", "lead"] = "name"  # 어느 줄을 가장 크게 쓸지. 세로 화면은 늘 name 이다
    clips: list[Clip] = []


class Node(Strict):
    title: str
    text: str = ""
    items: list[str] = []
    by: str = ""  # 누가 만든 것인지. 비우면 적지 않는다
    own: bool = False  # 직접 만든 부분은 강조색으로 두른다


class AgentArchitecture(SceneBase):
    component: Literal["AgentArchitecture"]
    nodes: Annotated[list[Node], Field(min_length=2, max_length=6)]
    back: tuple[int, int] | None = None  # 되돌아가는 화살표 (어디에서, 어디로)
    back_text: str = ""
    legend: list[tuple[str, bool]] = []


class RequestCard(SceneBase):
    component: Literal["RequestCard"]
    take: str
    pick: list[str] = []  # 이 낱말이 든 줄만 보인다. 비우면 요청 전체
    mark: list[str] = []


class ResultComparison(SceneBase):
    component: Literal["ResultComparison"]
    before: str
    before_at: Pick
    after: str
    after_at: Pick
    labels: tuple[str, str]
    values: tuple[str, str]
    items: list[tuple[str, str]] = []  # (항목, 달라진 만큼)


class VerificationReport(SceneBase):
    component: Literal["VerificationReport"]
    take: str
    heading: str
    grades: list[tuple[str, str]] = []  # (채점 이름, 보일 이름)
    grade_heading: str = ""
    misses: dict[str, str] = {}  # 채점에서 떨어진 항목을 쉬운 말로


class Fact(Strict):
    title: str
    text: str = ""
    by: str = ""
    own: bool = False


class FeatureList(SceneBase):
    component: Literal["FeatureList"]
    items: Annotated[list[Fact], Field(min_length=1, max_length=10)]
    columns: Literal[1, 2] = 1


class Metric(Strict):
    label: str
    value: str
    text: str = ""


class ExecutionMetrics(SceneBase):
    component: Literal["ExecutionMetrics"]
    items: Annotated[list[Metric], Field(min_length=1, max_length=4)]
    small: str = ""


class ComputerUseOutro(SceneBase):
    component: Literal["ComputerUseOutro"]
    message: str = ""
    small: str = ""


class About(Strict):
    by: str  # 만든 곳
    text: str


class ModelCards(SceneBase):
    component: Literal["ModelCards"]
    about: dict[str, About]  # 모델 ID → 소개. 시험하지 않은 모델의 소개는 나오지 않는다
    small: str = ""


class SplitScreen(SceneBase):
    component: Literal["SplitScreen"]
    case: str  # 촬영 이름은 '모델 ID.시험'이다
    pick: Pick | None = None  # 비우면 맡긴 때부터 마칠 때까지. 이때는 모든 칸이 같은 배속이다
    speed: Annotated[float, Field(ge=0.25, le=32)] | None = None
    hold: Annotated[float, Field(ge=0, le=10)] = 1.5  # 가장 늦은 칸까지 끝난 뒤 보일 시간
    views: Annotated[list[View], Field(min_length=1)] = [View()]


class ModelChart(SceneBase):
    component: Literal["ModelChart"]
    metrics: Annotated[list[str], Field(min_length=1, max_length=2)]
    small: str = ""


class ModelTable(SceneBase):
    component: Literal["ModelTable"]
    rows: Annotated[list[str], Field(min_length=1, max_length=8)]
    small: str = ""


class DataCard(Strict):
    """3D 로 펼쳐지는 값 하나. 값은 {필드} 로 적는다."""

    label: str
    value: str
    text: str = ""
    tone: Literal["accent", "planning", "good", "wait"] = "accent"


class FlowStep(Strict):
    """구조를 설명할 때 밝아지는 자리."""

    at: Annotated[float, Field(ge=0)]  # 장면이 시작하고 몇 초 뒤에
    what: Literal["ask", "model", "hub", "app", "check"]
    text: str


class Scene3D(SceneBase):
    """filmkit3d 가 Blender 로 그리는 장면. 물체와 카메라의 움직임은 scene 이 정한다."""

    component: Literal["Scene3D"]
    scene: Literal["laptop", "unfold", "models", "flow", "enter", "tables", "grader", "bars", "logo"]
    take: str = ""  # 물체의 화면에 보일 녹화
    pick: Pick | None = None
    speed: Annotated[float, Field(ge=0.25, le=16)] | None = None
    drawn: Second | None = None  # 3D 를 그려 두는 길이. 장면은 그 앞부분만 쓴다. 해설에 맞춰 seconds 를 줄여도 다시 그리지 않는다
    leave: bool = False  # enter 를 거꾸로. 화면에서 빠져나온다
    about: dict[str, About] = {}  # models
    cards: Annotated[list[DataCard], Field(max_length=4)] = []  # unfold
    steps: Annotated[list[FlowStep], Field(max_length=6)] = []  # flow
    sheets: Annotated[list[str], Field(max_length=6)] = []  # tables
    items: Annotated[list[str], Field(max_length=6)] = []  # grader
    sweep: Annotated[float, Field(ge=0)] = 0  # grader 가 문서를 다 훑는 때(초). 0 이면 길이에 맞춘다
    metric: str = ""  # bars
    small: str = ""

    @model_validator(mode="after")
    def enough(self) -> "Scene3D":
        """장면마다 꼭 있어야 하는 것."""
        need = {"models": "about", "unfold": "cards", "tables": "sheets", "grader": "items", "bars": "metric"}.get(self.scene)
        if need and not getattr(self, need):
            raise ValueError(f"{self.scene} 장면에는 {need} 가 있어야 합니다")
        if self.scene in ("laptop", "unfold", "flow", "enter", "grader") and not (self.take and self.pick):
            raise ValueError(f"{self.scene} 장면에는 화면에 보일 take 와 pick 이 있어야 합니다")
        if self.drawn and self.drawn < self.seconds:
            raise ValueError(f"그려 두는 길이(drawn {self.drawn:g}초)가 장면(seconds {self.seconds:g}초)보다 짧습니다")
        return self


Scene = Annotated[
    ScreenDemo | ComputerUseIntro | AgentArchitecture | RequestCard | ResultComparison | VerificationReport
    | FeatureList | ExecutionMetrics | ComputerUseOutro | ModelCards | SplitScreen | ModelChart | ModelTable
    | Scene3D,
    Field(discriminator="component"),
]  # fmt: skip


class Film(Strict):
    title: str  # 유튜브 제목
    suffix: str  # 파일 이름 뒤에 붙는 말
    final: Annotated[str, Field(pattern=r"^[A-Za-z0-9_]*$")] = ""  # 내보낼 때의 파일 이름. 비우면 따로 내보내지 않는다
    layout: str = ""  # 비우면 영상의 이름과 같은 레이아웃
    length: tuple[float, float] | None = None  # 목표 길이. 비우면 레이아웃의 것을 쓴다
    steps: list[str] = []
    scenes: Annotated[list[Scene], Field(min_length=1)]
    intro: list[str] = []  # 설명란의 앞부분
    tags: list[str] = []

    @model_validator(mode="after")
    def tidy(self) -> "Film":
        ids = [s.id for s in self.scenes]
        if twice := {i for i in ids if ids.count(i) > 1}:
            raise ValueError(f"id 가 겹칩니다: {', '.join(sorted(twice))}")
        if lost := {s.step for s in self.scenes if s.step} - set(self.steps):
            raise ValueError(f"steps 에 없는 단계입니다: {', '.join(sorted(lost))}")
        return self


class Thumb(Strict):
    """썸네일로 쓸 3D 그림. 문구가 없는 것과 있는 것을 함께 만든다."""

    film: Literal["preview", "shorts", "demo", "portfolio"]
    scene: str  # 그 영상에 있는 3D 장면의 id
    at: Annotated[float, Field(ge=0)]  # 장면의 몇 초
    words: str  # [[ ]] 로 감싼 곳이 강조된다
    box: Box4  # 문구가 놓이는 자리. 1920×1080 으로 잰다


class CoverPane(Strict):
    """썸네일에 넣는 실제 화면. 영상과 같은, 이미 가린 녹화에서 꺼낸다."""

    take: str
    at: Annotated[float, Field(ge=0)]  # 요청하고 몇 초 뒤의 화면
    box: Box4  # 원본에서 잘라 낼 자리. 칸의 비율에 맞게 가운데를 쓴다
    name: bool = True  # 모델 이름을 적는다


class Cover(Strict):
    """실제 화면과 큰 글자로 만드는 썸네일(1280×720)."""

    file: Annotated[str, Field(pattern=r"^[A-Za-z0-9_]+$")]
    words: Annotated[list[str], Field(min_length=1, max_length=3)]  # 한 줄씩. [[ ]] 로 감싼 곳이 노란색이다
    place: Literal["top", "left"] = "top"  # 글이 놓이는 쪽
    panes: Annotated[list[CoverPane], Field(min_length=1, max_length=2)]


class Tech(Strict):
    name: str
    by: str
    own: bool = False


class Voice(Strict):
    """해설 목소리. 음성은 이 도구가 만들지 않는다. voice.py 가 문장을 적어 주면 밖의 음성 도구가 만든다."""

    notice: str  # 설명란에 적는 말. AI 음성이라는 것을 밝힌다
    tool: dict[str, Any] = {}  # 음성 도구에 그대로 넘기는 값
    fastest: Annotated[float, Field(ge=1, le=1.3)] = 1.12  # 자리가 모자랄 때 어디까지 빠르게 할지


class Episode(Strict):
    name: str
    output: Annotated[str, Field(pattern=r"^[A-Za-z0-9_]+$")]
    version: Annotated[str, Field(pattern=r"^v\d+$")]
    out: str
    store: str = ""  # 판이 바뀌어도 다시 쓰는 것(3D 프레임, 음성, 검사 결과)을 두는 곳. 비우면 out 에 둔다
    template: str = ""  # 여러 편이 함께 쓰는 설정. 여기에 적은 것이 그 위에 얹힌다(shared)
    words: dict[str, str] = {}  # 공통 문구의 {이름} 에 넣을 이 편의 말. 예: app
    adapter: str
    source: dict[str, Any]
    project: str
    brand: str
    model: str
    theme: str = "cavalier"
    tech: dict[str, Tech] = {}
    notices: list[str] = []  # 설명란에 남기는 안내
    voices: dict[Annotated[str, Field(pattern=r"^\w+$")], Voice] = {}
    sounds: bool = False  # 해설을 얹을 때 효과음도 넣는다
    aloud: dict[str, str] = {}  # 소리 내어 읽을 때만 바꾸는 말. 화면의 자막은 그대로다
    films: dict[Literal["preview", "shorts", "demo", "portfolio"], Film]
    thumbs: Annotated[list[Thumb], Field(max_length=6)] = []
    covers: Annotated[list[Cover], Field(max_length=6)] = []


# ── 읽기 ─────────────────────────────────────────────────────

SAID = {
    "missing": "꼭 있어야 하는 항목이 없습니다", "extra_forbidden": "모르는 항목입니다. 이름이 맞는지 보세요",
    "string_pattern_mismatch": "모양이 맞지 않습니다", "greater_than": "0보다 커야 합니다", "union_tag_invalid": "없는 구성 요소입니다",
    "union_tag_not_found": "component 가 없습니다", "literal_error": "쓸 수 없는 값입니다", "float_parsing": "숫자여야 합니다",
    "int_parsing": "정수여야 합니다", "int_from_float": "정수여야 합니다", "string_type": "글이어야 합니다", "list_type": "목록이어야 합니다",
}  # fmt: skip


def _once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """JSON 은 같은 항목을 두 번 적어도 말없이 뒤의 것만 쓴다."""
    names = [k for k, _ in pairs]
    if twice := {k for k in names if names.count(k) > 1}:
        near = dict(pairs).get("id") or dict(pairs).get("name") or names[0]
        raise Bad(f"같은 항목을 두 번 적었습니다: {', '.join(sorted(twice))} (‘{near}’ 근처)")
    return dict(pairs)


def _json(path: Path) -> Any:
    if not path.exists():
        near = sorted(p.stem for p in path.parent.glob("*.json"))
        raise Bad(f"설정 파일이 없습니다: {path.name} (있는 것: {', '.join(near) or '없음'})")
    try:
        return json.loads(path.read_text("utf-8"), object_pairs_hook=_once)
    except Bad as e:
        raise Bad(f"{path.name}: {e}") from None
    except json.JSONDecodeError as e:
        raise Bad(f"{path.name} {e.lineno}번째 줄: JSON 문법이 틀렸습니다.") from None


def shared(path: Path, d: dict[str, Any]) -> dict[str, Any]:
    """공통 템플릿 위에 이 편의 설정을 얹는다. {"use": 이름} 인 장면은 공통 장면에서 적은 항목만 바꾼 것이다."""
    if not d.get("template"):
        return d
    base = _json((path.parent / d["template"]).resolve())
    scenes, films = base.pop("scenes", {}), {}
    for name, film in d.get("films", {}).items():
        rows = []
        for s in film.get("scenes", []):
            if "use" in s:
                if s["use"] not in scenes:
                    raise Bad(f"{path.name} films.{name}: 공통 템플릿에 없는 장면입니다: {s['use']} (있는 것: {', '.join(scenes)})")
                s = {"id": s["use"]} | scenes[s["use"]] | {k: v for k, v in s.items() if k != "use"}
            rows.append(s)
        films[name] = film | {"scenes": rows}
    both = {k: base[k] | d[k] for k in base.keys() & d.keys() if isinstance(base[k], dict) and isinstance(d[k], dict)}
    return base | d | both | {"films": films}


def _read(path: Path, shape: type[BaseModel]) -> Any:
    d = _json(path)
    try:
        return shape.model_validate(shared(path, d) if shape is Episode else d)
    except ValidationError as e:
        rows = []
        for x in e.errors():
            where = ".".join(str(p) for p in x["loc"])
            why = SAID.get(x["type"]) or str(x["msg"]).removeprefix("Value error, ")
            rows.append(f"  {where}: {why}" + (f" (적힌 값: {x['input']!r:.60})" if x["type"] != "missing" else ""))
        raise Bad(f"{path.name} 설정이 잘못됐습니다.\n" + "\n".join(rows[:8])) from None


def texts(x: Any) -> list[str]:
    """설정 안의 모든 문구."""
    if isinstance(x, str):
        return [x]
    if isinstance(x, BaseModel):
        return [s for k in type(x).model_fields for s in texts(getattr(x, k))]
    if isinstance(x, dict):
        return [s for v in x.values() for s in texts(v)]
    return [s for v in x for s in texts(v)] if isinstance(x, list | tuple) else []


def fill(x: Any, fields: dict[str, str]) -> Any:
    """{필드} 를 기록에서 읽은 값으로 바꾼다."""
    if isinstance(x, str):

        def one(m: re.Match[str]) -> str:
            if m[1] not in fields:
                raise Bad(f"기록에 없는 값을 문구가 찾습니다: {{{m[1]}}} (문구: {x})")
            return fields[m[1]]

        return FIELD.sub(one, x)
    if isinstance(x, BaseModel):
        return x.model_copy(update={k: fill(getattr(x, k), fields) for k in type(x).model_fields})
    if isinstance(x, dict):
        return {k: fill(v, fields) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return type(x)(fill(v, fields) for v in x)
    return x


class Show:
    """한 에피소드를 만드는 데 필요한 모든 것."""

    def __init__(self, episode: str, style: str | None = None, rehearse: bool = False) -> None:
        """rehearse 면 녹화 대신 도형으로 그린 가상 자료를 쓰고, 다른 폴더에 만든다. 촬영 전에 자리와 문구를 본다."""
        path = Path(episode)
        path = path if path.suffix == ".json" else HOME / "episodes" / f"{episode}.json"
        self.path, self.style = path.resolve(), style
        self.episode: Episode = _read(self.path, Episode)
        self.rehearse = rehearse
        if rehearse:
            changed = {"source": self.episode.source | {"rehearse": True}, "out": f"../layout-test/{self.path.stem}", "store": ""}
            self.episode = self.episode.model_copy(update=changed)
        self.theme: Theme = _read(HOME / "templates/themes" / f"{style or self.episode.theme}.json", Theme)
        self.layouts: dict[str, Layout] = {
            k: _read(HOME / "templates/layouts" / f"{f.layout or k}.json", Layout) for k, f in self.episode.films.items()
        }
        for what in map(str, (self.episode.out, self.episode.store, self.episode.template, self.episode.adapter, *self.episode.source.values())):
            if re.match(r"^([A-Za-z]:|[\\/~])", what):
                raise Bad(
                    f"{self.path.name}: 이 PC 에만 있는 절대 경로는 적지 않습니다. 설정 파일에서 잰 경로로 적어 주세요. ({what})"
                )
        for name, film in self.episode.films.items():
            for s in [*texts(film.scenes), *film.intro, film.title, *self.episode.words.values()]:
                if m := MEASURED.search(FIELD.sub("", s)):
                    raise Bad(
                        f"{self.path.name} films.{name}: 측정값을 직접 적지 말고 필드로 적어 주세요. ‘{m[0]}’ (문구: {s})"
                    )
            for scene in film.scenes:
                if lost := set(getattr(scene, "tech", [])) - set(self.episode.tech):
                    raise Bad(f"{self.path.name} {scene.id}: tech 에 없는 기술입니다: {', '.join(lost)}")
        self.out = (self.path.parent / self.episode.out).resolve()
        self.store = (self.path.parent / self.episode.store).resolve() if self.episode.store else self.out
        self.material: Material = self._load()

    def _load(self) -> Material:
        where = (self.path.parent / self.episode.adapter).resolve()
        if not where.exists():
            raise Bad(f"{self.path.name}: 어댑터 파일이 없습니다: {self.episode.adapter}")
        spec = importlib.util.spec_from_file_location(f"adapter_{where.parent.name}", where)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        try:
            m: Material = module.load(self.episode.source, self.path.parent)
        except LookupError as e:
            raise Bad(f"촬영 자료를 읽지 못했습니다. {e}") from None
        if self.rehearse and not m.mark:
            raise Bad(f"{self.path.name}: 이 에피소드의 어댑터는 가상 자료를 만들지 못합니다.")
        e = self.episode
        own = {"model": e.model, "project": e.project, "brand": e.brand} | e.words
        m.fields = {k: fill(v, m.fields) for k, v in own.items()} | m.fields  # 이 편의 말에도 기록의 값을 끼울 수 있다
        return m

    def length(self, target: str) -> tuple[float, float]:
        """목표 길이. 영상에 적은 것이 없으면 레이아웃의 것이다."""
        return self.episode.films[target].length or self.layouts[target].seconds

    def film(self, target: str) -> Film:
        """문구에 값을 끼운 영상 하나."""
        if target not in self.episode.films:
            raise Bad(f"{self.path.name} 에는 {target} 영상이 없습니다.")
        return fill(self.episode.films[target], self.material.fields)
