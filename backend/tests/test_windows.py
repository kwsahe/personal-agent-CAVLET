"""이 PC 를 다루는 작업. 모델도 PC 도 가짜다. 실제 창과 제어 프로세스는 test_uia.py 가 본다."""

import asyncio
import json
import re

import pytest

from app.agents import harness, prompts, verifier
from app.agents.backend import Runtime
from app.core import policy
from app.core.config import get_config
from app.db import session
from app.db.models import Task
from app.host.apps import APPS
from app.host.client import HostClient
from app.host.hand import chord
from app.providers import exaone_policy
from app.providers.fake import use
from app.providers.models import EXAONE
from app.providers.router import Unavailable
from app.tools import hancom, registry, windows
from app.tools.base import ToolContext
from app.tools.ui_driver import UiError
from tests.test_api import api  # noqa: F401 준비물
from tests.test_desktop import TOOL_NAMES
from tests.test_engine import drain, events, get, make_task, pending, resume
from tests.test_exaone import both, exaone, pick, setenv, team  # noqa: F401 상태를 만드는 준비물

# ── 가짜 PC ──────────────────────────────────────────────────


class FakePC:
    """계산기와 메모장이 있는 가짜 PC. 요소 번호와 창은 진짜 제어 프로세스와 같은 모양이고, 저장하면 파일이 생긴다."""

    KEYPAD = {**{str(i): str(i) for i in range(10)}, "곱하기": "*", "더하기": "+", "빼기": "-", "나누기": "/"}

    def __init__(self):
        self.alive, self.paused, self.proxy, self.model, self.visible = True, "", None, "", None
        self.resumed = False
        self.apps, self.expr, self.shown, self.done = [], "", "0", False
        self.text, self.path, self.dirty, self.saving, self.name = "", None, False, False, ""
        self.n, self.shots, self.log, self.hand, self.looking = 0, [], [], [0, 0], 0
        self.on_act = lambda: None

    def begin(self, *, visible, folder):
        if folder != getattr(self, "folder", None):  # 진짜처럼, 이어지지 않는 일의 창은 보이지 않는다
            self.apps = []
        self.visible, self.paused, self.resumed, self.folder = visible, "", False, folder

    async def ready(self):
        if self.paused:
            raise UiError("USER_INPUT", self.paused)
        return self

    async def rest(self, text="", resume=False):
        self.log.append(("rest", text, resume))

    async def close(self):
        self.alive = False

    def keep_stop(self):
        pass

    async def tell(self, text):
        self.log.append(("tell", text))

    async def capture(self):
        return None

    async def launch(self, app, extra=None):
        self.apps = [app, *(a for a in self.apps if a != app)]
        return {}

    def _window(self):
        if self.saving:
            return {"application": "메모장", "title": "다른 이름으로 저장", "kind": "file chooser"}
        if self.apps[0] == "calculator":
            return {"application": "계산기", "title": "계산기", "display" if self.done else "entering": self.shown}
        title = self.path.name if self.path else "제목 없음"
        return {"application": "메모장", "title": f"{'*' * self.dirty}{title} - 메모장"}

    def _elements(self):
        if self.saving:
            return [("text", "파일 이름:", "1001"), ("button", "저장(S)", "1"), ("button", "취소", "2")]
        if self.apps[0] == "calculator":
            return [("button", n, "") for n in [*self.KEYPAD, "같음", "설정"]]
        return [("text", "텍스트 편집기", ""), ("menu item", "저장", ""), ("menu item", "다른 이름으로 저장", "")]

    async def state(self, turn, *, menus=False, detail=False):
        self.n += 1
        if not self.apps:
            return {"active_window": None, "windows": [], "elements": [], "signature": "empty"}
        rows = self._elements()
        ids = {f"s{self.n}-{i}": r for i, r in enumerate(rows, 1)}
        self.shots.append((turn, ids))
        out = []
        for i, (role, name, aid) in zip(ids, rows, strict=True):
            text = {"text": self.name if aid else self.text, "editable": True} if role == "text" else {}
            out.append({"id": i, "role": role, "name": name, **text})
        win = self._window()
        sig = json.dumps([win, out and out[0].get("text"), self.expr], ensure_ascii=False)
        return {"active_window": win, "windows": [{"id": f"s{self.n}-w1", **win}], "elements": out, "signature": sig}

    def _find(self, turn, element_id):
        """진짜와 같이, 모델이 이번 요청을 쓸 때 보고 있던 화면의 번호만 받는다."""
        ids = next((ids for t, ids in reversed(self.shots) if t < turn), {})
        if element_id not in ids or ids[element_id] not in self._elements():
            raise UiError("STALE_ELEMENT", "화면이 바뀌었습니다.")
        return ids[element_id]

    async def look(self, turn, element_id):
        role, name, aid = self._find(turn, element_id) if element_id else self._elements()[0]
        win = self._window()
        return {
            "role": role, "name": name, "automation_id": aid, "application": win["application"],
            "app": self.apps[0], "window": win["title"], "window_kind": win.get("kind", "frame"),
            "titles": [win["title"]], "buttons": [n for r, n, _ in self._elements() if r == "button"], "labels": "",
            "selected": [], "protected": False, "signature": "sig", "text": self.text, "file_name": self.name,
            "document_sha": str(hash(self.text)), "document_chars": len(self.text),
        }  # fmt: skip

    async def act(self, turn, verb, element_id, **q):
        self.on_act()
        await self.ready()
        name = self._find(turn, element_id)[1] if element_id else q.get("key")
        self.log.append((verb, name))
        self.hand[verb != "invoke"] += 1
        if verb == "set_text":
            if self.saving:
                self.name = q["text"]
            else:
                self.text = self.text.replace(q["find"], q["text"]) if q.get("find") else q["text"]
                self.dirty = True
        elif name in self.KEYPAD:
            self.expr, self.done = ("" if self.done else self.expr) + self.KEYPAD[name], False
            self.shown = self.expr[-1] if self.expr[-1].isdigit() else self.shown
        elif name == "같음":
            self.shown, self.done = f"{eval(self.expr):,}", True  # noqa: S307 시험에서만 쓰는 숫자와 기호
        elif name in ("다른 이름으로 저장", "ctrl+shift+s"):
            self.saving, self.name = True, ""
        elif name in ("저장(S)", "Return") and self.saving:
            self.path, self.saving, self.dirty = windows.inside(self.name, self.folder), False, False
            self.path.write_text(self.text, "utf-8")
        elif name in ("저장", "ctrl+s") and self.path:
            self.path.write_text(self.text, "utf-8")
            self.dirty = False
        return {"method": "mouse", "changed": True, "state": await self.state(turn)}


@pytest.fixture
def pc(exaone, setenv, monkeypatch):  # noqa: F811
    """Windows 제어를 켠 상태. 일꾼은 진짜 PC 대신 가짜 PC 를 쓴다."""
    setenv(ENABLE_HOST_CONTROL="true")
    with session.write() as s:
        session.put_setting(s, "windows_control", {"at": "now"})
    fake = FakePC()
    monkeypatch.setattr("app.agents.backend.HostClient", lambda: fake)
    return fake


def on_windows(goal, **kw):
    return make_task(goal, caps=("gui",), environment="windows", **kw)


def results(request):
    out = []
    for m in request.messages:
        for b in m["content"] if isinstance(m["content"], list) else []:
            if b.get("type") == "tool_result":
                out.append(json.loads(b["content"][0]["text"]))
    return out


def find(request, name):
    state = next(x for r in reversed(results(request)) if "elements" in (x := r.get("state", r)))
    return next(e["id"] for e in state["elements"] if e["name"] == name)


def press(request, *names):
    return [use("desktop_invoke_element", element_id=find(request, n)) for n in names]


# ── 도구와 모델 ──────────────────────────────────────────────


def test_windows_tasks_get_the_same_tools_with_stricter_rules():
    mine = registry.for_task("work", ["gui"], "accessibility", "windows")
    documents = {t.name for t in hancom.TOOLS} if "hancom" in APPS else set()  # 한글이 설치된 PC 에서만
    extra = {"ask_user", "desktop_arrange_window", "desktop_enter_keys"}
    assert mine.keys() == TOOL_NAMES | extra | documents  # 파일을 바로 쓰는 지름길은 없다
    docker = registry.for_task("work", ["gui"], "accessibility")
    judged = ("desktop_invoke_element", "desktop_set_text", "desktop_select_item", "desktop_press_key")
    assert all(mine[n].assess is not docker[n].assess for n in judged)
    assert "desktop_arrange_window" not in docker


def test_this_pc_is_free_unless_the_user_chooses_claude(both):  # noqa: F811
    """기본은 K-EXAONE 이다. Claude 는 직접 골랐을 때만, 같은 글 방식으로 다룬다."""
    with session.write() as s:
        session.put_setting(s, "opus_consent", {"at": "x"})
    r = pick(on_windows("g"))
    assert (r.model, r.desktop_mode) == (EXAONE, "accessibility")
    for m in ("claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6"):
        r = pick(on_windows("g", model_choice=m))
        assert (r.model, r.desktop_mode) == (m, "accessibility")
        with pytest.raises(Unavailable, match="아직 만들지 않았습니다"):
            pick(on_windows("g", model_choice=m, screen_mode="vision"))
    with pytest.raises(Unavailable, match="이 PC"):
        pick(on_windows("g", model_choice="practice-rules"))
    exaone_policy.hold("PAID", "유료")  # 막혀도 Claude 로 넘어가지 않는다
    with pytest.raises(Unavailable) as e:
        pick(on_windows("g"))
    assert e.value.code == "PAID"


def test_practice_mode_never_touches_this_pc():
    with pytest.raises(Unavailable):
        pick(on_windows("g"))


def test_instructions_show_the_shape_of_numbers_used_here():
    assert "s3-저장 모양" in prompts.work("accessibility", "windows")
    assert "s3-12 모양" in prompts.work("accessibility")  # 가상 데스크톱은 그대로다


def test_instructions_name_the_folder_and_the_real_pc(env):
    text = prompts.work("accessibility", "windows")
    assert str(windows.folder()) in text and "/work" not in text and "가상 데스크톱" not in text
    assert "/work" in prompts.work("accessibility")


def test_the_lock_file_of_an_open_workbook_is_not_a_result(env):
    """Excel 은 문서를 연 동안 옆에 ~$이름 을 만든다. 읽을 수 없고, 비서가 만든 것도 아니다."""
    here = windows.folder()
    for name in ("매출.xlsx", "~$매출.xlsx"):
        (here / name).write_bytes(b"x")
    assert set(windows.snapshot(here)) == {"매출.xlsx"}


# ── 위험 판정 ────────────────────────────────────────────────


@pytest.fixture
def ctx(env):
    rt = Runtime("t")
    rt.before = windows.snapshot(windows.folder())
    return ToolContext("t", None, [], rt)


def info(app="editor", **kw):
    return {
        "app": app, "role": "button", "name": "", "automation_id": "", "window": "제목 없음 - 메모장",
        "window_kind": "frame", "labels": "", "buttons": [], "titles": [], "selected": [], "protected": False,
        "in_page": False, "url": "", "folder": str(windows.folder()) if app == "files" else "", **kw,
    }  # fmt: skip


SAVING = {"window_kind": "file chooser", "window": "다른 이름으로 저장", "buttons": ["저장(S)", "취소"]}
OPENING = {"window_kind": "file chooser", "window": "열기", "buttons": ["열기(O)", "취소"]}


@pytest.mark.parametrize(
    ("app", "facts", "want"),
    [
        ("calculator", {"name": "곱하기"}, "allow"),
        ("calculator", {"name": "설정"}, "block"),
        ("calculator", {"role": "link", "name": "도움말"}, "block"),  # 사용자의 브라우저가 열린다
        ("editor", {"role": "menu item", "name": "다른 이름으로 저장"}, "allow"),
        ("editor", {"role": "menu item", "name": "저장"}, "allow"),  # 새 문서는 이름을 묻는 창이 뜬다
        ("editor", {"role": "menu item", "name": "모두 저장"}, "block"),
        ("editor", {"role": "menu item", "name": "최근 파일"}, "block"),
        ("editor", {"role": "menu item", "name": "인쇄"}, "block"),
        ("editor", {"role": "menu item", "name": "붙여넣기"}, "block"),  # 사용자의 클립보드
        ("editor", {"name": "Copilot"}, "block"),
        ("editor", {"name": "로그인"}, "block"),
        ("editor", {**SAVING, "name": "저장(S)", "file_name": "새 글.txt"}, "block"),  # 어느 폴더인지 모른다
        ("editor", {**SAVING, "name": "저장(S)", "file_name": r"C:\Users\x.txt"}, "block"),
        ("editor", {**SAVING, "name": "취소"}, "allow"),
        ("editor", {**SAVING, "name": "새 폴더"}, "block"),
        ("editor", {**SAVING, "role": "combo box", "name": "인코딩(E):"}, "allow"),
        ("editor", {"window_kind": "dialog", "name": "예(Y)", "labels": "a.txt이(가) 이미 있습니다."}, "block"),
        ("editor", {"window_kind": "dialog", "name": "아니요(N)", "labels": "이미 있습니다."}, "allow"),
        ("editor", {"window_kind": "dialog", "name": "저장 안 함", "buttons": ["저장", "저장 안 함"]}, "allow"),
        ("files", {"name": "새로 만들기"}, "allow"),
        ("files", {"role": "menu item", "name": "폴더"}, "allow"),
        ("files", {"role": "menu item", "name": "폴더 옵션"}, "block"),
        ("files", {"name": "삭제"}, "block"),
        ("files", {"name": "위로"}, "block"),  # 시험 폴더의 맨 위다
        ("files", {"role": "row", "name": "없는 것"}, "block"),
        ("files", {"name": "새로 만들기", "folder": r"C:\Users"}, "block"),
        ("files", {"window_kind": "dialog", "name": "예", "buttons": ["예", "아니요"]}, "block"),
        ("browser", {"name": "새로고침"}, "allow"),
        ("browser", {"name": "뒤로", "in_page": True}, "block"),  # 페이지가 흉내 낸 단추
        ("browser", {"name": "취소", "in_page": True}, "block"),
        ("browser", {"role": "link", "name": "연구", "in_page": True, "url": "https://a.com/x"}, "ask"),
        ("browser", {"role": "link", "name": "바로 구매", "in_page": True, "url": "https://a.com/x"}, "block"),
        ("browser", {"name": "Chrome 맞춤설정"}, "block"),
        ("browser", {**SAVING, "name": "저장(S)"}, "block"),  # 내려받지 않는다
    ],
)
def test_press_rules(ctx, app, facts, want):
    assert windows._judge_press(info(app, **facts), ctx).action == want


def test_saving_only_makes_new_files_inside_the_folder(ctx):
    root = windows.folder()
    (root / "사용자.txt").write_text("원래 글", "utf-8")
    ctx.backend.before = windows.snapshot(windows.folder())
    (root / "비서.txt").write_text("새 글", "utf-8")  # 이번 작업에서 생긴 파일
    (root / "보관").mkdir()

    def save(name, **kw):
        return windows._judge_press(info(**SAVING, name="저장(S)", file_name=str(name), **kw), ctx)

    def opened(name):
        return windows._judge_press(info(**OPENING, name="열기(O)", file_name=str(name)), ctx).action

    assert save(root / "새 글.txt").action == save(root / "보관" / "a.md").action == "allow"
    assert save(root / "사용자.txt").code == save(root / "비서.txt").code == "FILE_EXISTS"
    assert save(root / "없는 폴더" / "a.txt").code == "NO_FOLDER"
    assert save(root / "run.bat").code == "FILE_TYPE"
    for bad in (root.parent / "a.txt", root / ".." / "a.txt", f"{root}/a.txt", root, r"\\server\x\a.txt"):
        assert save(bad).code == "OUTSIDE_WORK_FOLDER", bad
    assert save(f"{root / 'a.txt'}:숨김").action == "block"
    assert opened(root / "사용자.txt") == "allow" and opened(root / "없음.txt") == "block"

    # 이름이 있는 문서의 저장은 그 파일을 바꾼다. 비서가 만든 것만, 사용자에게 묻고 한다.
    again = info(role="menu item", name="저장", window="*비서.txt - 메모장", document_sha="s", document_chars=3)
    assert windows._judge_press(again, ctx).action == "ask"
    theirs = windows._judge_press({**again, "window": "*사용자.txt - 메모장"}, ctx)
    assert (theirs.action, theirs.code) == ("block", "NOT_OURS")
    asked = windows._judge_key({**again, "role": "text"}, "ctrl+s", 1, ctx)
    assert asked.action == "ask" and asked.params == {"files": ["비서.txt"], "new": "s"}


def test_a_link_out_of_the_folder_is_not_inside(ctx, tmp_path):
    import _winapi

    (tmp_path / "밖").mkdir()
    _winapi.CreateJunction(str(tmp_path / "밖"), str(windows.folder() / "샛길"))
    assert windows.inside(str(windows.folder() / "샛길" / "a.txt"), windows.folder()) is None


@pytest.mark.parametrize(
    ("app", "facts", "text", "want"),
    [
        ("editor", {}, "안녕하세요. CAVLET입니다.", "allow"),
        ("editor", {}, "비밀번호는 1234", "block"),
        ("editor", {**SAVING, "name": "검색"}, "a", "block"),
        ("browser", {"name": "주소창 및 검색창"}, "https://www.lgresearch.ai", "ask"),
        ("browser", {"name": "주소창 및 검색창"}, "file:///C:/Users", "block"),
        ("browser", {"name": "주소창 및 검색창"}, "chrome://settings", "block"),
        ("browser", {"name": "주소창 및 검색창"}, "LG AI연구원", "block"),
        ("browser", {"name": "검색", "in_page": True}, "a", "block"),
        ("files", {"name": "검색"}, "a", "block"),
        ("files", {"name": "주소 표시줄"}, r"C:\Windows", "block"),
        ("files", {"name": "이름", "selected": ["새 폴더"]}, "AI실험", "allow"),
        ("files", {"name": "이름", "selected": ["새 폴더"]}, r"..\AI실험", "block"),
        ("files", {"name": "이름"}, "AI실험", "block"),  # 무엇의 이름인지 모른다
    ],
)
def test_text_rules(ctx, app, facts, text, want):
    assert windows._judge_text(info(app, **{"role": "text", **facts}), text, ctx).action == want


@pytest.mark.parametrize(
    ("app", "facts", "key", "want"),
    [
        ("calculator", {}, "7", "allow"),
        ("calculator", {}, "Return", "allow"),
        ("calculator", {}, "multiply", "allow"),
        ("editor", {"role": "text"}, "multiply", "block"),
        ("editor", {"role": "text"}, "ctrl+a", "allow"),
        ("editor", {"role": "text"}, "ctrl+v", "block"),
        ("editor", {"role": "text"}, "ctrl+p", "block"),
        ("editor", {"role": "text"}, "ctrl+shift+s", "allow"),
        ("editor", {}, "alt+F4", "block"),
        ("editor", {}, "super+r", "block"),
        ("editor", {**SAVING, "role": "text", "file_name": r"C:\a.txt"}, "Return", "block"),
        ("editor", {"window_kind": "dialog", "name": "", "role": "pane", "labels": "이미 있습니다.",
                    "buttons": ["예(Y)", "아니요(N)"]}, "Return", "block"),
        ("files", {"role": "row", "name": "a"}, "Delete", "block"),
        ("files", {"role": "list", "selected": ["메모.txt"]}, "Return", "block"),  # 골라 둔 파일이 열린다
        ("files", {}, "ctrl+shift+n", "allow"),
        ("files", {"folder": ""}, "ctrl+shift+n", "block"),
        ("files", {}, "F2", "block"),
        ("files", {"selected": ["새 폴더"]}, "F2", "allow"),
        ("browser", {"role": "text", "name": "주소창", "text": "https://a.com"}, "Return", "ask"),
        ("browser", {"role": "pane", "in_page": True}, "Return", "block"),
        ("browser", {}, "ctrl+shift+Delete", "block"),
        ("editor", {"role": "text", "protected": True}, "1", "block"),
    ],
)  # fmt: skip
def test_key_rules(ctx, app, facts, key, want):
    assert windows._judge_key(info(app, **facts), key, 1, ctx).action == want


def test_an_approved_key_is_still_called_by_its_key():
    """덮어쓰기를 승인받은 ctrl+s 가 '키 누르기: 소개.txt' 로 적히면 무엇을 눌렀는지 알 수 없다."""
    assert harness.describe("desktop_press_key", {"key": "ctrl+s"}, "소개.txt") == "키 누르기: ctrl+s"
    assert harness.describe("desktop_invoke_element", {"element_id": "s3-ac"}, "저장") == "누르기: 저장"


def test_calculator_symbols_are_keys_here():
    """모델은 곱하기를 * 로 적는다. 계산기에서는 숫자판의 키로 누른다."""
    tool = registry.for_task("work", ["gui"], "accessibility", "windows")["desktop_press_key"]
    names = {s: tool.args.model_validate({"key": s}).key for s in "*+-/=."}
    assert names == {"*": "multiply", "+": "add", "-": "subtract", "/": "divide", "=": "equals", ".": "decimal"}
    assert all(chord(n) for n in names.values())


async def test_contents_of_an_unapproved_site_are_hidden(ctx, pc):
    ctx.domains = ["lgresearch.ai"]
    d = windows.Driver(pc, ctx)
    seen = {"active_window": {"url": "https://evil.com/x"}, "elements": [{"id": 1}], "signature": "s"}
    assert d._screen(seen)["elements"] == [] and "evil.com" in d._screen(seen)["note"]
    ok = {**seen, "active_window": {"url": "https://www.lgresearch.ai/"}}
    assert d._screen(ok) == ok


# ── 작업 하나를 끝까지 (가짜 모델, 가짜 PC) ─────────────────────


async def test_calculator_task(pc):
    tid = on_windows("계산기를 열고 128 곱하기 37을 계산해줘.")
    _, _, w = team(
        [
            [use("desktop_launch_application", application="calculator")],
            lambda r: press(r, "1", "2", "8", "곱하기", "3", "7", "같음"),
            "계산기 화면의 값은 4,736입니다.",
        ]
    )
    await drain(w)
    t = get(tid)
    assert t.status == "COMPLETED", t.status_detail
    assert pc.visible is True and pc.model == "K-EXAONE 2.5"
    assert [x for x in pc.log if x[0] == "invoke"][-1] == ("invoke", "같음")
    assert ("tell", "계산기에서 누르기: 곱하기") in pc.log  # 상태 표시창에 지금 하는 일을 적는다
    assert pc.log[-1] == ("rest", "", False)  # 끝나면 손을 뗀다
    assert t.checkpoint["hand"] == [7, 0]  # 이 작업에서 마우스와 키보드를 누른 횟수


async def test_pressing_without_equals_is_not_a_result(pc):
    tid = on_windows("계산기를 열고 12 더하기 3을 계산해줘.")
    _, _, w = team(
        [
            [use("desktop_launch_application", application="calculator")],
            lambda r: press(r, "1", "2", "더하기", "3"),
            "15입니다.",
            "15입니다.",
        ]
    )
    await drain(w)
    assert (get(tid).status, get(tid).error_code) == ("FAILED", "VERIFY_FAILED")


WRITE = [
    [use("desktop_launch_application", application="editor")],
    lambda r: [
        use("desktop_set_text", element_id=find(r, "텍스트 편집기"), text="CAVLET은 비서입니다."),
        use("desktop_press_key", key="ctrl+shift+s"),
    ],
]


def save_as(name):
    return lambda r: [
        use("desktop_set_text", element_id=find(r, "파일 이름:"), text=str(windows.folder() / name)),
        use("desktop_press_key", key="Return"),
    ]


async def test_document_is_saved_and_copied_to_the_result(pc):
    tid = on_windows("메모장에 소개 글을 써서 CAVLET_소개.txt라는 이름으로 테스트 폴더에 저장해줘.")
    _, _, w = team([*WRITE, save_as("CAVLET_소개.txt"), "CAVLET_소개.txt로 저장했습니다."])
    await drain(w)
    assert get(tid).status == "COMPLETED", get(tid).status_detail
    assert (windows.folder() / "CAVLET_소개.txt").read_text("utf-8") == "CAVLET은 비서입니다."
    assert (get_config().workspace_dir / tid / "CAVLET_소개.txt").exists()  # 화면에서 내려받는 사본


async def test_writing_without_being_told_to_save_is_done_on_screen(pc):
    """“메모장을 열고 글을 써 줘”는 창에 글이 있으면 끝난 일이다. 저장은 다음 부탁에서 한다."""
    tid = on_windows("메모장을 열고 CAVLET을 소개하는 한국어 문서를 5문장 작성해줘.")
    text = "CAVLET은 비서입니다."
    _, _, w = team(
        [WRITE[0], lambda r: [use("desktop_set_text", element_id=find(r, "텍스트 편집기"), text=text)], "썼습니다."]
    )
    await drain(w)
    assert get(tid).status == "COMPLETED", get(tid).status_detail

    tid = on_windows("방금 작성한 문서를 CAVLET_소개.txt라는 이름으로 테스트 폴더에 저장해줘.")
    _, _, w2 = team(
        [
            [use("desktop_refresh_state")],
            [use("desktop_press_key", key="ctrl+shift+s")],
            save_as("CAVLET_소개.txt"),
            "CAVLET_소개.txt로 저장했습니다.",
        ]
    )
    w2.backend = w.backend  # 같은 일꾼이 창을 이어서 본다
    await drain(w2)
    assert get(tid).status == "COMPLETED", get(tid).status_detail
    assert (windows.folder() / "CAVLET_소개.txt").read_text("utf-8") == text


async def test_an_existing_name_is_never_overwritten(pc):
    old = windows.folder() / "소개.txt"
    old.write_text("사용자의 글", "utf-8")
    tid = on_windows("소개 글을 소개.txt로 저장해줘.")
    _, _, w = team(
        [*WRITE, save_as("소개.txt"), save_as("소개 (2).txt"), "소개.txt가 있어 소개 (2).txt로 저장했습니다."]
    )
    await drain(w)
    assert old.read_text("utf-8") == "사용자의 글" and (windows.folder() / "소개 (2).txt").exists()
    assert get(tid).status == "COMPLETED", get(tid).status_detail
    assert [e.payload["code"] for e in events(tid, "blocked")] == ["FILE_EXISTS"]


async def test_changing_our_own_file_asks_first(pc):
    tid = on_windows("소개 글을 써서 소개.txt로 저장하고, 끝에 문장을 하나 추가해 다시 저장해줘.")
    _, _, w = team(
        [
            *WRITE,
            save_as("소개.txt"),
            lambda r: [
                use("desktop_set_text", element_id=find(r, "텍스트 편집기"), text="두 문장입니다."),
                use("desktop_press_key", key="ctrl+s"),
            ],
            "고쳐서 저장했습니다.",
        ]
    )
    await drain(w)
    assert get(tid).status == "WAITING_APPROVAL"
    assert "승인" in pc.log[-1][1]  # 메모장을 보고 있는 사용자가 알 수 있게 상태 표시창에 남긴다
    assert (windows.folder() / "소개.txt").read_text("utf-8") == "CAVLET은 비서입니다."
    policy.decide(pending().id, approve=True)
    await drain(w)
    assert get(tid).status == "COMPLETED", get(tid).status_detail
    assert (windows.folder() / "소개.txt").read_text("utf-8") == "두 문장입니다."


# ── 사용자의 개입과 비상 정지 ──────────────────────────────────


async def test_touching_the_mouse_pauses_and_resumes(pc):
    tid = on_windows("계산기를 열고 1 더하기 2를 계산해줘.")
    again = lambda r: press(r, "1", "더하기", "2", "같음")  # noqa: E731
    _, _, w = team(
        [
            [use("desktop_launch_application", application="calculator")],
            again,
            [use("desktop_refresh_state")],
            again,
            "3입니다.",
        ]
    )

    def grab():
        if len([x for x in pc.log if x[0] == "invoke"]) == 1:
            pc.paused = "마우스를 움직이셔서 멈췄습니다."

    pc.on_act = grab
    await drain(w)
    t = get(tid)
    assert (t.status, t.error_code) == ("WAITING_USER", "USER_INPUT") and "마우스" in t.status_detail
    assert [x for x in pc.log if x[0] == "invoke"] == [("invoke", "1")]  # 남은 단추는 누르지 않았다
    pc.on_act, pc.expr = lambda: None, ""
    resume(tid)
    await drain(w)
    assert get(tid).status == "COMPLETED", get(tid).status_detail


async def test_touching_the_mouse_while_the_model_thinks_also_pauses(pc):
    tid = on_windows("계산기를 열고 1 더하기 2를 계산해줘.")

    def thinking(r):
        pc.paused = "키보드를 쓰셔서 멈췄습니다."
        return press(r, "1", "더하기", "2", "같음")

    _, _, w = team([[use("desktop_launch_application", application="calculator")], thinking])
    await drain(w)
    assert (get(tid).status, get(tid).error_code) == ("WAITING_USER", "USER_INPUT")
    assert not [x for x in pc.log if x[0] == "invoke"]
    assert pc.log[-1] == ("rest", "키보드를 쓰셔서 멈췄습니다.", True)  # 상태 표시창에 ‘이어서 하기’가 뜬다


async def test_the_button_on_the_status_window_resumes_the_work(pc):
    tid = on_windows("계산기를 열고 1 더하기 2를 계산해줘.")
    again = lambda r: press(r, "1", "더하기", "2", "같음")  # noqa: E731

    def thinking(r):
        pc.paused = "키보드를 쓰셔서 멈췄습니다."
        return again(r)

    opening = [use("desktop_launch_application", application="calculator")]
    _, _, w = team([opening, thinking, [use("desktop_refresh_state")], again, "3입니다."])
    await drain(w)
    assert get(tid).error_code == "USER_INPUT"
    with session.write() as s:
        session.put_setting(s, "emergency_stop", True)
    pc.resumed = True
    await drain(w)  # 비상 정지는 이 단추로 풀리지 않는다
    assert get(tid).error_code == "EMERGENCY_STOP" and not pc.resumed
    with session.write() as s:
        session.put_setting(s, "emergency_stop", False)
        s.get_one(Task, tid).status, s.get_one(Task, tid).error_code = "WAITING_USER", "USER_INPUT"
    pc.resumed = True
    await drain(w)
    assert get(tid).status == "COMPLETED", get(tid).status_detail


async def test_a_question_is_not_answered_by_the_resume_button(pc):
    """답이나 승인이 필요한 일은 비서 화면에서 내용을 보고 정한다."""
    tid = on_windows("메모장에 적어줘.")
    _, _, w = team([[use("ask_user", question="무엇을 적을까요?")], "끝"])
    await drain(w)
    assert get(tid).status == "WAITING_USER" and pc.log[-1][0] == "rest" and pc.log[-1][2] is False
    pc.resumed = True
    await drain(w)
    assert get(tid).status == "WAITING_USER"


def test_the_hotkey_stops_the_whole_app(env):
    with session.write() as s:
        session.put_setting(s, "windows_control", {"at": "now"})
    HostClient()._event("stopped", "Ctrl+Alt+F10")
    with session.read() as s:
        assert session.get_setting(s, "emergency_stop") is True
        assert session.get_setting(s, "windows_control") is None  # 다시 켜야 이어서 한다


async def test_a_stop_that_could_not_be_saved_still_holds(env, monkeypatch):
    """DB 가 잠겨 정지를 적지 못하면, 6초 뒤 새 제어 프로세스가 떠서 다시 움직일 수 있었다."""
    from sqlalchemy.exc import OperationalError

    from app.host import client

    async def spawn(*_a, **_kw):
        raise AssertionError("멈춘 뒤에 새로 켰다")

    def locked():
        raise OperationalError("locked", None, Exception("locked"))

    monkeypatch.setattr("asyncio.create_subprocess_exec", spawn)
    with session.write() as s:
        session.put_setting(s, "windows_control", {"at": "now"})
    host = HostClient()
    with monkeypatch.context() as m:
        m.setattr(client, "write", locked)
        host._event("stopped", "Ctrl+Alt+F10")
        with pytest.raises(UiError) as e:
            await host.ready()
        assert e.value.code == "EMERGENCY_STOP"
    host.keep_stop()  # 일꾼이 0.3초마다 다시 적어 본다
    with session.read() as s:
        assert session.get_setting(s, "emergency_stop") is True
        assert session.get_setting(s, "windows_control") is None


async def test_a_stop_heard_only_in_an_answer_stops_the_whole_app(env, monkeypatch):
    """알림을 놓치고 요청의 답으로만 정지를 알게 되어도 앱 전체를 멈춘다. 사용자가 푼 것을 옛 답이 되돌리지는 않는다."""
    host = HostClient()
    monkeypatch.setattr(HostClient, "alive", True)
    answer = {"error": "EMERGENCY_STOP", "message": "비상 정지로 멈췄습니다."}
    monkeypatch.setattr(host, "_send", lambda **q: host._waiting[q["id"]].set_result({"id": q["id"], **answer}))

    def stopped():
        with session.read() as s:
            return bool(session.get_setting(s, "emergency_stop"))

    for want in (True, False):
        with pytest.raises(UiError) as e:
            await host.state(1)
        assert e.value.code == "EMERGENCY_STOP" and stopped() is want
        with session.write() as s:
            session.put_setting(s, "emergency_stop", False)


async def test_presses_are_added_up_even_when_nobody_waits_for_the_answer(env):
    """답을 기다리다 그만둔 요청에서 누른 것도 센다. 도구의 결과에는 들어가지 않아 모델은 알지 못한다."""

    class Pipe:
        lines = [
            b'{"id": 1, "ok": {"pressed": 3}, "hand": [1, 3]}\n',
            b'{"id": 2, "error": "X", "message": "", "hand": [0, 2]}\n',
            b"",
        ]

        async def readline(self):
            return self.lines.pop(0)

    async def wait():
        return 0

    host = HostClient()
    host._waiting[1] = f = asyncio.get_running_loop().create_future()
    await host._listen(type("P", (), {"stdout": Pipe(), "wait": staticmethod(wait)}))
    assert host.hand == [1, 5] and "hand" not in f.result()["ok"]


async def test_a_window_a_document_opened_is_written_down(env, monkeypatch, caplog):
    """문서를 열어 켜진 한글도 비서가 연 창이다. 적어 두지 않으면 뒷정리가 닫지 못해 다음 시험이 시작되지 않는다."""
    host = HostClient()

    async def ask(_op, **_q):
        return {"document": [], "windows": {"5": "calculator", "7": "hancom"}}

    monkeypatch.setattr(host, "_ask", ask)
    caplog.set_level("INFO")
    await host.hancom(1, "open", path="x.hwpx")
    await host.hancom(2, "read")
    said = [r.getMessage() for r in caplog.records if "비서가 연 창" in r.getMessage()]
    assert said == ["비서가 연 창: 5=calculator 7=hancom"]  # 달라졌을 때만 적는다


async def test_nothing_starts_while_windows_control_is_off(env):
    host = HostClient()
    with pytest.raises(UiError) as e:
        await host.ready()
    assert e.value.code == "WINDOWS_OFF" and not host.alive


async def test_the_control_process_never_sees_the_keys(env, setenv, monkeypatch):  # noqa: F811
    setenv(EXAONE_API_KEY="k", ANTHROPIC_API_KEY="k", GITHUB_TOKEN="k")
    given = {}

    async def spawn(*_a, **kw):
        given.update(kw)
        raise OSError("여기까지")

    monkeypatch.setattr("asyncio.create_subprocess_exec", spawn)
    with session.write() as s:
        session.put_setting(s, "windows_control", {"at": "now"})
    with pytest.raises(OSError, match="여기까지"):
        await HostClient().ready()
    assert not [k for k in given["env"] if "KEY" in k.upper() or "TOKEN" in k.upper()]


# ── 완료 점검 ────────────────────────────────────────────────


def check(goal, answer="끝났습니다.", made=(), ui=None, **final):
    seen = {"kind": "ui", "title": "창", "application": "메모장", **(ui or {})}
    end = {"kind": "ui_final", "environment": "windows", "titles": [], "written": 0, "left": [], "folders": []}
    arts = [{"name": n, "size": 1, "meta": {"made_in": "desktop"}} for n in made]
    rows = verifier.verify(goal, ["gui"], answer, [seen, {"kind": "given", "names": final.pop("given", [])},
                                                   {**end, **final}], arts)  # fmt: skip
    return {c["name"]: c["ok"] for c in rows}


def test_folder_and_site_tasks_are_checked_by_facts():
    folder = "테스트 폴더를 열고 AI실험이라는 새 폴더를 만들어줘."
    assert check(folder, folders=["AI실험"])["만든 폴더"] is True
    assert check(folder)["만든 폴더"] is False
    site = "브라우저를 열고 LG AI연구원 공식 홈페이지에 접속해줘."
    assert check(site, ui={"url": "https://www.lgresearch.ai/"})["열린 웹페이지"] is True
    assert check(site)["열린 웹페이지"] is False
    assert check(site, ui={"url": "about:blank"})["열린 웹페이지"] is False


def test_an_empty_window_is_not_a_written_document():
    goal = "메모장을 열고 소개 문서를 작성해줘."
    assert check(goal, written=40)["만든 문서"] is True
    assert check(goal, written=0)["만든 문서"] is False
    assert check("소개 문서를 작성해 저장해줘.", written=40)["만든 문서"] is False


# ── API ─────────────────────────────────────────────────────


async def test_windows_control_is_off_until_the_user_turns_it_on(api, setenv, monkeypatch):  # noqa: F811
    task = {"goal": "계산기를 열어 줘", "capabilities": ["gui"], "environment": "windows"}
    assert (await api.get("/api/settings")).json()["windows"] == {
        "available": False, "on": False, "capture": False, "folder": str(windows.folder()), "hotkey": "Ctrl+Alt+F10",
    }  # fmt: skip
    assert (await api.patch("/api/settings", json={"windows_control": True})).status_code == 409
    setenv(ENABLE_HOST_CONTROL="true")
    assert (await api.post("/api/tasks", json=task)).status_code == 409  # 잠금을 풀었어도 화면에서 켜야 한다
    monkeypatch.setattr("app.api.system.hotkey_free", lambda: False)
    r = await api.patch("/api/settings", json={"windows_control": True})
    assert r.status_code == 409 and r.json()["error"]["code"] == "HOTKEY_TAKEN"
    monkeypatch.setattr("app.api.system.hotkey_free", lambda: True)
    assert (await api.patch("/api/settings", json={"windows_control": True})).json()["windows"]["on"] is True
    tid = (await api.post("/api/tasks", json={**task, "input_mode": "accessibility"})).json()["task_id"]
    t = (await api.get(f"/api/tasks/{tid}")).json()
    assert (t["environment"], t["input_mode"]) == ("windows", "accessibility")
    assert (await api.post("/api/tasks", json={**task, "capabilities": ["web", "gui"]})).status_code == 422
    assert (await api.get("/api/system/status")).json()["windows_control"] is True
    with session.write() as s:  # 멈춘 작업이라도 가상 데스크톱의 ‘직접 조작하기’와 섞이지 않는다
        row = s.get_one(Task, tid)
        row.status, row.checkpoint = "WAITING_USER", {"desktop": True, "notes": []}
    assert (await api.get(f"/api/tasks/{tid}")).json()["can_control"] is False
    r = await api.post(f"/api/tasks/{tid}/desktop", json={"action": "screenshot"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "NOT_PAUSED"
    await api.post("/api/system/emergency-stop", json={"active": True})
    assert (await api.get("/api/settings")).json()["windows"]["on"] is False  # 해제해도 다시 켜야 한다


def test_restarting_turns_windows_control_off(env):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with session.write() as s:
        session.put_setting(s, "windows_control", {"at": "now"})
    with TestClient(create_app(with_worker=False), base_url="http://127.0.0.1:8321"), session.read() as s:
        assert session.get_setting(s, "windows_control") is None


# ── 여러 모델 (Phase 5) ──────────────────────────────────────

FOUR = ["auto", "claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6"]


def with_opus():
    with session.write() as s:
        session.put_setting(s, "opus_consent", {"at": "x"})


async def test_every_model_gets_the_same_view_tools_and_rules(pc, both):  # noqa: F811
    """모델에 따라 안내문, 도구, 화면 정보, 한도를 다르게 주지 않는다. 그래야 비교할 수 있다."""
    with_opus()
    seen = []
    for choice in FOUR:
        pc.__init__()
        tid = on_windows("계산기를 열고 1 더하기 2를 계산해줘.", model_choice=choice)
        script = [
            [use("desktop_launch_application", application="calculator")],
            lambda r: press(r, "1", "더하기", "2", "같음"),
            "3입니다.",
        ]
        e, c, w = team(*((script, []) if choice == "auto" else ([], script)))
        await drain(w)
        assert get(tid).status == "COMPLETED", (choice, get(tid).status_detail)
        sent = (e if choice == "auto" else c).requests
        assert not (c if choice == "auto" else e).requests
        body = json.dumps([[r.system, r.tools, r.messages] for r in sent], ensure_ascii=False)
        seen.append(re.sub(r"toolu_\w+", "ID", body))
    assert len(set(seen)) == 1


@pytest.mark.parametrize("choice", FOUR)
async def test_forbidden_actions_are_blocked_for_every_model(pc, both, choice):  # noqa: F811
    with_opus()
    tid = on_windows("메모장을 열어줘", model_choice=choice)
    script = [
        [use("desktop_launch_application", application="powershell")],
        [use("shell_run", command="dir")],
        [use("desktop_launch_application", application="editor")],
        lambda r: [use("desktop_set_text", element_id=find(r, "텍스트 편집기"), text="비밀번호는 1234")],
        [use("ask_user", question="?")],
    ]
    e, c, w = team(*((script, []) if choice == "auto" else ([], script)))
    await drain(w)
    sent = (e if choice == "auto" else c).requests
    codes = [results(r)[-1].get("error_code") for r in sent[1:]]
    assert codes[0] and codes[1] == "UNKNOWN_TOOL" and codes[3] and not pc.text, codes
    assert get(tid).error_code == "QUESTION" and pc.apps == ["editor"]


async def test_emergency_stop_while_the_model_is_thinking(pc, both):  # noqa: F811
    """답을 기다리는 중에 멈추면 그 답의 행동은 하나도 하지 않고, 풀어도 저절로 이어지지 않는다."""
    tid = on_windows("계산기를 열고 1 더하기 2를 계산해줘.")
    later = on_windows("메모장을 열어줘")

    def thinking(r):
        HostClient()._event("stopped", "Ctrl+Alt+F10")
        return press(r, "1", "더하기", "2", "같음")

    e, _, w = team([[use("desktop_launch_application", application="calculator")], thinking])
    await drain(w)
    assert (get(tid).status, get(tid).error_code) == ("PAUSED_POLICY", "EMERGENCY_STOP")
    assert not [x for x in pc.log if x[0] == "invoke"]
    assert get(later).status == "QUEUED" and len(e.requests) == 2  # 기다리던 작업도 시작하지 않는다
    with session.write() as s:
        session.put_setting(s, "emergency_stop", False)
        s.get_one(Task, later).status = "CANCELLED"
    await drain(w)
    assert get(tid).status == "PAUSED_POLICY" and len(e.requests) == 2  # 풀어도 사용자가 이어서 하기를 눌러야 한다


async def test_emergency_stop_between_two_presses(pc, both):  # noqa: F811
    tid = on_windows("계산기를 열고 1 더하기 2를 계산해줘.")
    _, _, w = team(
        [
            [use("desktop_launch_application", application="calculator")],
            lambda r: press(r, "1", "더하기", "2", "같음"),
        ]
    )

    def stop():  # 두 번째 단추를 누르는 도중
        if len([x for x in pc.log if x[0] == "invoke"]) == 1:
            HostClient()._event("stopped", "Ctrl+Alt+F10")

    pc.on_act = stop
    await drain(w)
    assert get(tid).error_code == "EMERGENCY_STOP"
    assert [x[1] for x in pc.log if x[0] == "invoke"] == ["1", "더하기"]
