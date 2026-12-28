"""K-EXAONE Computer Use: 글로 다루는 가상 데스크톱. 모델은 가짜, 컨테이너 시험의 프로그램은 진짜다."""

import json
import time

import pytest

from app.agents import harness, prompts, verifier
from app.agents.backend import Runtime
from app.core import policy
from app.core.config import Config, get_config
from app.providers.base import ModelRequest, ProviderError
from app.providers.fake import use
from app.providers.models import EXAONE
from app.tools import desktop, files, gui, registry
from app.tools.base import ToolContext
from app.tools.ui_driver import UiError
from tests.test_api import api  # noqa: F401 준비물
from tests.test_engine import drain, events, get, make_task, pending, resume
from tests.test_exaone import both, exaone, setenv, team  # noqa: F401 상태를 만드는 준비물
from tests.test_gui import needs_docker

TOOL_NAMES = {
    f"desktop_{n}"
    for n in (
        "list_applications launch_application get_active_window get_ui_tree find_element invoke_element set_text "
        "read_text select_item scroll press_key focus_window close_window refresh_state"
    ).split()
}


# ── 방식과 도구 ──────────────────────────────────────────────


def test_each_mode_gets_only_its_own_tools():
    by_text = registry.for_task("work", ["gui"], "accessibility")
    vision = registry.for_task("work", ["gui"], "vision")
    assert by_text.keys() == TOOL_NAMES | {"ask_user"}  # 파일을 바로 쓰는 지름길도 없다
    assert not TOOL_NAMES & vision.keys() and {"screenshot", "desktop_open_app", "files_write"} <= vision.keys()
    assert vision.keys() == registry.for_task("work", ["gui"]).keys()
    defs = registry.definitions(by_text)
    assert all("input_schema" in d for d in defs)  # 그림을 쓰는 Claude 전용 도구 세트가 섞이지 않는다


def test_hybrid_cannot_be_turned_on():
    with pytest.raises(ValueError, match="아직 만들지 않았습니다"):
        Config(enable_hybrid_desktop=True)


# ── 정책 ────────────────────────────────────────────────────


def info(**kw):
    return {
        "role": "button",
        "name": "",
        "application": "mousepad",
        "window": "x",
        "window_kind": "frame",
        "labels": "",
        "buttons": [],
        "document_sha": "s",
        "document_bytes": 3,
        "titles": [],
        "menu_open": False,
        "protected": False,
        "signature": "g",
        **kw,
    }


FILES = {"application": "pcmanfm"}
BROWSER = {"application": "Firefox", "role": "text", "name": "Search with Google or enter address"}
SAVING = {"window_kind": "file chooser", "window": "Save As", "buttons": ["Cancel", "Save"]}
OPENING = {"window_kind": "file chooser", "window": "Open File", "buttons": ["Cancel", "Open"]}
CHANGED = {"window": "*/work/메모.txt - Mousepad"}
CLOSING = {"window_kind": "alert", "window": "Save Changes", "buttons": ["Cancel", "Don't Save", "Save"]}
COMMAND = {"application": "pcmanfm", "window_kind": "dialog", "window": "Run a command", "buttons": ["Cancel", "OK"]}
REPLACING = {
    "window_kind": "alert",
    "window": "Question",
    "labels": "A file named “메모.txt” already exists. Do you want to replace it?",
    "buttons": ["Cancel", "Replace"],
}


@pytest.mark.parametrize(
    ("facts", "want"),
    [
        (info(name="확인"), "allow"),
        (info(**FILES, role="menu item", name="Tools > Run a Command in Current Folder..."), "block"),
        (info(**FILES, role="menu item", name="Open Current Folder in Terminal"), "block"),
        (info(**FILES, role="menu item", name="Open With..."), "block"),
        (info(**FILES, name="Home Folder"), "block"),
        (info(**{**FILES, "window": "work"}, name="Go > Parent Folder"), "block"),
        (info(**{**FILES, "window": "보관"}, name="Parent Folder"), "allow"),
        (info(**FILES, name="Jump to", file_name="/etc"), "block"),  # 붙여 넣은 주소도 여기서 걸린다
        (info(**OPENING, name="Open", file_name="/etc/passwd"), "block"),
        (info(**OPENING, name="Open", file_name="/work/메모.txt"), "allow"),
        (info(application="Firefox", role="menu item", name="Web Developer Tools"), "block"),
        (info(**SAVING, role="toggle button", name="File System Root"), "block"),
        (info(**FILES, role="row", name="run.sh", columns={"Description": "shell script"}), "block"),
        (info(**FILES, role="row", name="메모.txt", columns={"Description": "Plain text document"}), "allow"),
        (info(**FILES, role="row", name="보관", columns={"Description": "Folder"}), "allow"),
        (info(**FILES, role="menu item", name="Edit > Remove", selected=["a.txt"]), "ask"),
        (info(**FILES, role="menu item", name="Move to Trash"), "ask"),
        (info(role="menu item", name="Edit > Delete Line"), "allow"),  # 편집기에서 글을 지우는 일
        (info(**CHANGED, role="menu item", name="File > Save"), "ask"),
        (info(window="*메모.txt - Mousepad", name="Save"), "ask"),  # 제목에 경로가 없어도 있는 파일이다
        (info(window="*Untitled 1 - Mousepad", role="menu item", name="Save"), "allow"),  # 저장 창이 이름을 묻는다
        (info(window="/work/메모.txt - Mousepad", role="menu item", name="Save"), "allow"),  # 바뀐 것이 없다
        (info(window="/work/메모.txt - Mousepad", role="menu item", name="Save All"), "ask"),  # 뒤의 탭은 모른다
        (info(**CLOSING, name="Save", titles=["Save Changes", "*Untitled 1 - Mousepad"]), "allow"),
        (info(**CLOSING, name="Save", titles=["Save Changes", "*/work/메모.txt - Mousepad"]), "ask"),
        (info(**CLOSING, name="Save", titles=["Warning", "/work/메모.txt - Mousepad"]), "ask"),  # 밖에서 바뀐 파일
        (info(**COMMAND, name="OK"), "block"),
        (info(**COMMAND, name="Cancel"), "allow"),
        (info(**SAVING, name="Save", file_name="/work/새 글.txt"), "allow"),
        (info(**SAVING, name="Save", file_name="/home/agent/x.txt"), "block"),
        (info(**REPLACING, name="Replace"), "ask"),
        (info(**REPLACING, name="Cancel"), "allow"),
        (info(window="Find and Replace", window_kind="dialog", name="Replace"), "allow"),
    ],
)
def test_press_policy(facts, want):
    assert desktop._judge_press(facts).action == want


@pytest.mark.parametrize(
    ("facts", "text", "want"),
    [
        (info(role="text"), "회의는 3시", "allow"),
        (info(role="text"), "비밀번호는 1234", "block"),
        (info(**SAVING, role="text", name="Name"), "/work/메모.txt", "allow"),
        (info(**SAVING, role="text", name="Name"), "메모.txt", "allow"),
        (info(**SAVING, role="text", name="Name"), "/work/../etc/passwd", "block"),
        (info(**SAVING, role="text", name="Name"), "~/x.txt", "block"),
        (info(**FILES, role="text"), "/etc", "block"),
        (info(**FILES, role="text"), "sftp://host/x", "block"),
        (info(**BROWSER), "https://a.com", "block"),
        (info(**BROWSER), "about:config", "block"),
        (info(**BROWSER), "file:///work/../etc/passwd", "block"),
        (info(**BROWSER), "file:///work/목록.csv", "allow"),
        (info(**COMMAND, role="text"), "sh -c 'echo x > /work/메모.txt'", "block"),
    ],
)
def test_text_policy(facts, text, want):
    assert desktop._judge_text(facts, text).action == want


@pytest.mark.parametrize(
    ("facts", "key", "want"),
    [
        (info(**CHANGED, role="text"), "ctrl+s", "ask"),
        (info(**CHANGED, role="text"), "ctrl+shift+s", "allow"),
        (info(**CHANGED, role="text"), "s", "allow"),
        # 열린 메뉴에서는 글자 하나가 저장·실행이다
        *((info(**CHANGED, role="text", menu_open=True), k, "block") for k in ("s", "Return", "space", "ctrl+s")),
        *((info(**CHANGED, menu_open=True), k, "allow") for k in ("Escape", "Down")),
        *((info(**CHANGED, role="text"), k, "block") for k in ("alt+f", "F10", "Menu", "shift+F10", "super+r")),
        # 질문 창의 단추는 글쇠로 누를 수 없고, 저장 같은 단축키는 통하지 않는다
        *((info(**REPLACING, role="button", name="Cancel"), k, "block") for k in ("alt+r", "r", "ctrl+s", "KP_Space")),
        *((info(**SAVING, role="text", name="Name"), k, "block") for k in ("alt+s", "alt+Home", "ISO_Enter")),
        (info(**FILES, role="table cell", name="run.sh"), "Return", "block"),
        (info(**FILES, role="row", name="a.txt"), "r", "block"),
        (info(**COMMAND, role="text", text="ls"), "Return", "block"),
        (info(role="text", protected=True), "ctrl+c", "block"),
        (info(role="text", protected=True), "1", "block"),
        (info(role="text", protected=True), "Tab", "allow"),
        (info(application="mate-calc", name="="), "7", "allow"),
        (info(role="text"), "Delete", "allow"),
        (info(**FILES, role="row", name="a.txt", selected=["a.txt"]), "Delete", "ask"),
        (info(**FILES, role="row", name="a.txt"), "F4", "block"),
        (info(**FILES, role="row", name="a.txt"), "shift+Delete", "ask"),
        (info(**{**FILES, "window": "work"}, role="row", name="a.txt"), "alt+Up", "block"),
        (info(**{**FILES, "window": "work"}, role="row", name="a.txt"), "BackSpace", "block"),
        (info(**FILES, role="row", name="a.txt"), "alt+Home", "block"),
        (info(**FILES, role="row", name="a.txt"), "alt+Return", "allow"),  # 파일 정보 보기
        (info(**FILES, role="text", text="/etc"), "Return", "block"),
        (info(**OPENING, role="text", text="/etc/passwd"), "Return", "block"),
        (info(**BROWSER, text="https://a.com"), "Return", "block"),
        (info(**BROWSER), "ctrl+shift+k", "block"),
        (info(**REPLACING, role="button", name="Replace"), "Return", "ask"),
        (info(**REPLACING, role="", name=""), "enter", "ask"),  # 초점을 모르면 위험한 단추로 본다
        (info(**SAVING, role="text", name="Name", text="/etc/x"), "Return", "block"),
        (info(**SAVING, role="text", name="Name", text="새 글.txt"), "Return", "allow"),
        (info(role="text"), "Return", "allow"),
    ],
)
def test_key_policy(facts, key, want):
    assert desktop._judge_key(facts, key).action == want


def test_keys_that_press_something_are_not_repeated():
    """저장 창에서 Return 을 여러 번 보내면 뒤의 것이 새로 뜬 '덮어쓸까요' 창에 답해 버린다."""
    name = info(**SAVING, role="text", name="Name", text="메모.txt")
    assert desktop._judge_key(name, "Return", 5).code == "ONE_AT_A_TIME"
    assert desktop._judge_key(info(role="text"), "BackSpace", 5).action == "allow"
    assert desktop._judge_key(info(**FILES, role="row"), "Down", 5).action == "allow"


def test_delete_approval_names_everything_that_goes():
    names = [f"{i}.txt" for i in range(45)]
    d = desktop._judge_key(info(**FILES, role="row", selected=names), "Delete")
    assert d.params["delete"] == names and "45개" in d.summary["details"].values() and "외 25개" in d.summary["target"]


async def test_cleanup_spares_the_desktop_of_another_assistant(env, monkeypatch):
    """2026-12-21 자동 시험의 정리 작업이 쓰고 있던 비서의 가상 데스크톱을 지웠다."""
    calls = []

    async def fake(*args, **_):
        calls.append(args)
        mine = gui._owner()
        return f"pa-desktop-a|{mine}\npa-desktop-b|{mine}\npa-desktop-c|other\npa-desktop-d|\n".encode()

    monkeypatch.setattr(gui, "docker", fake)
    assert await gui.remove_orphans({"a"}) == 2
    assert calls[-1] == ("rm", "-f", "pa-desktop-b", "pa-desktop-d")


def test_overwrite_approval_is_bound_to_the_new_content():
    a, b = (desktop._judge_press(info(**REPLACING, name="Replace", document_sha=x)) for x in "ab")
    assert a.summary["target"] == "메모.txt" and a.params != b.params


# ── 완료 판정 ────────────────────────────────────────────────


def ui(**kw):
    return {"kind": "ui", "application": "mousepad", "title": "제목", "sha256": "x", **kw}


def judged(goal, answer, evidence, made=()):
    arts = [{"name": n, "size": 1, "meta": {"made_in": "desktop"}} for n in made]
    final = [e for e in evidence if e["kind"] == "ui_final"] or [{"kind": "ui_final", "titles": []}]
    rest = [e for e in evidence if e["kind"] != "ui_final"]
    return {c["name"]: c["ok"] for c in verifier.verify(goal, ["gui"], answer, [*rest, *final], arts)}


def test_completion_is_judged_by_screen_and_files():
    assert judged("편집기를 열어 줘", "열었어요", []) == {"결과 정리": True, "화면 확인": False}
    assert all(judged("편집기를 열고 창 제목을 알려 줘", "열었어요", [ui()]).values())
    assert not judged("메모.txt 로 저장해 줘", "했어요", [ui()])["요청한 파일"]
    unsaved = [ui(), {"kind": "ui_final", "titles": ["*/work/메모.txt - Mousepad"]}]
    assert not judged("메모.txt 로 저장해 줘", "했어요", unsaved, ["메모.txt"])["저장 안 한 창"]
    given = [ui(), {"kind": "given", "names": ["메모.txt"]}]
    assert all(judged("메모.txt 를 읽고 요약해 줘", "요약", given).values())  # 읽기만 하면 새 파일이 없어도 된다
    for goal in ("메모.txt 의 시간을 고쳐 줘", "회의 내용을 메모.txt 로 저장해 줘"):
        # 같은 이름의 예전 파일이 있다고 끝난 것이 아니다. 이번에 저장해야 한다
        assert not judged(goal, "했어요", given)["만든 문서"]
        assert not judged(goal, "했어요", given, ["다른 글.txt"])["만든 문서"]
        assert all(judged(goal, "했어요", given, ["메모.txt"]).values())
    two = [ui(), {"kind": "given", "names": ["메모.txt", "예산.csv"]}]
    assert all(judged("예산.csv 를 보고 메모.txt 를 고쳐 줘", "했어요", two, ["메모.txt"]).values())
    assert all(judged("예전에 저장된 메모.txt 의 크기를 알려 줘", "3바이트", given).values())


def test_what_was_not_done_is_not_complete():
    given = [ui(), {"kind": "given", "names": ["메모.txt"]}]
    same = {"kind": "ui_final", "titles": [], "left": ["메모.txt"]}
    for goal in ("메모.txt 를 지워 줘", "메모.txt 에 내일 일정을 적어 줘", "메모.txt 의 제목을 변경해 줘"):
        assert not judged(goal, "했습니다", [*given, same])["만든 문서"], goal
    erased = judged("메모.txt 를 지워 줘", "했습니다", [*given, {**same, "left": []}])
    assert all(erased.values()) and "요청한 파일" not in erased  # 지운 파일을 '저장됨'이라고 알리지 않는다
    open_ = {"kind": "ui_final", "titles": ["*Untitled 1 - Mousepad"]}
    assert not judged("글 편집기에 장보기를 써 줘", "썼어요", [ui(), open_])["저장 안 한 창"]
    assert all(judged("저장하지 말고 편집기에 장보기만 써 줘", "썼어요", [ui(), open_]).values())
    unread = {"kind": "ui_final", "titles": None}
    assert not judged("메모.txt 로 저장해 줘", "했어요", [ui(), unread], ["메모.txt"])["저장 안 한 창"]
    assert not judged("계산기로 17*23 을 계산해 줘", "381입니다", [ui(application="mate-calc", display="17*23")])[
        "계산 결과"
    ]


def test_bold_marks_are_not_part_of_an_address():
    """답에 굵게 적은 주소(**https://…**)를 열어 보지 않은 주소로 보고 되돌려 보냈다(2026-12-22 실제 시험)."""
    page = [{"kind": "page", "url": "https://www.lgresearch.ai/"}]
    for url, ok in (("https://www.lgresearch.ai", True), ("https://example.org", False)):
        checks = verifier.verify("홈페이지를 열어줘", ["web"], f"열었습니다: **{url}**", page, [])
        assert {c["name"]: c["ok"] for c in checks}["근거 주소"] is ok


def test_nobody_is_sent_back_to_save_what_should_not_be_saved():
    """실제 시험(2026-12-22)에서 '작성'이라는 낱말만 보고 되돌려 보내, 저장하지 말라는 글을 저장하게 만들었다."""
    open_ = {"kind": "ui_final", "titles": ["*Untitled 1 - Mousepad"]}
    for goal in (
        "글 편집기를 실행하고 소개 문장을 5개 작성해줘. 저장하지 마.",
        "편집기에 소개 글을 작성해 줘. 파일로 저장하지 마.",
        "저장해 둔 글은 그대로 두고 새 글을 작성해 줘. 저장은 하지 마",
    ):
        assert all(judged(goal, "썼어요", [ui(), open_]).values()), goal
    for goal in ("원래 글은 저장하지 말고 새 이름으로 저장해 줘", "메모는 저장하지 말고 회의록만 파일로 만들어 줘"):
        assert not judged(goal, "했어요", [ui(), open_])["만든 문서"], goal


def test_second_check_looks_at_the_last_screen():
    """첫 점검에서 저장 안 한 창이 걸려 저장했으면 통과해야 한다."""
    before, after = ({"kind": "ui_final", "titles": [t]} for t in ("*/work/메모.txt - Mousepad", "메모"))
    assert all(judged("메모.txt 로 저장해 줘", "했어요", [ui(), before, after], ["메모.txt"]).values())


@pytest.mark.parametrize(
    "goal",
    [
        "섭씨 30도를 화씨로 바꿔 줘",
        "배달비를 추가해서 계산해 줘",
        "저장해 둔 메모.txt 를 요약해 줘",
        "저장하지 말고 메모.txt 를 열어만 줘",
        "계산기에서 등호 단추가 무슨 색인지 알려 줘",
    ],
)
def test_reading_does_not_need_a_new_file(goal):
    assert all(judged(goal, "답", [ui(), {"kind": "given", "names": ["메모.txt"]}]).values())


def test_empty_file_is_reported_as_empty():
    arts = [{"name": "목록.txt", "size": 0, "meta": {"made_in": "desktop"}}]
    checks = verifier.verify(
        "목록.txt 로 저장해 줘", ["gui"], "했어요", [ui(), {"kind": "ui_final", "titles": []}], arts
    )
    assert "빈 파일: 목록.txt" in next(c["detail"] for c in checks if c["name"] == "만든 문서" and not c["ok"])


@pytest.mark.parametrize(
    ("shown", "answer", "ok"),
    [
        ("2185.714", "약 2,186원입니다", True),
        ("2185.714", "약 2,187원입니다", False),
        ("0.125", "0.13입니다", True),
        ("0.3", "0 입니다", False),
        ("1.5×10¹⁵", "1,500,000,000,000,000입니다", True),
        ("1.5×10¹⁵", "1.5×10¹⁵입니다", True),
        ("1.5×10¹⁵", "1.6×10^15입니다", False),
        ("15300", "답은 15,300원입니다.", True),
        ("2185.7142857", "약 2185.71입니다", True),
        ("2185.7142857", "약 2185.72입니다", False),
        ("15300", "답은 15200입니다", False),
        ("−5", "-5 입니다", True),
    ],
)
def test_calculator_value_must_appear_in_answer(shown, answer, ok):
    ev = [ui(application="mate-calc", display="1+1"), ui(application="mate-calc", display=shown)]
    assert judged("계산해 줘", answer, ev)["계산 결과"] is ok


# ── 실행기 ───────────────────────────────────────────────────


class Screen:
    """컨테이너 대신 쓰는 작은 화면. 누를 때마다 화면이 바뀐다."""

    log: list = []
    n = 0
    stuck = False
    facts: dict = {}

    def __init__(self, _desktop):
        pass

    def _state(self):
        Screen.n += 1
        page = 0 if self.stuck else len(self.log)
        return {
            "snapshot_id": f"s{self.n}",
            "active_window": {"application": "mousepad", "title": "문서"},
            "windows": [{"id": f"s{self.n}-w1", "application": "mousepad", "title": "문서"}],
            "elements": [{"id": f"s{self.n}-1", "role": "button", "name": "다음"}],
            "signature": f"page{page}",
        }

    async def launch(self, app):
        self.log.append(app)

    async def state(self, turn, **_):
        return self._state()

    async def look(self, turn, element_id):
        if element_id == "s0-1":
            raise UiError("STALE_ELEMENT", "화면이 바뀌어 이전 번호는 쓸 수 없습니다.", self._state())
        return info(name="다음", **self.facts)

    async def act(self, turn, verb, element_id, **a):
        self.log.append((turn, verb, element_id, a.get("text")))
        return {"method": "test", "changed": not self.stuck, "state": self._state()}


@pytest.fixture
def screen(monkeypatch, exaone):  # noqa: F811
    class Box:
        def __init__(self, task_id):
            self.task_id, self.started, self.fresh = task_id, False, False

        async def start(self):
            self.fresh = self.fresh or not self.started
            self.started = True

        async def stop(self):
            self.started = False

        async def screenshot(self):
            return b"png"

        async def exec(self, *cmd, stdin=None, **_):
            if cmd[0] == "tee":
                self.given = stdin
            return getattr(self, "given", b"")

        async def list_files(self, deep=False):
            return []

    async def nothing(*_):
        return [], []

    monkeypatch.setattr(Screen, "log", [])
    monkeypatch.setattr(Screen, "stuck", False)
    monkeypatch.setattr(Screen, "facts", {})
    monkeypatch.setattr(desktop, "AtspiDriver", Screen)
    monkeypatch.setattr("app.agents.backend.Desktop", Box)
    monkeypatch.setattr(gui, "export_files", nothing)
    return Screen


def results(request: ModelRequest):
    """모델이 방금 받은 도구 결과."""
    last = request.messages[-1]["content"]
    return [json.loads(b["content"][0]["text"]) for b in last if b["type"] == "tool_result"]


def press(i="s1-1"):
    return use("desktop_invoke_element", element_id=i)


@pytest.mark.parametrize(
    ("kw", "most"),
    [
        ({"caps": ("gui",)}, 20),  # "자동"은 언제나 무료다
        ({"caps": ("gui",), "model_choice": EXAONE}, 20),
        ({"caps": ("web", "gui")}, 20),
        ({"caps": ("gui",), "model_choice": "claude-haiku-5-5"}, 12),
        ({"caps": ("gui",), "model_choice": "claude-opus-5-6"}, 12),
        ({"caps": ("gui",), "model_choice": "모르는-모델"}, 12),
        ({"caps": ("gui",), "environment": "windows"}, 12),
        ({"caps": ("gui",), "environment": "windows", "model_choice": EXAONE}, 12),
        ({"caps": ("web",)}, 12),
        ({"caps": (), "kind": "chat"}, 12),
    ],
)
def test_only_free_work_on_the_virtual_desktop_gets_more_calls(kw, most):
    """사용자가 2026-12-26 에 K-EXAONE 의 가상 데스크톱만 20번으로 늘렸다. 유료 모델과 다른 일의 한도는 그대로다."""
    assert harness.call_limit(get(make_task("일", **kw))) == most


async def test_the_longer_limit_is_told_shown_and_kept(screen):
    """모델에게 알리는 값, 화면에 보이는 값, 실제로 멈추는 값이 같다."""
    from app.api.system import settings
    from app.api.work import get_task

    tid = make_task("찾아 줘", caps=("gui",))
    e, _, w = team([[use("desktop_find_element", query=f"찾을 말 {i}")] for i in range(30)])
    await drain(w)
    t = get(tid)
    assert (t.status, t.error_code, len(e.requests)) == ("FAILED", "LIMIT_MODEL_CALLS", 20), t.status_detail
    assert "20번을 다 썼습니다" in t.status_detail and "모델 호출은 최대 20번이다" in e.requests[0].system
    said = [str(r.messages[-1]) for r in e.requests]
    assert not any("남았습니다" in x and "모델 호출이" in x for x in said[:18])
    assert "모델 호출이 2번 남았습니다" in said[18] and "마지막 모델 호출" in said[19]
    assert events(tid, "model_call")[0].payload["limit"] == 20
    assert get_task(tid)["progress"]["model_limit"] == 20
    limits = settings()["limits"]
    assert (limits["gui_model_calls"], limits["model_calls"]) == (20, 12)


async def test_a_paused_task_is_not_lost_by_switching_to_a_model_with_fewer_calls(api):  # noqa: F811
    """12번을 넘겨 쓴 작업을 유료 모델로 바꿔 이어 가면 곧바로 실패로 끝나 되살릴 수 없었다. 바꾸기 전에 알린다."""
    busy = {"caps": ("gui",), "status": "WAITING_USER"}
    late = make_task("일", checkpoint={"model_calls": 12, "notes": []}, **busy)
    r = await api.post(f"/api/tasks/{late}/resume", json={"model": "claude-haiku-5-5", "message": "이어서"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "LIMIT_MODEL_CALLS", r.text
    assert "12번" in r.json()["error"]["message"]
    t = get(late)
    assert (t.status, t.model_choice, t.checkpoint["notes"]) == ("WAITING_USER", "auto", [])  # 아무것도 바뀌지 않는다
    assert (await api.post(f"/api/tasks/{late}/resume", json={"model": EXAONE})).status_code == 200

    early = make_task("일", checkpoint={"model_calls": 11, "notes": []}, **busy)
    assert (await api.post(f"/api/tasks/{early}/resume", json={"model": "claude-haiku-5-5"})).status_code == 200


async def test_exaone_runs_the_desktop_by_text(screen):
    tid = make_task("편집기를 열고 다음을 눌러 줘", caps=("gui",))
    e, c, w = team([[use("desktop_launch_application", application="editor")], [press()], "눌렀어요"])
    await drain(w)
    t = get(tid)
    assert t.status == "COMPLETED", t.status_detail
    assert t.checkpoint["desktop_mode"] == "accessibility" and not c.requests
    assert e.requests[0].system == prompts.work("accessibility", calls=20)
    assert {d["name"] for d in e.requests[0].tools} == TOOL_NAMES | {"ask_user"}
    assert results(e.requests[1])[0]["state"]["elements"][0]["name"] == "다음"
    texts = [x.payload["text"] for x in events(tid, "action")]
    assert texts == ["프로그램 열기: editor", "누르기: 다음"]  # 사용자에게는 요소 번호 대신 이름을 보여 준다


async def test_only_the_last_action_of_a_turn_carries_the_whole_screen(screen):
    make_task("눌러 줘", caps=("gui",))
    e, _, w = team([[press(), press(), press()], "끝"])
    await drain(w)
    a, b, c = results(e.requests[1])
    assert "state" not in a and a["active_window"] and "state" not in b and "elements" in c["state"]
    assert [x[0] for x in screen.log] == [1, 1, 1]  # 같은 차례에 부탁한 일로 표시된다


async def test_failed_action_stops_the_rest_and_shows_the_current_screen(screen):
    make_task("눌러 줘", caps=("gui",))
    e, _, w = team([[press("s0-1"), press()], "못 했어요", "못 했어요"])
    await drain(w)
    first, second = results(e.requests[1])
    assert first["error_code"] == "STALE_ELEMENT" and first["state"]["elements"]
    assert second["error_code"] == "SKIPPED" and not screen.log


async def test_repeating_without_progress_is_stopped(screen, both):  # noqa: F811
    """요소 번호가 매번 달라도 같은 일이면 알아챈다. Claude 가 연결돼 있어도 몰래 넘기지 않는다."""
    screen.stuck = True
    tid = make_task("눌러 줘", caps=("gui",), model_choice=EXAONE)
    _, c, w = team([[press(f"s{i}-1")] for i in range(1, 9)])
    await drain(w)
    assert (get(tid).status, get(tid).error_code) == ("FAILED", "LOOP_DETECTED")
    assert len(screen.log) == 4 and not c.requests


async def test_remaining_actions_are_told(screen):
    """2026-12-21 실제 작업은 계산기 단추를 하나씩 누르다 저장 직전에 행동 25번을 다 썼다."""
    make_task("눌러 줘", caps=("gui",))
    e, _, w = team([[press() for _ in range(14)], [press() for _ in range(3)], "끝"])
    await drain(w)
    said = [str(r.messages[-1]) for r in e.requests]
    assert "행동이" not in said[1] and "행동이 8번 남았습니다" in said[2]


async def test_changing_only_the_number_of_a_blocked_action_is_a_loop(screen):
    tid = make_task("파일 관리자를 써 줘", caps=("gui",))
    screen.facts = {**FILES, "role": "menu item", "window": "Run a Command", "window_kind": "dialog"}
    _, _, w = team([[press(f"s{i}-1")] for i in range(1, 9)])
    await drain(w)
    assert (get(tid).error_code, screen.log) == ("LOOP_DETECTED", [])


async def test_old_vision_task_does_not_change_its_way(screen, both):  # noqa: F811
    """방식을 적어 두기 전에 화면 그림으로 하던 작업은 K-EXAONE 을 골라도 글 방식으로 바뀌지 않는다."""
    from app.db import session
    from app.db.models import Task

    tid = make_task("눌러 줘", caps=("gui",), model_choice=EXAONE)
    _, _, w = team([ProviderError("BAD_RESPONSE", "이상함", billing="none")])
    await drain(w)
    with session.write() as s:
        t = s.get_one(Task, tid)
        t.checkpoint = {k: v for k, v in t.checkpoint.items() if k != "desktop_mode"} | {"desktop": True}
    resume(tid)
    e, _, w = team([[press()]])
    await drain(w)
    assert get(tid).status == "PAUSED_POLICY" and not e.requests and not screen.log


async def test_desktop_by_text_never_falls_back_to_claude(screen, both):  # noqa: F811
    tid = make_task("눌러 줘", caps=("gui",), model_choice=EXAONE)
    _, c, w = team([[press()], ProviderError("BAD_RESPONSE", "이상함", billing="none")])
    await drain(w)
    assert get(tid).status == "WAITING_USER" and not c.requests
    with pytest.raises(AssertionError):  # 사용자가 '자동'으로 바꿔도 하던 방식을 지킨다
        from app.db import session
        from app.db.models import Task

        with session.write() as s:
            s.get_one(Task, tid).model_choice = "auto"
        resume(tid)
        await drain(w)  # K-EXAONE 각본이 더 없어 여기서 걸린다. Claude 로 갔다면 걸리지 않는다
        assert c.requests
    assert not c.requests


async def test_overwrite_waits_for_the_user(screen):
    screen.facts = {**REPLACING, "name": "Replace"}
    screen.facts.pop("name")
    tid = make_task("메모.txt 를 고쳐 줘", caps=("gui",))
    look = Screen.look

    async def replacing(self, turn, element_id):
        return {**await look(self, turn, element_id), "name": "Replace"}

    screen.look = replacing
    try:
        _, _, w = team([[press()], "안 했어요", "안 했어요"])
        await drain(w)
        assert get(tid).status == "WAITING_APPROVAL" and not screen.log
        a = pending()
        assert a.summary["target"] == "메모.txt"
        policy.decide(a.id, True)
        await drain(w)
        assert len(screen.log) == 1  # 한 번 허락한 만큼만 한다
    finally:
        screen.look = look


async def test_crash_during_an_action_does_not_press_again(screen, monkeypatch):
    import asyncio

    from app.agents import harness

    tid = make_task("눌러 줘", caps=("gui",))
    step = harness.Runner._step

    def crash(self, kind, *a):
        if kind == "tool":
            raise asyncio.CancelledError
        step(self, kind, *a)

    monkeypatch.setattr(harness.Runner, "_step", crash)
    _, _, w = team([[press()]])
    await w.run_one(w.claim())
    monkeypatch.setattr(harness.Runner, "_step", step)
    resume(tid)
    e, _, w = team(["끝", "끝"])
    await drain(w)
    assert len(screen.log) == 1 and results(e.requests[0])[0]["error_code"] == "INTERRUPTED"


def test_earlier_results_are_newest_text_files_only(env):
    from app.db import session
    from app.db.models import Task

    old, new, private, me = (make_task(x) for x in ("a", "b", "c", "d"))
    with session.write() as s:
        s.get_one(Task, private).checkpoint = {"private": True}
    files.save(old, "메모.txt", b"old")
    files.save(new, "메모.txt", "새것".encode())
    files.save(new, "결과 보고.md", b"x", meta={"made_by": "app"})
    files.save(new, "그림.png", b"\x89PNGx")
    files.save(private, "비밀.txt", b"x")
    files.save(me, "내 것.txt", b"x")
    assert [(n, d.decode()) for n, d, _ in desktop.earlier_results(me)] == [("메모.txt", "새것")]
    files.safe_path(new, "메모.txt").unlink()
    assert desktop.earlier_results(me) == []


# ── 실제 프로그램 ────────────────────────────────────────────


class Hand:
    """도구를 실행기와 같은 길(판정 → 실행)로 부른다."""

    def __init__(self, task_id):
        self.rt, self.turn, self.last = Runtime(task_id), 0, {}
        self.task_id = task_id

    async def __call__(self, tool, /, **args):
        self.turn += 1
        t = registry.ALL[f"desktop_{tool}"]
        a, c = t.args.model_validate(args), ToolContext(self.task_id, None, [], self.rt, turn=self.turn)
        d = await t.assess(a, c)
        if d.action == "block" or (d.action == "ask" and not getattr(self, "approve", False)):
            return {"ok": False, "decision": d}
        r = await t.execute(a, c)
        self.last = r.data.get("state", r.data)
        return {"ok": r.ok, "error": r.error_code, **r.data}

    def id(self, role, name=None, **kw):
        for e in self.last.get("elements", []) or self.last.get("matches", []):
            if e["role"] == role and name in (None, e["name"]) and all(e.get(k) == v for k, v in kw.items()):
                return e["id"]
        raise AssertionError((role, name, self.last))

    async def sh(self, cmd, stdin=None):
        return (await self.rt._desktop.exec("sh", "-c", cmd, stdin=stdin)).decode().strip()


@pytest.fixture
async def hand(env):
    h = Hand(make_task(caps=("gui",)))
    yield h
    await h.rt.close()


async def save_as(h, name):
    await h("press_key", key="ctrl+shift+s")
    await h("set_text", element_id=h.id("text", "Name"), text=f"/work/{name}")
    return await h("invoke_element", element_id=h.id("button", "Save"))


@needs_docker
@pytest.mark.gui
async def test_write_save_edit_and_overwrite_a_korean_document(hand):
    h = hand
    assert (await h("launch_application", application="editor"))["ok"]
    body = "회의 기록\n첫째, 예산은 100% 확정.\n둘째, 다음 회의는 목요일."
    r = await h("set_text", element_id=h.id("text"), text=body)
    assert r["method"] == "accessibility:set_text" and r["changed"]
    assert "more" not in next(e for e in h.last["elements"] if e["role"] == "text")
    await h("set_text", element_id=h.id("text"), text="긴 글입니다. " * 30)  # 목록에는 앞부분만 보인다고 알려 준다
    assert "desktop_read_text" in next(e for e in h.last["elements"] if e["role"] == "text")["more"]
    await h("set_text", element_id=h.id("text"), text=body)
    r = await save_as(h, "회의 기록.txt")
    assert r["state"]["active_window"]["title"] == "/work/회의 기록.txt - Mousepad"
    assert await h.sh("cat '/work/회의 기록.txt'") == body

    r = await h("set_text", element_id=h.id("text"), text="금요일", replace_only="목요일")
    assert (await h("read_text", element_id=h.id("text")))["text"] == body.replace("목요일", "금요일")
    d = (await h("press_key", key="ctrl+s"))["decision"]  # 이미 있는 파일이라 승인을 묻는다
    assert (d.action, d.summary["target"]) == ("ask", "회의 기록.txt")
    assert "목요일" in await h.sh("cat /work/회의*")  # 승인 전에는 파일이 그대로다
    h.approve = True
    await h("press_key", key="ctrl+s")
    assert await h.sh("cat /work/회의*") == body.replace("목요일", "금요일")


@needs_docker
@pytest.mark.gui
async def test_closing_a_dialog_is_not_reported_as_a_failure(hand):
    """Return 으로 저장·열기 창이 닫히는 사이 화면을 읽다 실패해, 된 일을 안 됐다고 하던 문제(2026-12-22 모의 비교 시험)."""
    h = hand
    await h("launch_application", application="editor")
    await h("set_text", element_id=h.id("text"), text="첫 글")
    for n in range(4):
        await h("press_key", key="ctrl+shift+s")
        await h("set_text", element_id=h.id("text", "Name"), text=f"/work/글{n}.txt")
        r = await h("press_key", key="Return")
        assert r["ok"] and r["changed"], (n, r.get("error"), r.get("message"))
        assert r["state"]["active_window"]["title"] == f"/work/글{n}.txt - Mousepad"


def losing(monkeypatch, times):
    """요청마다 화면을 읽을 때 요소가 times 번 사라진 것처럼 만든다."""
    real, code = (
        gui.Desktop.exec,
        (
            "import importlib.util as i\n"
            "s = i.spec_from_file_location('ui', '/usr/local/bin/ui.py'); u = i.module_from_spec(s); s.loader.exec_module(u)\n"
            f"left, real = [{times}], u.windows\n"
            "def windows():\n"
            "    if left[0]:\n"
            "        left[0] -= 1\n"
            "        raise u.GLib.Error('object /org/a11y/atspi/accessible/595 does not exist')\n"
            "    return real()\n"
            "u.windows = windows; u.main()"
        ),
    )

    async def execute(self, *cmd, **kw):
        return await real(self, *(("python3", "-c", code) if cmd[-1].endswith("/ui.py") else cmd), **kw)

    monkeypatch.setattr(gui.Desktop, "exec", execute)


@needs_docker
@pytest.mark.gui
async def test_an_element_vanishing_while_reading_does_not_stop_the_action(hand, monkeypatch):
    """2026-12-24 비교 시험: 저장 창을 읽는 사이 요소가 사라지면, 누르지도 않고 '답하지 않습니다'로 끝났다."""
    h = hand
    await h("launch_application", application="editor")
    losing(monkeypatch, 1)
    r = await h("set_text", element_id=h.id("text"), text="첫 글")
    assert r["ok"], r
    r = await h("press_key", key="ctrl+Home")
    r = await h("press_key", key="Return")
    assert r["ok"] and (await h("read_text", element_id=h.id("text")))["text"] == "\n첫 글"  # 키는 한 번만 눌렸다
    await h("refresh_state")
    r = await save_as(h, "사라짐.txt")
    assert r["ok"] and r["state"]["active_window"]["title"] == "/work/사라짐.txt - Mousepad", r


@needs_docker
@pytest.mark.gui
async def test_a_program_that_never_answers_is_reported_without_acting(hand, monkeypatch):
    """끝내 읽지 못하면 누르지 않고 알린다. 다시 읽기를 끝없이 하지 않는다."""
    h = hand
    await h("launch_application", application="editor")
    await h("set_text", element_id=h.id("text"), text="그대로")
    with monkeypatch.context() as m:
        losing(m, 10_000)
        began = time.monotonic()
        r = await h("press_key", key="Return")
        assert r["error"] == "UI_NO_ANSWER" and time.monotonic() - began < 15
    await h("refresh_state")
    assert (await h("read_text", element_id=h.id("text")))["text"] == "그대로"


@needs_docker
@pytest.mark.gui
async def test_menu_dialogs_and_stale_ids(hand):
    """메뉴에서 띄운 대화상자를 Esc 로 닫아도 편집기가 멈추지 않고, 예전 번호는 거절된다."""
    h = hand
    await h("launch_application", application="editor")
    old = h.id("text")
    await h("find_element", text="save as")
    r = await h("invoke_element", element_id=h.id("menu item", "File > Save As..."))
    assert r["state"]["active_window"]["title"] == "Save As"
    r = await h("set_text", element_id=old, text="뒤에 있는 창")
    assert not r["ok"] and r["error"] == "STALE_ELEMENT" and r["state"]["active_window"]["title"] == "Save As"
    off = await h("invoke_element", element_id=h.id("button", "Save"))  # 이름이 없어 아직 꺼져 있다
    assert off["error"] == "DISABLED"
    r = await h("press_key", key="Escape")
    assert r["state"]["active_window"]["title"].startswith("Untitled")
    assert (await h("get_ui_tree", include_menus=True))["ok"]
    assert (await h("find_element", text="없는 단추"))["matches"] == []


@needs_docker
@pytest.mark.gui
async def test_calculator_and_switching_windows(hand):
    h = hand
    await h("launch_application", application="editor")
    await h("launch_application", application="calculator")
    await h("set_text", element_id=h.id("text", editable=True), text="(1250*12+300)/4")
    r = await h("invoke_element", element_id=h.id("button", "result"))
    assert h.id("text", editable=True) and any(e.get("text") == "3825" for e in r["state"]["elements"])
    editor = next(w for w in r["state"]["windows"] if w["application"] == "mousepad")
    r = await h("focus_window", window_id=editor["id"])
    assert r["state"]["active_window"]["application"] == "mousepad"
    await h("set_text", element_id=h.id("text"), text="저장 안 함")
    mine = next(w["id"] for w in h.last["windows"] if w["application"] == "mousepad")
    r = await h("close_window", window_id=mine)  # 강제로 끄지 않고 프로그램이 묻게 한다
    assert "save the changes" in json.dumps(r["state"], ensure_ascii=False)
    await h("press_key", key="Escape")
    r = await h("launch_application", application="editor")  # 이미 열려 있어도 새 창이 뜬다
    assert r["state"]["active_window"]["title"] == "Untitled 2 - Mousepad"
    apps = {a["application"]: a["open"] for a in (await h("list_applications"))["applications"]}
    assert apps == {"editor": True, "files": False, "calculator": True, "browser": False}


@needs_docker
@pytest.mark.gui
async def test_file_manager_reads_details_and_stays_inside(hand):
    earlier = make_task("예전 작업")
    files.save(earlier, "예산.csv", "항목,금액\n간식,3000\n".encode())
    h = hand
    r = await h("launch_application", application="files")
    await h("invoke_element", element_id=h.id("row", desktop.EARLIER))
    row = next(e for e in h.last["elements"] if e["role"] == "row")
    assert row["name"] == "예산.csv" and "26 bytes" in row["columns"]["Size"]
    r = await h("invoke_element", element_id=row["id"])
    assert r["state"]["active_window"]["title"] == f"/work/{desktop.EARLIER}/예산.csv - Mousepad"
    await h("focus_window", window_id=next(w["id"] for w in h.last["windows"] if w["application"] == "pcmanfm"))
    await h("find_element", text="Run a Command")
    d = (await h("invoke_element", element_id=h.id("menu item")))["decision"]
    assert (d.action, d.code) == ("block", "OUTSIDE_WORK_FOLDER")
    await h("refresh_state")
    d = (await h("set_text", element_id=h.id("text"), text="/etc"))["decision"]
    assert d.code == "OUTSIDE_WORK_FOLDER"
    # 바뀌지 않은 예전 파일은 새 결과로 꺼내지 않는다
    files.save(make_task("그 사이 끝난 다른 작업"), "예산.csv", b"x")
    given = await desktop.given_files(h.rt._desktop)
    assert list(given) == [f"{desktop.EARLIER}/예산.csv"]
    assert (await gui.export_files(h.rt._desktop, given))[0] == []
    await h.sh(f"echo '차,2000' >> /work/{desktop.EARLIER}/예산.csv")
    assert [e["name"] for e in (await gui.export_files(h.rt._desktop, given))[0]] == ["예산.csv"]
    assert files.safe_path(earlier, "예산.csv").read_text("utf-8").count("\n") == 2  # 원본은 그대로다


@needs_docker
@pytest.mark.gui
async def test_browser_opens_only_files_in_the_work_folder(hand):
    h = hand
    await h("launch_application", application="browser")
    await h.sh("cat > /work/글.html", '<meta charset="utf-8"><h1>안내문</h1><p>회의는 3시</p>'.encode())
    for bad in ("https://example.com", "about:config"):
        assert (await h("set_text", element_id=h.id("text"), text=bad))["decision"].code == "OFFLINE"
    r = await h("set_text", element_id=h.id("text"), text="file:///work/글.html")
    assert r["method"] == "keyboard"  # Firefox 주소 칸은 접근성으로 글을 바꿀 수 없어 보조 수단을 쓴다
    r = await h("press_key", key="Return")
    seen = json.dumps(r["state"]["elements"], ensure_ascii=False)
    assert "안내문" in seen and "회의는 3시" in seen
    # 주소 칸의 글만 보면 놓치는 길은 브라우저가 직접 막는다
    for bad in ("file:///work/%2e%2e/etc/hosts", "file:///work/"):
        await h("set_text", element_id=h.id("text"), text=bad)
        r = await h("press_key", key="Return")
        if bad.endswith("work/"):
            r = await h("invoke_element", element_id=h.id("link", "Up to higher level directory"))
        assert r["state"]["active_window"]["title"].startswith("Blocked Page")


@needs_docker
@pytest.mark.gui
async def test_fields_inside_a_label_are_listed(hand):
    """웹 양식은 확인란을 이름표 안에 넣는 일이 많다. 그런 칸이 목록에서 빠져 누를 수 없었다(2026-12-22 모의 비교 시험)."""
    h = hand
    await h("launch_application", application="browser")
    page = "<title>양식</title><label><input type=checkbox onclick=\"document.title='켬'\"> 읽었습니다</label><label>이름 <input></label>"
    await h.sh("cat > /work/양식.html", f'<meta charset="utf-8">{page}'.encode())
    await h("set_text", element_id=h.id("text"), text="file:///work/양식.html")
    await h("press_key", key="Return")
    box = next(e for e in h.last["elements"] if e["role"] == "check box")
    assert box["actions"] == ["check"]  # 비어 있으면 모델이 누를 수 없는 칸으로 안다
    r = await h("invoke_element", element_id=h.id("check box", "읽었습니다"), action="check")
    assert r["ok"] and r["state"]["active_window"]["title"].startswith("켬")
    assert h.id("text", "이름")


@needs_docker
@pytest.mark.gui
async def test_a_page_that_loads_late_can_be_waited_for(hand):
    """그림 방식에는 wait 가 있는데 글 방식에는 없어, 늦게 뜨는 화면을 새로고침만 하다 포기했다(2026-12-22 실제 시험)."""
    h = hand
    await h("launch_application", application="browser")
    page = "<title>늦음</title><p id=p>불러오는 중</p><script>setTimeout(()=>p.innerText='다 떴습니다',4000)</script>"
    await h.sh("cat > /work/늦음.html", f'<meta charset="utf-8">{page}'.encode())
    await h("set_text", element_id=h.id("text"), text="file:///work/늦음.html")
    r = await h("press_key", key="Return")
    assert "불러오는 중" in str(r["state"]["elements"])
    r = await h("refresh_state", wait_seconds=5)
    assert "다 떴습니다" in str(r["elements"])


COVERS = """<meta charset=utf-8><title>처음</title><style>.on{position:relative;display:inline-block;padding:8px}
.over{position:absolute;inset:0;background:rgba(0,0,0,.1)}</style><script>const hit=n=>document.title=n</script>
<label class=on><input type=checkbox style="opacity:0;position:absolute;left:8px;top:8px" onclick="hit('꾸민 칸')"><span
 style="position:absolute;left:8px;top:8px;width:16px;height:16px;background:#69c"></span> <span style="margin-left:24px">동의</span></label>
<div class=on><button onclick="hit('장식 밑')">장식 밑</button><div class=over style="pointer-events:none"></div></div>
<button onclick="pop.hidden=false">알림 띄우기</button>
<div id=pop hidden role=dialog aria-label="알림" style="position:fixed;inset:0;background:rgba(0,0,0,.6)">
<button onclick="pop.hidden=true" style="margin:200px">알겠어요</button></div>
<button style="margin-top:3000px;display:block" onclick="hit('맨 아래')">맨 아래</button>"""


@needs_docker
@pytest.mark.gui
@pytest.mark.parametrize("first", [None, "editor"])
async def test_the_taskbar_is_not_taken_for_the_opened_program(hand, first, monkeypatch):
    """막 켠 데스크톱에서는 작업 표시줄이 프로그램보다 늦게 뜨기도 한다. 그것을 열린 창으로 보고
    브라우저가 뜨기 전의 화면을 읽었다(2026-12-28 전체 검사)."""
    await (hand("launch_application", application=first) if first else hand("get_active_window"))
    bar = "xdotool search --sync --onlyvisible --class tint2"
    listed, picked = gui.Desktop._windows, []

    async def late_bar(self):
        monkeypatch.setattr(gui.Desktop, "_windows", listed)  # 처음 한 번만
        await self.exec("sh", "-c", f"{bar} windowkill; sleep 0.3")
        before = await listed(self)
        await gui.docker("exec", "-d", self.name, "sh", "-c", 'exec tint2 -c "$XDG_CONFIG_HOME/tint2rc"')
        await self.exec("sh", "-c", bar)
        return before

    async def xdo(self, *cmd):
        if cmd[0] == "windowactivate":
            picked.append((await self.exec("xdotool", "getwindowname", cmd[-1])).decode().strip())
        return await self.exec("xdotool", *cmd)

    monkeypatch.setattr(gui.Desktop, "_windows", late_bar)
    monkeypatch.setattr(gui.Desktop, "xdo", xdo)
    r = await hand("launch_application", application="browser")
    assert len(picked) == 1 and "Firefox" in picked[0], picked
    assert r["ok"] and r["state"]["active_window"]["application"] == "Firefox", r


@needs_docker
@pytest.mark.gui
async def test_what_lies_under_a_popup_is_marked_and_not_pressed(hand):
    """접근성으로는 가려진 단추도 눌린다. 사람은 누를 수 없는 것을 눌러 공지를 닫지 않고 신청했다(2026-12-22 실제 시험 B15)."""
    h = hand
    await h("launch_application", application="browser")
    await h.sh("cat > /work/덮임.html", COVERS.encode())
    await h("set_text", element_id=h.id("text"), text="file:///work/덮임.html")
    await h("press_key", key="Return")

    def covered(mark="covered_by"):
        return {e["name"]: e[mark] for e in h.last["elements"] if mark in e}

    # 사람이 누를 수 있는 것은 막지 않는다. 꾸민 확인란, 클릭이 지나가는 장식, 화면을 내려야 보이는 단추
    assert covered() == {}
    for role, name, title in (
        ("check box", "동의", "꾸민 칸"),
        ("button", "장식 밑", "장식 밑"),
        ("button", "맨 아래", "맨 아래"),
    ):
        if name == "맨 아래":
            await h("scroll", direction="down", pages=20)
        r = await h("invoke_element", element_id=h.id(role, name))
        assert r["ok"] and r["state"]["active_window"]["title"].startswith(title), (name, r)
    await h("scroll", direction="up", pages=20)

    await h("invoke_element", element_id=h.id("button", "알림 띄우기"))
    assert covered() == {"동의": "알림", "장식 밑": "알림", "알림 띄우기": "알림"}
    # 덮은 것의 이름만 적으면 어느 단추가 거기 든 것인지 몰라 닫지 못한다. 이름으로 찾아도 0개였다(같은 날 다시 한 B15)
    assert covered("inside") == {"알겠어요": "알림"}
    r = await h("invoke_element", element_id=h.id("button", "장식 밑"))
    assert (
        r["error"] == "COVERED"
        and "알림" in r["message"]
        and r["state"]["active_window"]["title"].startswith("맨 아래")
    )
    r = await h("find_element", text="알림", role="button")
    assert {m["name"] for m in r["matches"]} == {"알림 띄우기", "알겠어요"}, r
    await h("invoke_element", element_id=h.id("button", "알겠어요"))
    assert covered() == covered("inside") == {}
    assert (await h("invoke_element", element_id=h.id("button", "장식 밑")))["ok"]


@needs_docker
@pytest.mark.gui
async def test_keyboard_cannot_go_around_approval(hand):
    """열린 메뉴에서 s, 질문 창에서 alt+r, Return 되풀이는 모두 승인 없이 파일을 덮어쓰던 길이다."""
    h = hand
    await h("launch_application", application="editor")
    await h("set_text", element_id=h.id("text"), text="처음")
    await save_as(h, "메모.txt")
    await h("set_text", element_id=h.id("text"), text="바뀐 글")
    await h("invoke_element", element_id=h.id("menu", "File"))
    for key in ("s", "Return", "ctrl+s"):
        assert (await h("press_key", key=key))["decision"].code == "MENU_OPEN"
    assert (await h("invoke_element", element_id=h.id("menu item", "Save")))["decision"].action == "ask"
    await h("press_key", key="Escape")

    await h("press_key", key="ctrl+shift+s")
    await h("set_text", element_id=h.id("text", "Name"), text="/work/메모.txt")
    assert (await h("press_key", key="Return", repeat=5))["decision"].code == "ONE_AT_A_TIME"
    r = await h("press_key", key="Return")
    assert r["state"]["active_window"]["title"] == "Question"
    for key in ("alt+r", "r", "KP_Space"):
        assert (await h("press_key", key=key))["decision"].action == "block"
    replace = h.id("button", "Replace")
    assert (await h("press_key", key="Return"))["decision"].action == "ask"
    assert (await h("select_item", element_id=replace, item="x"))["decision"].action == "ask"
    assert await h.sh("cat /work/메모.txt") == "처음"

    # 승인을 기다리는 사이 화면이 바뀌면 키를 누르지 않는다
    t, c = registry.ALL["desktop_press_key"], ToolContext(h.task_id, None, [], h.rt, turn=99)
    a = t.args.model_validate({"key": "Escape"})
    assert (await t.assess(a, c)).action == "allow"
    await h("launch_application", application="calculator")
    r = await t.execute(a, c)
    assert (r.ok, r.error_code) == (False, "STALE_SCREEN")


@needs_docker
@pytest.mark.gui
async def test_click_lands_on_the_judged_element_not_on_what_covers_it(hand):
    """2026-12-21 실제 작업에서 열린 File 메뉴에 가린 파일을 눌렀더니 그 위의 Close Window 가 눌려 창이 닫혔다."""
    h = hand
    for i in range(12):
        files.save(make_task("예전 작업"), f"f{i:02}.txt", f"{i}번 글".encode())
    await h("launch_application", application="files")
    await h("invoke_element", element_id=h.id("row", desktop.EARLIER))
    await h("invoke_element", element_id=h.id("menu", "File"))
    under = [e["id"] for e in h.last["elements"] if e["role"] == "row"]
    assert h.id("menu item", "Close Window") and len(under) == 12
    r = await h("invoke_element", element_id=under[4], action="select")  # 목록에 적힌 행동은 그대로 된다
    assert r["ok"] and r["selected"] == "f04.txt" and not any(e["role"] == "menu item" for e in h.last["elements"])

    assert (await h("invoke_element", element_id=h.id("row", "f05.txt"), action="edit"))["error"] == "UNSUPPORTED"

    await h("invoke_element", element_id=h.id("menu", "File"))
    r = await h("invoke_element", element_id=h.id("row", "f05.txt"))
    assert r["ok"] and [w["title"] for w in r["state"]["windows"]].count(desktop.EARLIER) == 1
    assert r["state"]["active_window"]["title"] == "/work/이전결과/f05.txt - Mousepad"

    # 다른 창이 앞을 가리고 있으면 그 창을 누르지 않고, 눌러야 할 창을 먼저 앞으로 가져온다
    await h("focus_window", window_id=next(w["id"] for w in h.last["windows"] if w["title"] == desktop.EARLIER))
    row = h.id("row", "f06.txt")
    await h("launch_application", application="calculator")
    h.turn -= 1  # 한 차례에 묶어 부탁한 두 행동
    r = await h("invoke_element", element_id=row)
    assert r["state"]["active_window"]["title"] == "/work/이전결과/f06.txt - Mousepad"


@needs_docker
@pytest.mark.gui
async def test_file_manager_keys_reach_neither_commands_nor_hidden_files(hand):
    h = hand
    for i in range(45):
        files.save(make_task("예전 작업"), f"f{i:02}.txt", b"x")
    await h("launch_application", application="files")
    r = await h("launch_application", application="files")  # 이미 열려 있어도 새 창이 뜬다
    assert [w["title"] for w in r["state"]["windows"]] == ["work", "work"]
    await h("invoke_element", element_id=h.id("menu", "Tools"))
    await h("press_key", key="Down")
    assert (await h("press_key", key="Return"))["decision"].code == "MENU_OPEN"
    await h("press_key", key="Escape")
    await h("invoke_element", element_id=h.id("row", desktop.EARLIER))
    await h("press_key", key="ctrl+a")
    d = (await h("press_key", key="Delete"))["decision"]
    assert (d.action, len(d.params["delete"])) == ("ask", 45)  # 화면 밖의 파일까지 알려 준다


async def test_the_user_sees_the_screen_even_when_it_cannot_be_masked(api, monkeypatch):  # noqa: F811
    """가리기는 모델에게 보낼 그림에만 한다. 사용자가 자기 화면을 보는 데는 필요 없다."""
    from app.db import session
    from app.db.models import Task

    async def fail(_d):
        raise gui.SandboxError("MASK_FAILED", "가리지 못함")

    async def nothing(_d):
        return None

    async def png(_d):
        return b"png"

    monkeypatch.setattr(gui, "picture", fail)
    monkeypatch.setattr(gui.Desktop, "start", nothing)
    monkeypatch.setattr(gui.Desktop, "screenshot", png)
    tid = make_task(caps=("gui",))
    with session.write() as s:
        t = s.get_one(Task, tid)
        t.status, t.checkpoint = "WAITING_USER", {"desktop": True, "notes": []}
    r = await api.post(f"/api/tasks/{tid}/desktop", json={"action": "screenshot"})
    assert (r.status_code, r.content) == (200, b"png")


@needs_docker
@pytest.mark.gui
async def test_user_control_makes_old_numbers_useless(hand, api):  # noqa: F811
    """멈춘 동안 사용자가 화면을 만졌으면 모델은 지금 화면부터 다시 읽어야 한다."""
    from app.db import session
    from app.db.models import Task

    h = hand
    await h("launch_application", application="editor")
    old = h.id("text")
    with session.write() as s:
        t = s.get_one(Task, h.task_id)
        t.status = "WAITING_USER"
        t.checkpoint = {"desktop": True, "desktop_mode": "accessibility", "notes": [], "gui_failed": False}
    r = await api.post(f"/api/tasks/{h.task_id}/desktop", json={"action": "type", "args": {"text": "mine"}})
    assert r.status_code == 200
    cp = get(h.task_id).checkpoint
    assert cp["gui_failed"] and "desktop_refresh_state" in cp["notes"][0]
    r = await h("set_text", element_id=old, text="덮어쓰기")
    assert r["error"] == "UNKNOWN_ELEMENT" and h.last["elements"]
    assert (await h("read_text", element_id=h.id("text")))["text"] == "mine"


# 비밀번호 칸, 이름이 토큰인 칸, 꺼진 단추가 있는 창. 이미지에 시험용 꾸러미를 넣지 않으려고 GTK 를 바로 부른다.
LOGIN = """
import ctypes as C
g = C.CDLL("libgtk-3.so.0"); P = C.c_void_p
for f in ("gtk_window_new", "gtk_entry_new", "gtk_label_new", "gtk_button_new_with_label", "gtk_box_new"):
    getattr(g, f).restype = P
g.gtk_init(None, None)
w = P(g.gtk_window_new(0)); g.gtk_window_set_title(w, "로그인".encode()); b = P(g.gtk_box_new(1, 4))
g.gtk_container_add(w, b)
def add(x):
    g.gtk_box_pack_start(b, x, 0, 0, 4); return x
def entry(label, text, hide=0):
    l = add(P(g.gtk_label_new(label.encode()))); e = add(P(g.gtk_entry_new()))
    g.gtk_entry_set_text(e, text.encode()); g.gtk_label_set_mnemonic_widget(l, e)
    if hide: g.gtk_entry_set_visibility(e, 0)
entry("아이디", "sample"); entry("열쇠", "hunter2", 1); entry("API token", "tok-ABCDEF")
x = add(P(g.gtk_button_new_with_label("보내기".encode()))); g.gtk_widget_set_sensitive(x, 0)
g.gtk_widget_show_all(w); g.gtk_main()
"""


@needs_docker
@pytest.mark.gui
async def test_secret_fields_never_leave_the_container(hand):
    h = hand
    await h("launch_application", application="editor")
    await h.sh("cat > /tmp/login.py", LOGIN.encode())
    await gui.docker("exec", "-d", h.rt._desktop.name, "python3", "/tmp/login.py")  # noqa: S108
    for _ in range(20):
        r = await h("refresh_state")
        if r["active_window"]["title"] == "로그인":
            break
    secret = [e for e in r["elements"] if e.get("protected")]
    assert [e["name"] for e in secret] == ["열쇠", "API token"] and all("text" not in e for e in secret)
    for e in secret:
        assert (await h("read_text", element_id=e["id"]))["error"] == "PROTECTED"
        assert (await h("set_text", element_id=e["id"], text="a"))["error"] == "PROTECTED"
        e["id"] = None
    assert "hunter2" not in json.dumps(r) and "tok-ABC" not in json.dumps(r)
    assert "hunter2" not in await h.sh("cat /tmp/ui-snapshots.json")
    # 초점이 그 칸에 있어도 확인 단계의 답에 값이 없고, 복사해 가는 키도 막힌다
    await h.sh("xdotool key Tab Tab")
    look = await desktop.AtspiDriver(h.rt._desktop).look(99, None)
    assert (look["name"], look["protected"]) == ("API token", True) and "tok-ABC" not in json.dumps(look)
    for key in ("ctrl+a", "ctrl+c", "1"):
        assert (await h("press_key", key=key))["decision"].code == "PROTECTED"


@needs_docker
@pytest.mark.gui
async def test_exaone_mode_completes_a_task_in_the_real_desktop(exaone):  # noqa: F811
    """가짜 모델이 실제 화면 상태를 읽고 번호를 골라 문서를 만든다. 결과 파일과 판정까지 본다."""

    def last_state(request):
        return next(r["state"] for r in reversed(results(request)) if "state" in r)

    def find(request, role, name=None):
        els = last_state(request)["elements"]
        return next(e["id"] for e in els if e["role"] == role and name in (None, e["name"]))

    tid = make_task("“우유 사기” 를 할일.txt 로 저장해 줘", caps=("gui",))
    e, _, w = team(
        [
            [use("desktop_launch_application", application="editor")],
            lambda r: [
                use("desktop_set_text", element_id=find(r, "text"), text="우유 사기"),
                use("desktop_press_key", key="ctrl+shift+s"),
            ],
            lambda r: [
                use("desktop_set_text", element_id=find(r, "text", "Name"), text="/work/할일.txt"),
                use("desktop_press_key", key="Return"),
            ],
            "할일.txt 를 만들었어요.",
        ]
    )
    await drain(w)
    t = get(tid)
    assert t.status == "COMPLETED", (t.status_detail, [x.payload for x in events(tid)])
    assert files.safe_path(tid, "할일.txt").read_text("utf-8") == "우유 사기"
    assert all(c["ok"] for c in t.result["checks"]) and len(e.requests) == 4
    assert get_config().enable_hybrid_desktop is False


# ── 그림이 필요한 화면 알아보기 (Hybrid 설계의 모의 검증) ─────


@pytest.mark.parametrize("blind", [True, False])
async def test_a_screen_that_cannot_be_read_as_text_suggests_the_picture_way(screen, both, blind, monkeypatch):  # noqa: F811
    """이미지 단추나 캔버스는 요소 목록에 없다. 끝내지 못하면 이유와 다른 방식을 알려 주되 Claude 를 부르지 않는다."""
    screen.stuck = True
    if blind:
        state = screen.state

        async def nothing(*a, **kw):
            return {**await state(*a, **kw), "elements": []}

        monkeypatch.setattr(screen, "state", nothing)
    tid = make_task("그림 속 단추를 눌러 줘", caps=("gui",))
    _, c, w = team([[use("desktop_refresh_state")] for _ in range(6)])
    await drain(w)
    t = get(tid)
    assert (t.status, t.error_code) == ("FAILED", "LOOP_DETECTED") and not c.requests
    assert ("그림으로 보는 방식" in t.status_detail) is blind
