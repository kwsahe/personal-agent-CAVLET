"""Microsoft Excel 을 다루는 도구(docs/adr/0020). 표 한 덩어리나 여러 자리의 모양을 한 번의 행동으로 부탁받는다.

무엇을 어디에 쓸지, 어떤 식으로 셈할지는 모델이 정하고, 실제로 누르고 치는 일은 app/host/excel.py 가 한다. 특정한
문서를 위한 도구가 아니고, 값을 대신 셈하거나 틀린 곳을 짚어 주지 않는다. 문서는 시험 폴더 안의 excel 폴더에만 두고,
비서가 만들지 않은 파일은 덮어쓰지 않는다.
"""

import re
import unicodedata
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BeforeValidator, Field, field_validator, model_validator

from app.core.policy import Decision
from app.host.cells import BAD_SHEET, ROWS, Area, areas, quoted
from app.tools import desktop, windows, xlsx
from app.tools.base import Args, Tool, ToolContext, ToolResult, fail
from app.tools.papers import Kind

KIND = Kind("excel", ".xlsx", "통합 문서")
READ_CELLS = 600  # 한 번에 읽는 칸
SHOWN_CELLS = 200  # 화면에 보이는 글은 한 칸씩 물어야 해서 더 적게
WRITE_CELLS, WRITE_CHARS = 400, 5000  # 실제로 치는 글자다. 한 번에 1분 남짓 걸리는 만큼

# 밖으로 나가거나 다른 프로그램을 부르는 식. 함수는 괄호 없이 이름만 넘겨도(MAP, LET) 불린다. 뒤의 ! 는 시트 이름이다
_OUTSIDE = re.compile(
    r"\b(WEBSERVICE|FILTERXML|HYPERLINK|IMAGE|RTD|CALL|REGISTER(\.ID)?|EXEC|STOCKHISTORY|COPILOT|PY|CUBE\w+)(?![\w.!$])",
    re.I,
)
_ELSEWHERE = re.compile(r"\||\[[^\]]*\.xl\w*\]|\\\\|[A-Za-z]:\\", re.I)  # 다른 프로그램, 다른 파일, 폴더
_SPOKEN = re.compile(
    r"('(?:[^']|'')*')|\"[^\"]*\""
)  # 작은따옴표는 시트 이름, 큰따옴표는 글. 왼쪽부터 함께 읽어야 서로를 끊지 않는다


def reaches_out(cell: str) -> bool:
    """칸에 치면 밖으로 나가는 식인지. 전각 글자로 적은 식도 Excel 이 식으로 알 수 있어 함께 본다."""
    for x in (cell.lstrip(), unicodedata.normalize("NFKC", cell).lstrip()):
        if x[:1] in ("=", "+", "-", "@"):
            named = _SPOKEN.sub(lambda m: m[1] or " ", x)
            if _ELSEWHERE.search(named) or _OUTSIDE.search(_SPOKEN.sub(" ", x)):
                return True
    return False


def _address(v: str) -> str:
    return Area.parse(v).address


def _text(v: Any) -> Any:
    """모델은 수를 수로 적기도 한다. 칠 글로 바꾼다."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, int | float):
        return f"{v:.15g}"
    return v.replace("\r\n", "\n").replace("\t", " ") if isinstance(v, str) else v


def _sheet_name(v: str) -> str:
    v = v.strip()
    if not v or len(v) > 31 or BAD_SHEET.search(v) or v[0] == "'" or v[-1] == "'":
        raise ValueError(r"시트 이름은 31자까지이고 \ / ? * [ ] : 는 쓸 수 없습니다.")
    return v


Address = Annotated[str, AfterValidator(_address)]
Cell = Annotated[str, BeforeValidator(_text), Field(max_length=2000)]
NewSheet = Annotated[str, AfterValidator(_sheet_name)]
Sheet = Annotated[str | None, Field(description="시트 이름. 비우면 지금 시트")]
Color = Annotated[str, Field(pattern=r"^(#[0-9A-Fa-f]{6})?$"), AfterValidator(str.upper)]


# ── 입력 ────────────────────────────────────────────────────


class Part(Args):
    sheet: Sheet = None
    range: Address = Field(description="예: A1:F20")
    show: Literal["values", "formulas", "shown"] = Field(
        default="values", description="values=값, formulas=칸에 적힌 식, shown=서식을 입혀 화면에 보이는 글"
    )


class ReadArgs(Args):
    parts: list[Part] = Field(
        default=[],
        max_length=12,
        description=f"비우면 시트와 차트의 목록. 한 번에 모두 더해 {READ_CELLS}칸(shown 은 {SHOWN_CELLS}칸)까지. "
        "넘으면 앞에서부터 읽고 나머지는 not_read 로 알린다",
    )

    @model_validator(mode="after")
    def _size(self) -> "ReadArgs":
        if self.parts and not fit([p.model_dump() for p in self.parts])[0]:
            raise ValueError(f"한 번에 {READ_CELLS}칸(shown 은 {SHOWN_CELLS}칸)까지 읽습니다. 열을 나누세요.")
        return self


def fit(parts: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """한도 안에서 앞에서부터 읽을 자리와 남는 자리. 통째로 거절하면 모델은 호출만 쓰고 아무것도 알지 못한다."""
    now, rest, room, seen = [], [], READ_CELLS, SHOWN_CELLS
    for p in parts:
        area = Area.parse(p["range"])
        rows = min(area.rows, (min(room, seen) if p["show"] == "shown" else room) // area.columns)
        if rows:
            now.append({**p, "range": area.grown(rows, area.columns).address})
            room -= rows * area.columns
            seen -= rows * area.columns * (p["show"] == "shown")
        if rows < area.rows:
            left = Area(area.top + rows, area.left, area.bottom, area.right)
            rest.append({**p, "range": left.address})
    return now, rest


class Block(Args):
    sheet: Sheet = None
    at: Address = Field(description="왼쪽 위 칸. 예: A1")
    values: list[list[Cell]] = Field(min_length=1, description="줄마다 칸의 글. = 로 시작하면 식. 빈 글은 빈칸")
    fill_down_to: int | None = Field(
        default=None, ge=2, le=ROWS, description="마지막에 쓴 줄을 이 줄 번호까지 자동 채우기로 내린다"
    )

    @model_validator(mode="after")
    def _shape(self) -> "Block":
        width, area = len(self.values[0]), Area.parse(self.at)
        if area.size != 1:
            raise ValueError("at 에는 왼쪽 위 칸 하나만 적으세요.")
        if not width or any(len(r) != width for r in self.values):
            raise ValueError("모든 줄의 칸 수가 같아야 합니다.")
        if self.fill_down_to and self.fill_down_to < area.top + len(self.values):
            raise ValueError("fill_down_to 는 마지막에 쓴 줄보다 아래여야 합니다.")
        return self


class WriteArgs(Args):
    blocks: list[Block] = Field(
        min_length=1,
        max_length=20,
        description=f"한 번에 모두 더해 {WRITE_CELLS}칸, {WRITE_CHARS:,}자까지. fill_down_to 로 내린 칸은 세지 않는다",
    )

    @model_validator(mode="after")
    def _size(self) -> "WriteArgs":
        cells = [c for b in self.blocks for r in b.values for c in r]
        if len(cells) > WRITE_CELLS or sum(map(len, cells)) > WRITE_CHARS:
            raise ValueError(
                f"한 번에 {WRITE_CELLS}칸, {WRITE_CHARS:,}자까지 칩니다. 같은 식은 fill_down_to 로 내리세요."
            )
        return self


class Look(Args):
    sheet: Sheet = None
    range: Address = Field(description="A1:F1, 열 전체는 A:C, 줄 전체는 1:3")
    number: str | None = Field(
        default=None, min_length=1, max_length=80, description='표시 형식. 예: #,##0  0.0%  "₩"#,##0'
    )
    bold: bool | None = None
    size: float | None = Field(default=None, ge=6, le=60)
    color: Color | None = Field(default=None, description="글자 색 #RRGGBB")
    fill: Color | None = Field(default=None, description="바탕색 #RRGGBB. 빈 글이면 없앤다")
    align: Literal["left", "center", "right"] | None = None
    wrap: bool | None = None
    merge: bool | None = Field(default=None, description="합치고 가운데로. false 면 나눈다")
    border: bool | None = Field(default=None, description="모든 칸에 가는 테두리")
    width: float | Literal["auto"] | None = Field(default=None, description="열 너비(글자 수) 또는 auto")
    height: float | Literal["auto"] | None = Field(default=None, description="줄 높이(pt) 또는 auto")
    freeze: bool = Field(default=False, description="range 의 첫 칸 위와 왼쪽을 틀 고정")

    @field_validator("width", "height")
    @classmethod
    def _fits(cls, v: Any) -> Any:
        if isinstance(v, float) and not 0 < v <= 255:
            raise ValueError("너비와 높이는 1~255 입니다.")
        return v


class FormatArgs(Args):
    changes: list[Look] = Field(min_length=1, max_length=30)


class SheetArgs(Args):
    do: Literal["add", "rename", "copy", "delete", "show"]
    name: str | None = Field(default=None, description="대상 시트. add 는 이 시트 앞에 넣는다. 비우면 지금 시트")
    new_name: NewSheet | None = Field(default=None, description="add, rename, copy 에서 붙일 이름")

    @model_validator(mode="after")
    def _says(self) -> "SheetArgs":
        if self.do in ("add", "rename", "copy") and not self.new_name:
            raise ValueError("new_name 을 적으세요.")
        if self.do in ("delete", "show") and (self.new_name or not self.name):
            raise ValueError("name 만 적으세요.")
        return self


class LinesArgs(Args):
    sheet: Sheet = None
    range: Address = Field(description="줄은 5:7, 열은 C:D")
    do: Literal["insert", "delete"]

    @field_validator("range")
    @classmethod
    def _whole(cls, v: str) -> str:
        if not re.fullmatch(r"\d+:\d+|[A-Z]+:[A-Z]+", v):
            raise ValueError("줄(5:7)이나 열(C:D) 전체를 적으세요.")
        return v


class Spot(Args):
    sheet: Sheet = None
    range: Address


class CopyArgs(Args):
    source: Spot
    to: Spot = Field(description="왼쪽 위 칸이나, 되풀이해 채울 자리 전체")
    what: Literal["all", "values", "formats"] = Field(default="all", description="values=값만, formats=서식만")


class SortKey(Args):
    column: str = Field(pattern=r"^[A-Za-z]{1,3}$")
    descending: bool = False


class SortArgs(Args):
    sheet: Sheet = None
    range: Address = Field(description="머리글을 뺀 자료 전체")
    keys: list[SortKey] = Field(min_length=1, max_length=3, description="앞에 적은 기준이 먼저다")

    @model_validator(mode="after")
    def _inside(self) -> "SortArgs":
        area = Area.parse(self.range)
        if any(not area.left <= Area.parse(f"{k.column}1").left <= area.right for k in self.keys):
            raise ValueError("기준 열이 range 안에 있어야 합니다.")
        if area.rows == ROWS:  # 열 전체면 머리글까지 섞인다
            raise ValueError("머리글을 뺀 자리를 줄 번호까지 적으세요. 예: A2:F100")
        return self


class FilterArgs(Args):
    sheet: Sheet = None
    range: Address = Field(description="머리글까지 넣은 자료 전체")
    column: str = Field(pattern=r"^[A-Za-z]{1,3}$")
    contains: str | None = Field(default=None, min_length=1, max_length=60, description="이 글이 든 줄만. 비우면 해제")

    @model_validator(mode="after")
    def _inside(self) -> "FilterArgs":
        area = Area.parse(self.range)
        if not area.left <= Area.parse(f"{self.column}1").left <= area.right:
            raise ValueError("거를 열이 range 안에 있어야 합니다.")
        return self


class ConditionArgs(Args):
    sheet: Sheet = None
    range: Address
    rule: Literal[
        "greater", "less", "between", "equal", "contains", "duplicate", "top", "bottom", "above_average",
        "below_average", "data_bar", "color_scale", "clear",
    ]  # fmt: skip
    values: list[Cell] = Field(
        default=[], max_length=2, description="견줄 값이나 = 로 시작하는 식. between 은 둘, top 과 bottom 은 개수"
    )
    look: Literal["red", "yellow", "green"] = "red"

    @model_validator(mode="after")
    def _count(self) -> "ConditionArgs":
        need = {"between": 2, "greater": 1, "less": 1, "equal": 1, "contains": 1, "top": 1, "bottom": 1}.get(
            self.rule, 0
        )
        if len(self.values) != need or not all(self.values):
            raise ValueError(f"{self.rule} 에는 values 를 {need}개 적습니다.")
        return self


class ChartArgs(Args):
    sheet: Sheet = None
    chart: str | None = Field(default=None, description="고칠 차트의 이름. 비우면 새로 만든다")
    source_sheet: Sheet = None
    source: str | None = Field(default=None, description="머리글까지 넣은 자료. 떨어진 열은 A1:A13,C1:C13")
    type: Literal["column", "bar", "line", "pie", "doughnut"] | None = None
    title: str | None = Field(default=None, min_length=1, max_length=100)
    at: Address | None = Field(default=None, description="새 차트의 왼쪽 위가 놓일 칸")
    size_cm: list[float] | None = Field(default=None, min_length=2, max_length=2, description="[너비, 높이]")
    delete: bool = False

    @field_validator("source")
    @classmethod
    def _source(cls, v: str | None) -> str | None:
        return v and ",".join(a.address for a in areas(v))

    @model_validator(mode="after")
    def _says(self) -> "ChartArgs":
        if self.chart is None and not (self.source and self.type and self.at) or self.chart is None and self.delete:
            raise ValueError("새 차트에는 source, type, at 이 있어야 합니다.")
        if self.chart and self.at:
            raise ValueError("있는 차트는 옮기지 않습니다. at 은 새 차트에만 씁니다.")
        if self.size_cm and not all(3 <= x <= 40 for x in self.size_cm):
            raise ValueError("차트의 너비와 높이는 3~40cm 입니다.")
        return self


class NameArgs(Args):
    name: str = Field(description="폴더 없이 이름만. 예: 이름.xlsx")

    @field_validator("name")
    @classmethod
    def _trim(cls, v: str) -> str:
        v = v.strip()
        return v if "." in v else f"{v}.xlsx"


# ── 위험 판정 ────────────────────────────────────────────────


def _judge_cells(cells: list[str], c: ToolContext) -> Decision:
    for x in cells:
        if reaches_out(x):
            why = "다른 파일이나 인터넷, 다른 프로그램을 부르는 식은 쓰지 않습니다. 이 통합 문서 안의 칸만 쓰세요."
            return windows._block(why, "OUTSIDE_FORMULA")
    return KIND.judge_words(cells, c)


async def _assess_write(a: WriteArgs, c: ToolContext) -> Decision:
    return _judge_cells([x for b in a.blocks for r in b.values for x in r if x], c)


async def _assess_condition(a: ConditionArgs, c: ToolContext) -> Decision:
    return _judge_cells(a.values, c)


async def _assess_title(a: ChartArgs, c: ToolContext) -> Decision:
    return KIND.judge_words([a.title or ""], c)


async def _assess_name(a: SheetArgs, c: ToolContext) -> Decision:
    return KIND.judge_words([a.new_name or ""], c)


async def _assess_filter(a: FilterArgs, c: ToolContext) -> Decision:
    return KIND.judge_words([a.contains or ""], c)


async def _assess_save(a: NameArgs, c: ToolContext) -> Decision:
    return await KIND.judge_save(a.name, c)


async def _assess_open(a: NameArgs, c: ToolContext) -> Decision:
    return KIND.judge_open(a.name, c)


# ── 도구 ────────────────────────────────────────────────────

# 도중에 사용자가 멈추면 어디까지 했는지 모델은 모른다. 이어 갈 때 볼 말이고 사용자 화면에는 나오지 않는다
CUT = "하던 일이 도중에 끊겼습니다. excel_read 로 그 자리를 보고, 빠진 것만 이어서 하세요."


def _tool(do: str) -> Any:
    """받은 입력을 그대로 제어 프로세스의 일로 넘긴다."""

    async def run(a: Args, c: ToolContext, d: Any) -> ToolResult:
        KIND.known(c)
        c.memo["resume"] = CUT
        # do 는 제어 코드의 일 이름이고 range 는 파이썬의 이름이라 바꿔 넘긴다
        args = {{"do": "act", "range": "where"}.get(k, k): v for k, v in a.model_dump().items()}
        return desktop._result(await d.excel(c.turn, do, **args), c, do, args)

    return desktop._tool(run)


async def _read(a: ReadArgs, c: ToolContext, d: Any) -> ToolResult:
    KIND.known(c)
    now, rest = fit([p.model_dump() for p in a.parts])
    out = await d.excel(c.turn, "read", parts=now)
    if rest:
        out["not_read"] = [f"{quoted(p['sheet'])}!{p['range']}" if p["sheet"] else p["range"] for p in rest]
        out["hint"] = (
            f"한 번에 {READ_CELLS}칸(shown 은 {SHOWN_CELLS}칸)까지만 읽었습니다. not_read 는 아직 읽지 않았습니다."
        )
    return desktop._result(out, c, "read", a.model_dump())


async def _chart(a: ChartArgs, c: ToolContext, d: Any) -> ToolResult:
    KIND.known(c)
    c.memo["resume"] = CUT
    want = a.model_dump()
    return desktop._result(
        await d.excel(c.turn, "chart", chart=want.pop("chart"), want=want), c, "chart", a.model_dump()
    )


async def _save(a: NameArgs, c: ToolContext, d: Any) -> ToolResult:
    KIND.known(c)
    path = KIND.place(c.task_id) / a.name
    out = await d.excel(c.turn, "save", path=str(path), again=c.memo.get("again", False))
    try:
        out["saved_file"] = xlsx.summary(path)  # Excel 의 말이 아니라 저장된 파일을 따로 읽은 것이다
    except (xlsx.NotXlsx, OSError) as e:
        return fail("NOT_XLSX", f"저장은 됐지만 파일을 읽어 확인하지 못했습니다: {e}")
    return desktop._result(out, c, "save", a.name)


async def _open(a: NameArgs, c: ToolContext, d: Any) -> ToolResult:
    KIND.known(c)
    return desktop._result(await d.excel(c.turn, "open", path=str(KIND.place(c.task_id) / a.name)), c, "open", a.name)


def _make(name: str, about: str, args: type[Args], run: Any, assess: Any = None) -> Tool:
    more = {"assess": assess} if assess else {}
    return Tool(name, about, args, run, "gui", "MEDIUM", **more)


TOOLS = [
    Tool(
        "excel_read",
        "열어 둔 통합 문서를 읽는다. 처음에는 parts 를 비워 시트와 쓰인 범위를 본다. 줄 번호와 열 글자가 붙는다. "
        '따옴표로 묶인 것("1200", "2026-01-05")은 수나 날짜가 아니라 글로 들어 있는 값이다.',
        ReadArgs,
        desktop._tool(_read),
        "gui",
    ),
    _make(
        "excel_write",
        "칸에 값과 식을 쓴다. 여러 자리를 한 번에 적는다. 같은 식은 첫 줄만 쓰고 fill_down_to 로 내린다. "
        "그러면 상대 참조가 줄마다 바뀌고 $ 를 붙인 참조는 그대로다. 결과의 rows 는 쓴 뒤에 Excel 이 셈한 값이다.",
        WriteArgs,
        _tool("write"),
        _assess_write,
    ),
    _make(
        "excel_format", "칸의 표시 형식, 글꼴, 색, 맞춤, 너비를 바꾼다. 적은 것만 바뀐다.", FormatArgs, _tool("format")
    ),
    _make(
        "excel_sheet",
        "시트를 넣고, 이름을 바꾸고, 복사하고, 지우고, 앞으로 연다.",
        SheetArgs,
        _tool("sheet"),
        _assess_name,
    ),
    _make("excel_rows", "줄이나 열을 통째로 끼워 넣거나 지운다. 아래나 오른쪽이 밀린다.", LinesArgs, _tool("lines")),
    _make("excel_copy", "칸을 복사해 붙여넣는다. 식의 상대 참조는 옮긴 만큼 바뀐다.", CopyArgs, _tool("copy")),
    _make("excel_sort", "자료를 정렬한다.", SortArgs, _tool("sort")),
    _make("excel_filter", "글이 든 줄만 남기고 나머지를 숨긴다.", FilterArgs, _tool("filter"), _assess_filter),
    _make(
        "excel_condition",
        "조건부 서식을 넣는다. red, yellow, green 은 바탕과 글자의 색이다.",
        ConditionArgs,
        _tool("condition"),
        _assess_condition,
    ),
    _make(
        "excel_chart",
        "Excel 차트를 만들거나 고친다. 첫 열은 항목 이름, 첫 줄은 계열 이름이 된다.",
        ChartArgs,
        desktop._tool(_chart),
        _assess_title,
    ),
    _make(
        "excel_save",
        "열어 둔 통합 문서를 시험 폴더에 저장한다. 있는 이름은 덮어쓰지 못하니 고친 문서는 새 이름으로 저장한다.",
        NameArgs,
        desktop._tool(_save),
        _assess_save,
    ),
    _make(
        "excel_open",
        "시험 폴더에 있는 통합 문서를 연다. 이름만 적으면 되고 Excel 이 꺼져 있으면 함께 켠다. "
        "그런 이름이 없으면 있는 문서를 알려 준다.",
        NameArgs,
        desktop._tool(_open),
        _assess_open,
    ),
]
