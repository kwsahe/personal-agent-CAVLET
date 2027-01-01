"""한컴오피스 한글을 다루는 작업. 모델도 PC 도 가짜다. 실제 한글은 demo/youtube/hancom/drive.py 가 움직인다."""

import inspect
import json
import re

import pytest
from pydantic import ValidationError

from app.agents import harness, prompts, verifier
from app.core import policy
from app.db import session
from app.host import hancom as host_hancom
from app.host import hwp, paper
from app.host.apps import APPS
from app.host.hancom import Fail, Hancom
from app.host.hand import chord, dubeolsik
from app.providers.fake import use
from app.tools import desktop, hancom, registry, windows
from app.tools.ui_driver import UiError
from tests.test_engine import drain, events, get, pending
from tests.test_exaone import exaone, setenv, team  # noqa: F401 준비물
from tests.test_hwp import NS, tc, write_hwpx
from tests.test_windows import FakePC, ctx, info, on_windows, results  # noqa: F401 준비물

pytestmark = pytest.mark.skipif("hancom" not in APPS, reason="이 PC 에 한컴오피스 한글이 없다")


def section(paras):
    """가짜 한글이 저장하는 본문."""
    out = []
    for p in paras:
        if p.table:
            rows = "".join(
                f"<hp:tr>{''.join(tc(r, c, text) for c, text in enumerate(row))}</hp:tr>"
                for r, row in enumerate(p.table.grid())
            )
            inner = f'<hp:tbl rowCnt="{p.table.rows}" colCnt="{p.table.columns}">{rows}</hp:tbl>'
        else:
            inner = f"<hp:t>{p.text}</hp:t>"
        style = f'charPrIDRef="{int(p.bold)}"', f'paraPrIDRef="{int(p.align == "center")}"'
        out.append(f"<hp:p {style[1]}><hp:run {style[0]}>{inner}</hp:run></hp:p>")
    return f"<hs:sec {NS}>{''.join(out)}</hs:sec>"


class FakeHancom(FakePC):
    """한글까지 있는 가짜 PC. 문서의 번호와 요약은 진짜와 같은 코드(hwp.outline)로 만든다."""

    def __init__(self):
        super().__init__()
        self.doc, self.file, self.changed, self.breaks = [hwp.Para()], "", False, ""

    async def launch(self, app, extra=None):
        await super().launch(app, extra)
        if app == "hancom":
            self.doc, self.file, self.changed = [hwp.Para()], "", False
        return {}

    def _window(self):
        if self.apps[0] != "hancom" or self.saving:
            return super()._window()
        name = self.file or "새 문서"
        return {
            "application": "한컴오피스 한글", "title": f"{'*' * self.changed}{name} - 한글", "pages": 1,
            "paragraphs": len(self.doc), "tables": sum(p.table is not None for p in self.doc),
            "characters": hwp.length(self.doc),
        }  # fmt: skip

    def _elements(self):
        return [] if self.apps[0] == "hancom" else super()._elements()

    async def enter(self, turn, keys):
        self.log.append(("enter", keys))
        for k in keys:
            if k == "=":
                self.shown, self.done = f"{eval(self.expr):,}", True  # noqa: S307 시험에서만 쓰는 숫자와 기호
            else:
                self.expr, self.done = ("" if self.done else self.expr) + k, False
        return {"pressed": len(keys), "state": await self.state(turn)}

    async def hancom(self, turn, do, **a):
        self.on_act()
        await self.ready()
        extra = {"open_app": None} if do == "open" else {}
        inspect.signature(getattr(Hancom, do)).bind(
            None, turn, **a, **extra
        )  # 진짜 드라이버도 이 일을 이 인자로 받는다
        self.log.append((do, a.get("path", "")))
        if do == "status":
            return {"file": self.file, "document": hwp.digest(self.doc), "characters": hwp.length(self.doc)}
        if do == self.breaks:
            raise UiError("NO_TABLE", "표가 만들어지지 않았습니다.", await self.state(turn))
        if do == "write":
            self._put(a["after"], [hwp.Para(p["text"], size=p["size"], bold=p["bold"], align=p["align"])
                                   for p in a["paragraphs"]])  # fmt: skip
        elif do == "table":
            cells = {(r, c): hwp.Cell(0, [hwp.Para(t)]) for r, row in enumerate(a["rows"]) for c, t in enumerate(row)}
            self._put(a["after"], [hwp.Para(table=hwp.Table(len(a["rows"]), len(a["rows"][0]), cells))])
        elif do == "edit":
            for c in a["changes"]:
                self._change(c)
        elif do == "save":
            path = windows.Path(a["path"])
            write_hwpx(path, section(self.doc))
            self.file, self.changed = path.name, False
        elif do == "open":
            self.apps, self.file, self.changed = ["hancom"], windows.Path(a["path"]).name, False
        return {"document": hwp.outline(self.doc), "pages": 1, "state": await self.state(turn)}

    def _put(self, after, new):
        self.changed = True
        at = int(after[1:]) if after else len(self.doc)
        if not after and self.doc == [hwp.Para()]:
            self.doc = []
            at = 0
        self.doc[at:at] = new

    def _change(self, c):
        number, order, para = Hancom._where(self.doc, c)
        if number is None and c["delete"]:
            del self.doc[order]
        elif number is None:
            old = c["replace_only"]
            self.doc[order].text = para.text.replace(old, c["text"]) if old else c["text"]
        else:
            table = [p.table for p in self.doc if p.table][number]
            r, k = (int(x) - 1 for x in c["target"].partition("r")[2].split("c"))
            table.cells[r, k] = hwp.Cell(order, [hwp.Para(c["text"])])
        self.changed = True


@pytest.fixture
def pc(exaone, setenv, monkeypatch):  # noqa: F811
    setenv(ENABLE_HOST_CONTROL="true")
    with session.write() as s:
        session.put_setting(s, "windows_control", {"at": "now"})
    fake = FakeHancom()
    monkeypatch.setattr("app.agents.backend.HostClient", lambda: fake)
    return fake


# ── 도구의 모양 ──────────────────────────────────────────────


def test_hancom_tools_are_given_only_where_hancom_is(monkeypatch):
    names = {t.name for t in hancom.TOOLS}
    assert names <= registry.for_task("work", ["gui"], "accessibility", "windows").keys()
    assert not names & registry.for_task("work", ["gui"], "accessibility").keys()  # 가상 데스크톱에는 없다
    monkeypatch.delitem(APPS, "hancom")
    assert not names & registry.for_task("work", ["gui"], "accessibility", "windows").keys()
    assert "한글" not in prompts.work("accessibility", "windows").replace("한글로", "")


def test_schemas_are_written_out_in_full():
    """모델마다 $ref 를 다르게 읽는다. 안쪽 모양까지 펼쳐 보낸다."""
    for t in hancom.TOOLS:
        text = json.dumps(t.input_schema)
        assert "$ref" not in text and "$defs" not in text
    paragraph = next(t for t in hancom.TOOLS if t.name == "hancom_write").input_schema["properties"]["paragraphs"]
    assert set(paragraph["items"]["properties"]) == {"text", "size", "bold", "align"}


def test_tool_descriptions_hold_no_answers():
    """시연 과제의 답이나 낱말을 도구 설명과 안내문에 미리 적지 않는다."""
    said = json.dumps([t.definition() for t in [*hancom.TOOLS, *windows.TOOLS]], ensure_ascii=False)
    said += prompts.work("accessibility", "windows")
    for word in ("690", "850", "교육", "강사", "교재", "다과", "대관", "기획안", "예산", "만족도"):
        assert word not in said


def test_tables_must_be_square():
    ok = hancom.TableArgs(rows=[["이름", "값"], ["가", "1"]])
    assert ok.header and not ok.total and ok.align == []
    for bad in ({"rows": [["이름", "값"], ["가"]]}, {"rows": []}, {"rows": [["가"]], "align": ["left", "right"]}):
        with pytest.raises(ValidationError):
            hancom.TableArgs(**bad)


@pytest.mark.parametrize(
    "bad",
    [
        {"target": "p1"},  # 고칠 것이 없다
        {"target": "p1", "text": "가\n나"},
        {"target": "첫 문단", "text": "가"},
        {"target": "t1r1c1", "delete": True},
        {"target": "p1", "replace_only": "가"},
    ],
)
def test_changes_must_say_what_to_change(bad):
    with pytest.raises(ValidationError):
        hancom.EditArgs(changes=[bad])


# ── 고칠 곳 찾기 ─────────────────────────────────────────────


def _change(target, **kw):
    return hancom.EditArgs(changes=[{"target": target, **kw}]).model_dump()["changes"][0]


def test_targets_point_at_one_place():
    cells = {(0, 0): hwp.Cell(0, [hwp.Para("가")]), (0, 1): hwp.Cell(1, [hwp.Para("30명")])}
    paras = [hwp.Para("30명이 30번"), hwp.Para(table=hwp.Table(1, 2, cells)), hwp.Para("끝")]
    assert Hancom._where(paras, _change("p1", text="x"))[:2] == (None, 0)
    number, order, para = Hancom._where(paras, _change("t1r1c2", text="50명"))
    assert (number, order, para.text) == (0, 1, "30명")
    for bad, code in (
        (_change("p9", text="x"), "NO_PARAGRAPH"),
        (_change("p2", text="x"), "IS_TABLE"),
        (_change("t2r1c1", text="x"), "NO_CELL"),
        (_change("t1r5c1", text="x"), "NO_CELL"),
        (_change("p1", text="50", replace_only="30"), "NOT_UNIQUE"),
        (_change("p3", delete=True), "LAST_PARAGRAPH"),
    ):
        with pytest.raises(Fail) as e:
            Hancom._where(paras, bad)
        assert e.value.code == code


def test_one_paragraph_can_be_changed_in_several_places(monkeypatch):
    """한 번에 같은 문단의 세 곳을 고치면, 두 번째부터 고치기 전의 글을 믿어 TEXT_MISMATCH 가 났다."""
    doc = [hwp.Para("총예산은 690,000원이고 30명이면 1인당 23,000원이다."), hwp.Para("끝")]
    monkeypatch.setattr(hwp, "read", lambda app: [hwp.Para(p.text) for p in doc])
    ui = Hancom.__new__(Hancom)
    ui._paper = lambda: (0, type("App", (), {"Run": lambda self, name: None})())
    ui._known = lambda turn, app: hwp.read(app)
    ui._start = lambda hwnd: None
    ui._tell = lambda turn, app: {}

    def change(hwnd, app, order, para, c):
        assert para.text == doc[order].text  # 지금 화면의 글을 보고 고른다
        doc[order].text = para.text.replace(c["replace_only"], c["text"])

    ui._change_body = change
    pairs = (("690,000원", "850,000원"), ("30명", "50명"), ("23,000원", "17,000원"))
    done = ui.edit(1, [_change("p1", replace_only=a, text=b) for a, b in pairs])
    assert done["changed"] == 3
    assert doc[0].text == "총예산은 850,000원이고 50명이면 1인당 17,000원이다."


# ── 위험 판정 ────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("facts", "want"),
    [
        ({"name": "취소 : ALT+C", "window_kind": "dialog"}, "allow"),
        ({"name": "저장 안 함 : ALT+N", "window_kind": "dialog"}, "block"),  # 쓴 글이 사라진다
        ({"name": "확인 : ALT+D", "window_kind": "dialog", "buttons": ["확인 : ALT+D"]}, "allow"),
        ({"name": "확인", "window_kind": "dialog", "buttons": ["확인", "취소", "예"]}, "block"),
        ({"name": "보안 승인", "window_kind": "dialog"}, "block"),
        ({"name": "저장(S)", "window_kind": "file chooser", "file_name": "a.txt"}, "block"),
        ({"name": "인쇄"}, "block"),
        ({"role": "row", "name": "최근 문서"}, "block"),
    ],
)
def test_only_harmless_buttons_of_hancom_can_be_pressed(ctx, facts, want):  # noqa: F811
    assert windows._judge_press(info("hancom", **facts), ctx).action == want


def test_keys_do_not_reach_the_document(ctx):  # noqa: F811
    writing = info("hancom", role="text", name="")
    assert windows._judge_key(writing, "Escape", 1, ctx).action == "allow"
    for key in ("ctrl+a", "Delete", "Return", "alt+s", "ctrl+s", "a"):
        assert windows._judge_key(writing, key, 1, ctx).code == "KEY_NOT_ALLOWED", key
    assert windows._judge_text(writing, "글", ctx).action == "block"


def judge(ctx, tool_name, **args):  # noqa: F811
    tool = next(t for t in [*hancom.TOOLS, *windows.TOOLS] if t.name == tool_name)
    return tool.assess(tool.args(**args), ctx)


async def test_secrets_are_not_written(ctx):  # noqa: F811
    card = "카드 번호 4111 1111 1111 1111"
    assert (await judge(ctx, "hancom_write", paragraphs=[{"text": card}])).code == "SECRET_TEXT"
    assert (await judge(ctx, "hancom_table", rows=[["가"], [card]])).code == "SECRET_TEXT"
    assert (await judge(ctx, "hancom_edit", changes=[{"target": "p1", "text": card}])).code == "SECRET_TEXT"
    assert (await judge(ctx, "hancom_write", paragraphs=[{"text": "안녕하세요"}])).action == "allow"


async def test_documents_stay_in_their_own_folder(ctx, pc):  # noqa: F811
    root = hancom.place("t")
    assert root == windows.folder() / "hancom"
    write_hwpx(root / "사용자.hwpx")
    ctx.backend.host, pc.folder = pc, windows.folder()
    ctx.backend.before = windows.snapshot(windows.folder())
    write_hwpx(root / "비서.hwpx")

    async def save(name):
        ctx.memo.clear()
        return await judge(ctx, "hancom_save", name=name)

    assert (await save("새 문서.hwpx")).action == "allow"
    assert (await save("새 문서.docx")).code == "FILE_TYPE"
    for bad in (r"..\a.hwpx", r"C:\a.hwpx", "a/b.hwpx", "con.hwpx"):
        assert (await save(bad)).code == "BAD_NAME", bad
    assert (await save("사용자.hwpx")).code == "NOT_OURS"
    assert (await save("비서.hwpx")).code == "FILE_EXISTS"  # 다른 문서가 열려 있다
    pc.file = "비서.hwpx"
    asked = await save("비서.hwpx")
    assert asked.action == "ask" and asked.params["files"] == ["hancom/비서.hwpx"]

    assert (await judge(ctx, "hancom_open", name="비서.hwpx")).action == "allow"
    assert (await judge(ctx, "hancom_open", name="없음.hwpx")).code == "NOT_FOUND"


def test_a_name_without_the_extension_is_the_same_document():
    """탐색기는 확장자를 숨긴다. 모델이 거기서 본 이름을 그대로 적어도 된다."""
    assert hancom.NameArgs(name=" 기획안 ").name == "기획안.hwpx" == hancom.NameArgs(name="기획안.hwpx").name
    assert hancom.NameArgs(name="기획안.hwp").name == "기획안.hwp"  # 다른 형식은 그대로 두고 판정에서 막는다


@pytest.mark.parametrize(("keys", "ok"), [("12*3=", True), ("1 + 2 =", True), ("sin(3)", False), ("", False)])
def test_only_the_buttons_of_the_calculator(keys, ok):
    tool = next(t for t in windows.TOOLS if t.name == "desktop_enter_keys")
    if ok:
        assert tool.args(keys=keys).keys == keys.replace(" ", "")
    else:
        with pytest.raises(ValidationError):
            tool.args(keys=keys)


def test_sums_may_be_written_one_after_another():
    """모델은 식 여러 개를 줄바꿈이나 ; 로 나눠 한 번에 적는다. = 뒤가 아닌 곳에서 나뉘면 수가 붙어 버리니 받지 않는다."""
    tool = next(t for t in windows.TOOLS if t.name == "desktop_enter_keys")
    assert tool.args(keys="5000*50=;3000*50=\n4+5=").keys == "5000*50=3000*50=4+5="
    for bad in ("5000*50;3000*50=", "5000*50\n3000*50=", "1=" * 31):
        with pytest.raises(ValidationError):
            tool.args(keys=bad)


async def test_every_sum_gets_its_own_result(ctx, monkeypatch):  # noqa: F811
    pc = FakeHancom()
    await pc.launch("calculator")

    async def driver(_):
        return pc

    monkeypatch.setattr(desktop, "_driver", driver)
    tool = next(t for t in windows.TOOLS if t.name == "desktop_enter_keys")
    out = await tool.execute(tool.args(keys="50*3=\n20+4=\n7"), ctx)
    assert out.ok and out.data["pressed"] == 11
    assert out.data["results"] == [{"keys": "50*3=", "display": "150"}, {"keys": "20+4=", "display": "24"}]
    assert [e.get("display") for e in out.evidence] == ["150", "24"]


# ── 처음부터 끝까지 ──────────────────────────────────────────

GOAL = (
    "계산기로 4 곱하기 250을 구하고, 한글을 열어 독서 모임 안내문을 만들어 줘. "
    "회비는 표로 정리하고 모임.hwpx로 저장해 줘."
)
ROWS = [["항목", "금액"], ["회비", "1,000원"]]


async def play(script):
    """가짜 모델의 대본대로 기다리는 일을 끝까지 한다."""
    e, _, w = team(script)
    await drain(w)
    return e


def make(_request):
    return [
        use("desktop_launch_application", application="hancom"),
        use("hancom_write", paragraphs=[{"text": "독서 모임", "size": 20, "bold": True, "align": "center"},
                                        {"text": "함께 읽습니다."}]),
        use("hancom_table", rows=ROWS, total=True, align=["left", "right"]),
        use("hancom_save", name="모임.hwpx"),
    ]  # fmt: skip


COUNT = [use("desktop_launch_application", application="calculator"), use("desktop_enter_keys", keys="4*250=")]


async def test_a_document_with_a_table(pc):
    tid = on_windows(GOAL)
    e = await play([COUNT, make, "4 곱하기 250은 1,000입니다. 모임.hwpx로 저장했습니다."])
    t = get(tid)
    assert t.status == "COMPLETED", t.status_detail
    checks = {c["name"]: c for c in events(tid, "verified")[-1].payload["checks"]}
    assert checks["문서의 표"]["ok"] and "2줄 2칸" in checks["문서의 표"]["detail"]
    assert checks["계산 결과"]["ok"] and checks["요청한 파일"]["ok"]
    saved = results(e.requests[-1])[-1]
    assert saved["saved_file"]["tables"] == [{"rows": 2, "columns": 2}]
    middle = results(e.requests[-1])[-2]
    assert "document" not in middle  # 한 차례에 묶은 일은 마지막에만 문서를 보여 준다
    assert (windows.folder() / "hancom" / "모임.hwpx").is_file()
    assert ("enter", "4*250=") in pc.log


async def test_a_document_without_the_table_is_not_done(pc):
    """표를 못 만들었으면 글로 흉내 내도 완료가 아니다."""
    pc.breaks = "table"
    tid = on_windows(GOAL)
    fake_table = [use("hancom_write", paragraphs=[{"text": "항목 | 금액"}, {"text": "회비 | 1,000원"}]),
                  use("hancom_save", name="모임.hwpx")]  # fmt: skip
    done = "4 곱하기 250은 1,000입니다. 표까지 만들어 모임.hwpx로 저장했습니다."
    await play([COUNT, make, fake_table, done, done])
    t = get(tid)
    assert t.status != "COMPLETED"
    assert not next(c for c in events(tid, "verified")[-1].payload["checks"] if c["name"] == "문서의 표")["ok"]


async def test_a_changed_copy_keeps_the_first_file(pc):
    first = on_windows(GOAL)
    await play([COUNT, make, "4 곱하기 250은 1,000입니다. 모임.hwpx로 저장했습니다."])
    assert get(first).status == "COMPLETED"
    path = windows.folder() / "hancom" / "모임.hwpx"
    before = path.read_bytes()
    pc.doc[1].text = "30명이 함께 읽습니다."
    second = on_windows(
        "모임.hwpx를 한글에서 열어 인원을 50명으로 고치고 모임_수정본.hwpx로 저장해 줘. 원본은 그대로 둬."
    )

    def change(_request):
        return [
            use("hancom_edit", changes=[{"target": "p2", "text": "50명", "replace_only": "30명"},
                                        {"target": "t1r2c2", "text": "2,000원"}]),
            use("hancom_save", name="모임_수정본.hwpx"),
        ]  # fmt: skip

    await play([[use("hancom_open", name="모임.hwpx")], change, "50명으로 고쳐 모임_수정본.hwpx로 저장했습니다."])
    t = get(second)
    assert t.status == "COMPLETED", t.status_detail
    assert path.read_bytes() == before
    d = hancom.hwpx.read(path.with_name("모임_수정본.hwpx"))
    assert d.paragraphs[1].text == "50명이 함께 읽습니다." and d.tables[0].grid()[1][1] == "2,000원"


async def test_saving_over_our_own_document_asks_first(pc):
    tid = on_windows("한글을 열어 인사말을 써서 인사.hwpx로 저장해 줘.")
    write = [use("desktop_launch_application", application="hancom"),
             use("hancom_write", paragraphs=[{"text": "안녕하세요"}]), use("hancom_save", name="인사.hwpx")]  # fmt: skip
    more = [use("hancom_write", paragraphs=[{"text": "반갑습니다"}]), use("hancom_save", name="인사.hwpx")]
    await play([write, more])
    assert get(tid).status == "WAITING_APPROVAL" and pending()
    policy.decide(pending().id, True)
    await play(["인사.hwpx로 저장했습니다."])
    assert get(tid).status == "COMPLETED"
    assert "반갑습니다" in hancom.hwpx.read(windows.folder() / "hancom" / "인사.hwpx").text


# ── 완료 점검 ────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("goal", "asked"),
    [
        ("비용은 표로 정리해 줘", True),
        ("인원과 비용 표, 합계를 고쳐 줘", True),
        ("일정표를 넣어 줘", True),
        ("발표 자료의 목표와 대표 문구를 써 줘", False),
        ("표현을 다듬어 줘", False),
        ("표 없이 글로만 써 줘", False),
    ],
)
def test_when_a_table_was_asked_for(goal, asked):
    assert verifier.wants_table(goal) is asked


def test_steps_are_told_in_plain_words():
    assert harness.describe("hancom_save", {"name": "모임.hwpx"}) == "한글 문서 저장: 모임.hwpx"
    assert harness.describe("desktop_enter_keys", {"keys": "1+2="}) == "계산기 단추 누르기: 1+2="


def test_a_finished_step_does_not_count_as_an_unreadable_screen():
    seen = {"active_window": {"title": "새 문서 - 한글", "paragraphs": 1}, "elements": []}
    assert not harness.unseen(harness.ToolResult(True, {"state": seen}))
    assert harness.unseen(harness.ToolResult(True, {"state": {"active_window": {"title": "x"}, "elements": []}}))


# ── 실제 한글에서 재어 보고 안 것 ────────────────────────────


class Keyboard:
    """실제 한글의 행동(2026-12-28 에 잼).

    한글 상태면 글자를 조합하는 동안 커서가 멈춰 있고 다음 글자로 넘어갈 때 한 칸 간다. 영문이면 친 만큼 간다.
    조합이 열린 채 누른 다른 키는 조합을 끝내는 데만 쓰이고 사라진다. End 는 조합을 끝내고 커서도 그 자리에 둔다.
    문단 맨 앞의 ‘1. ’은 자동 번호로 바뀌어 글에서 빠지고, 바로 되돌리면 글자로 돌아온다.
    """

    def __init__(self, korean):
        self.korean, self.done, self.run, self.keys, self.typed, self.heading = korean, 0, "", [], "", 0

    @property
    def at(self):
        syllables = len(re.findall(r"[a-z]*?[hjklmnbyuiop]+", self.run))
        return self.done + max(0, syllables - 1)

    def press(self, key):
        self.keys.append(key)
        if key == "hangul":
            self.korean = not self.korean
        elif key == "ctrl+z":
            self.heading = 0
        elif key == "backspace":
            self.done -= 1
        elif key == "end":
            self.done, self.run = self.at + bool(self.run), ""
        elif self.korean:
            self.run += key[-1]
        else:
            self.done += 1

    def type(self, text):
        self.done, self.run = self.at + bool(self.run) + len(text), ""
        if not self.typed and text in ("1. ", "- ", "* "):
            self.heading = 2
        self.typed += text


def driver(monkeypatch, keyboard):
    d = Hancom(type("Ui", (), {"hand": keyboard, "press": lambda self, node: None})())
    monkeypatch.setattr(d, "_still", lambda hwnd: None)
    monkeypatch.setattr(d, "_wait", lambda ready, seconds: ready())
    monkeypatch.setattr(d, "_into_text", lambda hwnd: None)
    monkeypatch.setattr(d, "_find", lambda hwnd, name, role="": name)
    monkeypatch.setattr(paper.time, "sleep", lambda s: None)
    monkeypatch.setattr(host_hancom.hwp, "position", lambda app: (0, 0, keyboard.at))
    monkeypatch.setattr(host_hancom.hwp, "heading", lambda app: keyboard.heading, raising=False)
    return d


def test_syllables_are_spelled_on_the_two_set_keyboard():
    assert dubeolsik("문") == ["a", "n", "s"] and dubeolsik("따") == ["shift+e", "k"]
    assert dubeolsik("값") == ["r", "k", "q", "t"] and dubeolsik("의") == ["d", "m", "l"]
    assert all(chord(k) for c in "기옴쨔힣" for k in dubeolsik(c))


@pytest.mark.parametrize(("korean", "extra"), [(True, []), (False, ["r", "l", *["backspace"] * 2, "hangul"])])
def test_letters_hancom_takes_for_digits_are_spelled_instead(monkeypatch, korean, extra):
    """한글은 '기'(U+AE30)를 유니코드로 받으면 0 을 쓴다. 그 글자만 자판으로 치고, 한/영 상태가 다르면 고쳐서 다시 친다."""
    k = Keyboard(korean)
    driver(monkeypatch, k)._type(1, None, "행사 기획 안내문.")
    assert k.typed == "행사 획 안내." and k.korean
    assert k.keys == [*extra, "r", "l", "a", "n", "s"]


def test_an_open_syllable_is_closed_before_the_next_key(monkeypatch):
    """‘안내문’으로 끝나면 조합이 열려 있어, 다음에 누른 Delete 나 Tab 이 사라졌다. 옛 글 뒤에 새 글이 붙고 칸이 어긋났다."""
    k = Keyboard(korean=True)
    driver(monkeypatch, k)._type(1, None, "행사 안내문")
    assert k.keys == ["a", "n", "s", "end"] and not k.run
    k = Keyboard(korean=True)
    driver(monkeypatch, k)._type(1, None, "행사 안내")
    assert k.keys == []


@pytest.mark.parametrize("job", ["edit", "write", "save"])
def test_work_begins_by_closing_a_syllable_left_open(monkeypatch, job):
    """글을 쓰는 도중 사용자가 멈추면 글자가 조합되다 만 채로 남는다."""
    k = Keyboard(korean=True)
    d, seen = driver(monkeypatch, k), []
    k.run = "tp"
    monkeypatch.setattr(d, "_paper", lambda: (1, type("App", (), {"Run": lambda s, what: seen.append(k.run)})()))
    monkeypatch.setattr(d, "_known", lambda turn, app: [])
    monkeypatch.setattr(host_hancom.hwp, "read", lambda app: 1 / 0)
    monkeypatch.setattr(d, "_path", lambda app: "다른 파일")
    call = {
        "edit": lambda: d.edit(1, []),
        "write": lambda: d.write(1, [{"text": "가"}], None),
        "save": lambda: d.save(1, "C:/새 글.hwpx", True),
    }
    with pytest.raises((Fail, ZeroDivisionError, AttributeError)):
        call[job]()
    assert seen[0] == "" and k.keys[0] == "end"


@pytest.mark.parametrize("korean", [True, False])
def test_such_letters_in_a_row_are_spelled_together(monkeypatch, korean):
    """‘따옴’은 둘 다 그런 글자다. 뒤 글자를 치면 앞 글자가 정해지며 커서가 한 칸 간다. 영문이라서 간 것이 아니다."""
    k = Keyboard(korean)
    driver(monkeypatch, k)._type(1, None, "큰따옴표")
    spelled = ["shift+e", "k", "d", "h", "a"]
    assert k.typed == "큰표" and k.korean
    assert k.keys == (spelled if korean else [*spelled, *["backspace"] * 5, "hangul", *spelled])


@pytest.mark.parametrize(
    ("text", "undone"), [("1. 모임 소개", True), ("- 물", True), ("2. 준비", False), ("모임", False)]
)
def test_automatic_numbering_is_undone(monkeypatch, text, undone):
    """부탁받은 글이 그대로 남아야 한다. 한글의 설정은 사용자의 것이라 바꾸지 않고, 생긴 번호만 바로 되돌린다."""
    k = Keyboard(True)
    driver(monkeypatch, k)._type(1, None, text)
    assert k.typed == text and k.heading == 0 and k.keys == (["ctrl+z"] if undone else [])


@pytest.mark.parametrize("now", [(10, False, "left"), (14, False, "left")])
def test_typing_works_again_after_the_size_box(monkeypatch, now):
    """크기 칸을 쓰고 나면 Esc 를 눌러야 글이 들어간다. 안 쓰면 누르지 않는다."""
    k, shape = Keyboard(True), [now]
    d = driver(monkeypatch, k)
    monkeypatch.setattr(host_hancom.hwp, "shape", lambda app: shape[0])
    monkeypatch.setattr(d, "_wait", lambda ready, seconds: shape.insert(0, (14, False, "left")) or ready())
    d._style(1, None, (14, False, "left"))
    assert k.keys == ([] if now[0] == 14 else ["ctrl+a", "return", "escape"])


@pytest.mark.parametrize(
    ("name", "args", "note"),
    [
        ("hancom_write", {"paragraphs": [{"text": "가"}]}, "남은 것만"),
        ("hancom_table", {"rows": [["가", "나"], ["다", "라"]]}, "bold"),
        ("hancom_read", {}, "지금 화면부터"),
    ],
)
async def test_the_model_hears_what_a_stop_may_have_left_undone(ctx, monkeypatch, name, args, note):  # noqa: F811
    """표를 채우다 멈춘 뒤 이어 갔더니 모델이 빈칸만 채우고 정렬과 굵게는 빠뜨렸다. 빠졌을 수 있다고 들은 적이 없었다."""

    class Stopped:
        async def hancom(self, turn, do, **kw):
            raise UiError("USER_INPUT", "마우스를 움직이셔서 멈췄습니다.")

    async def stopped(_):
        return Stopped()

    monkeypatch.setattr(desktop, "_driver", stopped)
    tool = next(t for t in hancom.TOOLS if t.name == name)
    out = await tool.execute(tool.args(**args), ctx)
    assert out.needs_user == "마우스를 움직이셔서 멈췄습니다."  # 사용자에게는 도구 이름을 보이지 않는다
    assert note in out.data["message"]
