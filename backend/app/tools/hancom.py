"""한컴오피스 한글을 다루는 도구(docs/adr/0016). 문단 여러 개나 표 하나를 한 번의 행동으로 부탁받는다.

무엇을 어떤 모양으로 쓸지는 모델이 정하고, 실제로 누르고 치는 일은 app/host/hancom.py 가 한다. 특정한 문서를 위한
도구가 아니다. 문서는 시험 폴더 안의 hancom 폴더에만 두고, 이미 있는 파일은 덮어쓰지 않는다. 비서가 만든 문서를
같은 이름으로 다시 저장할 때만 사용자에게 묻고 한다.
"""

from pathlib import Path
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.core.policy import ALLOW, Decision
from app.host.apps import APPS
from app.memory.store import SensitiveContent, check_sensitive
from app.tools import desktop, files, hwpx, windows
from app.tools.base import Args, Tool, ToolContext, ToolResult, fail
from app.tools.ui_driver import UiError

FOLDER = "hancom"
Align = Literal["justify", "left", "center", "right"]


def place(task_id: str) -> Path:
    """이 작업이 한글 문서를 두는 폴더."""
    d = windows.folder(task_id) / FOLDER
    d.mkdir(exist_ok=True)
    return d


# ── 입력 ────────────────────────────────────────────────────


class Paragraph(Args):
    text: str = Field(max_length=2000)
    size: float = Field(default=10, ge=6, le=60, description="글자 크기(pt)")
    bold: bool = False
    align: Align = "justify"


class WriteArgs(Args):
    paragraphs: list[Paragraph] = Field(min_length=1, max_length=60)
    after: str | None = Field(default=None, pattern=r"^p\d+$", description="이 문단 바로 뒤에 쓴다. 비우면 끝에 쓴다")

    @model_validator(mode="after")
    def _lines(self) -> "WriteArgs":
        """줄바꿈이 든 글은 문단을 나눈다. 한글에서도 Enter 는 새 문단이다."""
        self.paragraphs = [
            p.model_copy(update={"text": line}) for p in self.paragraphs for line in p.text.splitlines() or [""]
        ]
        return self


class TableArgs(Args):
    rows: list[list[str]] = Field(min_length=1, max_length=40, description="줄마다 칸의 글. 모든 줄의 칸 수가 같다")
    header: bool = Field(default=True, description="첫 줄은 머리글이다. 굵게, 가운데로 맞춘다")
    total: bool = Field(default=False, description="마지막 줄은 합계다. 굵게 한다")
    align: list[Align] = Field(default=[], description="열마다 맞춤. 숫자나 금액은 right 가 읽기 좋다")
    size: float = Field(default=10, ge=6, le=60, description="글자 크기(pt)")
    after: str | None = Field(default=None, pattern=r"^p\d+$", description="이 문단 바로 뒤에 넣는다. 비우면 끝에")

    @model_validator(mode="after")
    def _square(self) -> "TableArgs":
        width = len(self.rows[0])
        if not 1 <= width <= 10 or any(len(r) != width for r in self.rows):
            raise ValueError("모든 줄의 칸 수가 같아야 하고, 한 줄은 10칸까지입니다.")
        if self.align and len(self.align) != width:
            raise ValueError(f"align 은 열마다 하나씩, {width}개를 적거나 비우세요.")
        self.rows = [[c.replace("\t", " ").strip() for c in r] for r in self.rows]  # 표에서 탭은 다음 칸으로 간다
        return self


class Change(Args):
    target: str = Field(
        pattern=r"^(p\d+|t\d+r\d+c\d+)$", description="p3 은 셋째 문단, t1r2c3 은 첫 표의 2째 줄 3째 칸"
    )
    text: str | None = Field(default=None, max_length=2000, description="새 글. 모양만 바꾸려면 비운다")
    replace_only: str | None = Field(default=None, min_length=1, description="한 번만 나오는 이 글만 text 로 바꾼다")
    size: float | None = Field(default=None, ge=6, le=60)
    bold: bool | None = None
    align: Align | None = None
    delete: bool = Field(default=False, description="문단을 통째로 지운다. 칸에는 쓰지 못한다")

    @model_validator(mode="after")
    def _says(self) -> "Change":
        looks = (self.size, self.bold, self.align)
        if self.delete:
            if self.target[0] == "t" or self.text is not None or any(x is not None for x in looks):
                raise ValueError("delete 는 문단에만, 다른 것과 함께 쓰지 않습니다.")
        elif self.text is None and (self.replace_only or all(x is None for x in looks)):
            raise ValueError("text 나 바꿀 모양(size, bold, align)을 적으세요.")
        if self.text and "\n" in self.text and self.target[0] == "p":
            raise ValueError("문단을 늘리려면 hancom_write 를 after 와 함께 쓰세요.")
        return self


class EditArgs(Args):
    changes: list[Change] = Field(min_length=1, max_length=40)


class NameArgs(Args):
    name: str = Field(description="폴더 없이 이름만. 예: 이름.hwpx")

    @field_validator("name")
    @classmethod
    def _trim(cls, v: str) -> str:
        v = v.strip()
        return v if "." in v else f"{v}.hwpx"  # 탐색기는 확장자를 숨긴다. 거기서 본 이름을 그대로 적기도 한다


# ── 위험 판정 ────────────────────────────────────────────────


def _known(c: ToolContext) -> None:
    """상태 표시창과 기록에 어느 프로그램의 일인지 남긴다."""
    c.memo["look"] = {"application": APPS["hancom"].name}


def _judge_words(words: list[str], c: ToolContext) -> Decision:
    _known(c)
    try:
        check_sensitive("\n".join(words), inferred=False)
    except SensitiveContent:
        return windows._block("비밀번호나 카드 번호로 보이는 내용은 입력하지 않습니다.", "SECRET_TEXT")
    return ALLOW


async def _assess_write(a: WriteArgs, c: ToolContext) -> Decision:
    return _judge_words([p.text for p in a.paragraphs], c)


async def _assess_table(a: TableArgs, c: ToolContext) -> Decision:
    return _judge_words([" ".join(r) for r in a.rows], c)


async def _assess_edit(a: EditArgs, c: ToolContext) -> Decision:
    return _judge_words([x.text or "" for x in a.changes], c)


def _judge_name(name: str, c: ToolContext) -> tuple[Path, Decision]:
    _known(c)
    path = place(c.task_id) / name
    try:
        files.check_name(name)
    except files.UnsafePath as e:
        return path, windows._block(str(e), "BAD_NAME")
    if path.suffix.lower() != ".hwpx":
        return path, windows._block("한글 문서는 .hwpx 로만 다룹니다.", "FILE_TYPE")
    if windows.inside(str(path), windows.folder(c.task_id)) is None:  # 밖을 가리키는 링크
        return path, windows._outside(c)
    return path, ALLOW


async def _assess_save(a: NameArgs, c: ToolContext) -> Decision:
    path, d = _judge_name(a.name, c)
    if d.action != "allow" or not path.exists():
        return d
    if not windows.ours(path, c):
        why = f"{path.name}은(는) 비서가 만든 파일이 아니라 고치지 않습니다. {windows.SAVE_FIRST}"
        return windows._block(why, "NOT_OURS")
    try:
        now = await (await desktop._driver(c)).hancom(c.turn, "status")  # type: ignore[attr-defined]
    except UiError as e:
        c.memo["error"] = e
        return ALLOW  # 실행할 때 움직이지 않고 그 이유를 돌려준다
    if now["file"].lower() != path.name.lower():
        return windows._block(f"{path.name}은(는) 이미 있습니다. {windows.SAVE_FIRST}", "FILE_EXISTS")
    c.memo["again"] = True
    return Decision(
        "ask",
        "MEDIUM",
        "이 PC 에 비서가 만든 한글 문서를 새 내용으로 바꿉니다.",
        params={"files": [f"{FOLDER}/{path.name}"], "new": now["document"]},
        summary={
            "title": "한글 문서를 고쳐 저장할까요?",
            "target": path.name,
            "details": {"폴더": str(path.parent), "새 길이": f"{now['characters']:,}자"},
        },
    )


async def _assess_open(a: NameArgs, c: ToolContext) -> Decision:
    path, d = _judge_name(a.name, c)
    if d.action == "allow" and not path.is_file():
        there = ", ".join(sorted(p.name for p in path.parent.glob("*.hwpx"))[:20]) or "없음"
        return windows._block(f"{path.name}은(는) 시험 폴더에 없습니다. 있는 문서: {there}", "NOT_FOUND")
    return d


# ── 도구 ────────────────────────────────────────────────────


def _done(out: dict[str, Any], c: ToolContext, *key: Any) -> ToolResult:
    if not c.last:  # 한 차례에 묶은 일은 마지막에만 문서를 보여 준다
        out.pop("document", None)
    return desktop._result(out, c, *key)


async def _read(_a: desktop.Empty, c: ToolContext, d: Any) -> ToolResult:
    _known(c)
    return desktop._result(await d.hancom(c.turn, "read"), c, "read")


# 도중에 사용자가 멈추면 어디까지 했는지 모델은 모른다. 이어 갈 때 볼 말이고 사용자 화면에는 나오지 않는다
CUT_TEXT = "쓰던 도중이라 마지막 문단이 잘렸을 수 있습니다. hancom_read 로 보고 고친 다음, 남은 것만 쓰세요."
CUT_TABLE = (
    "표를 만들던 도중입니다. hancom_read 로 보고, 표가 없으면 다시 만드세요. "
    "표가 있으면 hancom_edit 로 빈칸을 채우고, 칸의 맞춤(align)과 굵게(bold)도 빠졌을 수 있으니 함께 정하세요."
)


async def _write(a: WriteArgs, c: ToolContext, d: Any) -> ToolResult:
    c.memo["resume"] = CUT_TEXT
    return _done(await d.hancom(c.turn, "write", **a.model_dump()), c, "write", a.model_dump())


async def _table(a: TableArgs, c: ToolContext, d: Any) -> ToolResult:
    c.memo["resume"] = CUT_TABLE
    look = {**a.model_dump(include={"header", "total", "align", "size"})}
    return _done(await d.hancom(c.turn, "table", rows=a.rows, look=look, after=a.after), c, "table", a.rows)


async def _edit(a: EditArgs, c: ToolContext, d: Any) -> ToolResult:
    changes = a.model_dump()["changes"]
    return _done(await d.hancom(c.turn, "edit", changes=changes), c, "edit", changes)


async def _save(a: NameArgs, c: ToolContext, d: Any) -> ToolResult:
    path = place(c.task_id) / a.name
    out = await d.hancom(c.turn, "save", path=str(path), again=c.memo.get("again", False))
    try:
        out["saved_file"] = hwpx.summary(path)  # 한글의 말이 아니라 저장된 파일을 따로 읽은 것이다
    except (hwpx.NotHwpx, OSError) as e:
        return fail("NOT_HWPX", f"저장은 됐지만 파일을 읽어 확인하지 못했습니다: {e}")
    return _done(out, c, "save", a.name)


async def _open(a: NameArgs, c: ToolContext, d: Any) -> ToolResult:
    return desktop._result(await d.hancom(c.turn, "open", path=str(place(c.task_id) / a.name)), c, "open", a.name)


TOOLS = [
    Tool(
        "hancom_read",
        "열어 둔 한글 문서를 읽는다. 문단은 p1, p2, 표는 t1 처럼 번호가 붙고 글자 크기, 굵기, 맞춤이 함께 온다.",
        desktop.Empty,
        desktop._tool(_read),
        "gui",
    ),
    Tool(
        "hancom_write",
        "열어 둔 한글 문서에 문단을 차례로 쓴다. 여러 문단을 한 번에 적는다. "
        "업무 문서는 보통 제목 18~22pt 굵게 가운데, 소제목 13~15pt 굵게, 본문 10~11pt 다. "
        "빈 줄은 text 를 비운 문단이다. 표는 hancom_table 로 만든다.",
        WriteArgs,
        desktop._tool(_write),
        "gui",
        "MEDIUM",
        assess=_assess_write,
    ),
    Tool(
        "hancom_table",
        "한글의 표를 만들고 칸을 채운다. 글자와 선으로 표를 흉내 내지 않는다.",
        TableArgs,
        desktop._tool(_table),
        "gui",
        "MEDIUM",
        assess=_assess_table,
    ),
    Tool(
        "hancom_edit",
        "이미 쓴 문단이나 표의 칸을 고친다. 번호는 마지막으로 받은 document 의 것이다. 고칠 곳을 한 번에 모두 적는다. "
        "글만 바꾸면 모양은 그대로 남는다.",
        EditArgs,
        desktop._tool(_edit),
        "gui",
        "MEDIUM",
        assess=_assess_edit,
    ),
    Tool(
        "hancom_save",
        "열어 둔 한글 문서를 시험 폴더에 저장한다. saved_file 은 저장된 파일을 따로 읽은 내용이니 부탁받은 것과 맞는지 "
        "본다. 있는 이름은 덮어쓰지 못하니 고친 문서는 새 이름으로 저장한다.",
        NameArgs,
        desktop._tool(_save),
        "gui",
        "MEDIUM",
        assess=_assess_save,
    ),
    Tool(
        "hancom_open",
        "시험 폴더에 저장해 둔 한글 문서를 한글에서 열고 내용을 읽는다.",
        NameArgs,
        desktop._tool(_open),
        "gui",
        "MEDIUM",
        assess=_assess_open,
    ),
]
