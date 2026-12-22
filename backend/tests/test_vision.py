"""화면 그림 방식(Claude)의 승인. 좌표만 받아도 그 자리에 실제로 무엇이 있는지 보고 글 방식과 같은 규칙을 쓴다."""

import asyncio
import io
import json

import pytest
from PIL import Image, ImageChops

from app.core import policy
from app.db import session
from app.db.models import Task
from app.providers.fake import FakeProvider, use
from app.tools import desktop, files, gui, registry
from app.tools.base import ToolContext, ToolResult
from app.tools.ui_driver import AtspiDriver, UiError
from app.worker import Worker
from tests.test_desktop import CHANGED, CLOSING, FILES, OPENING, REPLACING, SAVING, Hand, info
from tests.test_engine import drain, get, make_task, pending
from tests.test_gui import needs_docker

MEMO = {"role": "row", "name": "메모.txt", "columns": {"Description": "Plain text document"}}
NOTHING = {"role": "background", "name": "", "application": "", "window": "", "signature": "g"}
SCRIPT = {"role": "row", "name": "run.sh", "columns": {"Description": "shell script"}}


def judge(name, facts, end=None, **args):
    if "click" in name:
        args.setdefault("coordinate", [1, 1])
    a = gui.MEMBERS[name].model_validate(args)
    return desktop._judge_vision(name, a, facts, end)


@pytest.mark.parametrize(
    ("name", "facts", "want"),
    [
        # 글 방식에서 묻거나 막는 것은 여기서도 묻거나 막는다
        ("left_click", info(**CHANGED, role="menu item", name="Save"), "ask"),
        ("left_click", info(**REPLACING, name="Replace"), "ask"),
        ("left_click", info(**REPLACING, name="Cancel"), "allow"),
        ("left_click", info(**CLOSING, name="Save", titles=["*/work/메모.txt - Mousepad"]), "ask"),
        ("left_click", info(**FILES, role="menu item", name="Move to Trash", selected=["a.txt"]), "ask"),
        ("right_click", info(**FILES, role="menu item", name="Move to Trash"), "ask"),  # 오른쪽 단추로도 눌린다
        ("left_click", info(**FILES, role="menu item", name="Open With..."), "block"),
        ("left_click", info(**FILES, name="Home Folder"), "block"),
        ("left_click", info(**OPENING, name="Open", file_name="/etc/passwd"), "block"),
        # 줄은 한 번 누르면 고르기, 두 번 누르면 열기다
        ("left_click", info(**FILES, **SCRIPT), "allow"),
        ("double_click", info(**FILES, **SCRIPT), "block"),
        ("double_click", info(**FILES, **MEMO), "allow"),
        ("left_click", info(**FILES, role="row", name="Home Folder", columns={}), "block"),  # 옆 창은 한 번에 열린다
        # 두 번째 누름은 첫 누름으로 뜬 창에 들어갈 수 있다
        ("double_click", info(**SAVING, name="Save", file_name="/work/a.txt"), "block"),
        ("triple_click", info(**SAVING, **MEMO), "block"),
        ("triple_click", info(role="text"), "allow"),
        ("double_click", info(role="menu item", name="Paste"), "block"),
        *((n, NOTHING, "block") for n in ("left_click", "right_click", "double_click")),
        # 저장·열기 창의 오른쪽 메뉴에는 파일을 아주 지우는 단추가 있다
        ("right_click", info(**SAVING, **MEMO), "block"),
        ("left_click", info(**SAVING, name="Delete", file_name="/work/a.txt"), "ask"),
        ("left_click", info(role="", name=""), "allow"),
        # 저장 창의 바로 가기 목록과, 무엇을 누르는지 읽을 수 없게 되는 보기
        ("left_click", info(**SAVING, role="list item", name="Places"), "block"),
        ("left_click", info(**FILES, role="check menu item", name="Show Side Pane"), "block"),
        ("left_click", info(**FILES, role="radio menu item", name="Icon View"), "block"),
        ("left_click", info(**FILES, role="radio menu item", name="Buttons"), "block"),
        ("left_click", info(application="Firefox", role="list item", name="file:///etc/passwd — Visit"), "block"),
        ("left_click", info(application="Firefox", role="list item", name="file:///work/a.txt — Visit"), "allow"),
    ],
)
def test_click_policy(name, facts, want):
    assert judge(name, facts).action == want


@pytest.mark.parametrize(
    ("held", "want"), [("shift", "allow"), ("ctrl", "allow"), ("ctrl+s", "block"), ("Return", "block"), ("s", "block")]
)
def test_only_modifiers_are_held(held, want):
    """누른 채 쓰는 키 자리에 ctrl+s 를 적으면 저장이 된다."""
    text = info(role="text")
    assert judge("left_click", text, text=held).action == want
    assert judge("scroll", text, scroll_direction="up", scroll_amount=1, text=held).action == want
    spot = {"start_coordinate": [1, 1], "coordinate": [2, 2]}
    assert judge("left_click_drag", text, text, text=held, **spot).action == want


@pytest.mark.parametrize(
    ("start", "end", "want"),
    [
        (info(role="text"), info(role="text"), "allow"),  # 글 고르기
        (info(role="", name=""), info(name="확인"), "allow"),  # 창이나 막대 옮기기
        (info(role="", name=""), NOTHING, "allow"),
        (NOTHING, info(role="", name=""), "block"),
        (info(**FILES, **MEMO), info(**FILES, role="row", name="보관", columns={}), "allow"),
        (info(role="menu", name="File"), info(role="", name=""), "block"),  # 놓는 자리의 항목이 눌린다
        (info(role="text", menu_open=True), info(role="menu item", name="Save"), "block"),
        (info(name="Save"), info(name="Save"), "block"),
        (info(role="text"), info(**FILES, role="text"), "block"),
    ],
)
def test_drag_policy(start, end, want):
    assert judge("left_click_drag", start, end, start_coordinate=[1, 1], coordinate=[2, 2]).action == want


def test_nothing_happens_outside_windows():
    """작업 표시줄에는 접근성 정보가 없다. 2026-12-21 검토에서 그 설정 창으로 명령을 실행하는 길이 나왔다."""
    assert judge("scroll", NOTHING, scroll_direction="up", scroll_amount=1).action == "block"
    assert judge("mouse_move", None, coordinate=[1, 1]).action == "allow"


@pytest.mark.parametrize(
    ("facts", "text", "want"),
    [
        (info(role="text"), "회의는 3시\n끝", "allow"),
        (info(application="mate-calc", name="="), "3*4", "allow"),
        (info(role="text"), "비밀번호는 1234", "block"),
        (info(role="text", protected=True), "abc", "block"),
        (info(**CHANGED, role="text", menu_open=True), "s", "block"),  # 열린 메뉴에서 s 는 저장이다
        (info(**REPLACING, role="button", name="Cancel"), "r", "block"),
        (info(**SAVING, role="text", name="Name"), "/etc/x", "block"),
        (info(**SAVING, role="text", name="Name"), "/work/새 글.txt", "allow"),
    ],
)
def test_type_policy(facts, text, want):
    assert judge("type", facts, text=text).action == want


@pytest.mark.parametrize(
    ("facts", "key", "want"),
    [
        (info(**CHANGED, role="text"), "ctrl+s", "ask"),
        (info(**CHANGED, role="text"), "ctrl+shift+s", "allow"),
        (info(**CHANGED, role="text"), "alt+F4", "allow"),  # 그림 방식에는 창을 닫거나 바꾸는 도구가 따로 없다
        (info(**CHANGED, role="text"), "alt+Tab", "allow"),
        (info(**REPLACING, role="button", name="Replace"), "Return", "ask"),
        (info(**CHANGED, role="text"), "super+r", "block"),
    ],
)
def test_key_policy_is_shared(facts, key, want):
    assert judge("key", facts, text=key).action == want


def test_reasons_do_not_name_tools_this_way_does_not_have():
    menu, text = info(role="text", menu_open=True), info(**REPLACING)
    said = [judge("key", menu, text="s"), judge("key", text, text="r"), judge("type", text, text="r")]
    assert all(d.action == "block" and "desktop_" not in d.reason for d in said)


async def test_control_characters_are_pasted_not_pressed():
    """짧은 글에 든 탭은 키로 들어가 초점을 옮기고, 뒤의 빈칸이 단추를 누른다."""
    sent = []

    class D(gui.Desktop):
        async def exec(self, *cmd, **_):
            sent.append(cmd)
            return b""

    d = D("t")
    await d.type_text("a\t\t ")
    await d.type_text("a\r")
    assert all("type" not in cmd for cmd in sent) and len(sent) == 4


# ── 실제 프로그램 ────────────────────────────────────────────


class Eye(Hand):
    """그림 방식의 도구를 실행기와 같은 길(판정 → 실행)로 부른다."""

    approve = False

    async def __call__(self, tool, /, between="", **args):
        self.turn += 1
        t = registry.ALL[tool]
        a, c = t.args.model_validate(args), ToolContext(self.task_id, None, [], self.rt, turn=self.turn)
        d = await t.assess(a, c)
        if d.action == "block" or (d.action == "ask" and not self.approve):
            return d
        if between:
            await self.sh(between)
        return await t.execute(a, c)

    async def spot(self, name, role=""):
        """모델이 그림에서 찾을 자리를 시험에서는 접근성으로 찾는다."""
        code = (
            "import importlib.util as i, json\n"
            "s = i.spec_from_file_location('ui', '/usr/local/bin/ui.py'); u = i.module_from_spec(s)\n"
            "s.loader.exec_module(u); u.Atspi.init(); out = []\n"
            "for _, w in u.windows()[0]:\n"
            "    for o in u.walk(w):\n"
            f"        if u.name_of(o) == {name!r} and u.has(o, u.S.SHOWING) and {role!r} in ('', u.kind(o)):\n"
            "            out += [u.box(o)] if u.box(o) else []\n"
            "print(json.dumps(out))"
        )
        found = json.loads(await self.rt._desktop.exec("python3", "-c", code))
        assert found, f"{name} 이 화면에 없음"
        x, y, w, h = found[-1]
        return [x + w // 2, y + h // 2]

    async def click(self, name, how="left_click", role=""):
        return await self(how, coordinate=await self.spot(name, role))

    async def title(self):
        return await self.sh("xdotool getactivewindow getwindowname")


def earlier():
    """전에 끝낸 작업이 남긴 메모.txt."""
    tid = make_task("전에 한 일")
    with session.write() as s:
        s.get_one(Task, tid).status = "COMPLETED"
    files.save(tid, "메모.txt", "예전 글\n".encode())
    return tid


@pytest.fixture
async def eye(env):
    earlier()
    e = Eye(make_task(caps=("gui",)))
    yield e
    await e.rt.close()


def ok(r):
    return isinstance(r, ToolResult) and r.ok


async def open_memo(e):
    assert ok(await e("desktop_open_app", app="editor"))
    for step in (("key", "ctrl+o"), ("key", "ctrl+l"), ("type", "/work/이전결과/메모.txt"), ("key", "Return")):
        assert ok(await e(step[0], text=step[1])), step
    assert ok(await e("wait", duration=1))
    assert await e.title() == "/work/이전결과/메모.txt - Mousepad"


OPEN = [
    use("desktop_open_app", app="editor"),
    use("key", text="ctrl+o"),
    use("key", text="ctrl+l"),
    use("type", text="/work/이전결과/메모.txt"),
    use("key", text="Return"),
    use("wait", duration=1),
    use("key", text="ctrl+End"),
    use("type", text="새 줄"),
    use("key", text="ctrl+s"),
    use("screenshot"),
]


@needs_docker
@pytest.mark.gui
@pytest.mark.parametrize("yes", [True, False], ids=["허락", "거절"])
async def test_editing_an_earlier_file_waits_for_the_user(env, yes):
    """전에 만든 문서를 그림 방식으로 고친다. 저장은 사용자가 허락한 뒤에만 되고, 이 PC 의 원본은 그대로다."""
    before = earlier()
    tid = make_task("메모.txt 를 찾아 끝에 새 줄을 더해 저장해 줘", caps=("gui",))
    w = Worker(FakeProvider([OPEN, *["메모.txt 끝에 새 줄을 더해 저장했습니다."] * 2]))
    await drain(w)
    assert get(tid).status == "WAITING_APPROVAL", get(tid).status_detail
    a = pending()
    assert (a.summary["title"], a.summary["target"]) == ("파일을 덮어쓸까요?", "메모.txt")
    policy.decide(a.id, yes)
    await drain(w)
    assert files.safe_path(before, "메모.txt").read_text("utf-8") == "예전 글\n"
    if yes:
        assert get(tid).status == "COMPLETED", get(tid).status_detail
        assert files.safe_path(tid, "메모.txt").read_text("utf-8") == "예전 글\n새 줄"
    else:  # 저장했다고 말해도 완료가 아니다
        assert get(tid).error_code == "VERIFY_FAILED" and not files.safe_path(tid, "메모.txt").exists()


@needs_docker
@pytest.mark.gui
async def test_mouse_cannot_go_around_approval(eye):
    e = eye
    await open_memo(e)
    assert ok(await e("type", text="더함"))
    saved = "cat /work/이전결과/메모.txt"
    # 메뉴의 Save. 누르기, 오른쪽 단추, 끌어다 놓기, 글쇠, 누른 채 쓰는 키 모두 저장이 되던 길이다
    assert ok(await e.click("File", role="menu"))
    save = await e.spot("Save", "menu item")
    for how in ("left_click", "right_click"):
        assert (await e(how, coordinate=save)).action == "ask"
    assert (await e("type", text="s")).action == (await e("key", text="Return")).action == "block"
    assert ok(await e("key", text="Escape"))
    drag = await e("left_click_drag", start_coordinate=await e.spot("File", "menu"), coordinate=save)
    assert drag.action == "block"
    assert (await e("left_click", coordinate=[500, 400], text="ctrl+s")).action == "block"
    assert await e.sh(saved) == "예전 글"
    # 저장 창에서 같은 이름을 고른 뒤의 Replace
    assert ok(await e("key", text="ctrl+shift+s"))
    assert (await e.click("Places", role="scroll pane")).action == "block"
    assert (await e.click("File System Root")).action == "block"
    assert (await e.click("Save", "double_click", "button")).action == "block"
    assert ok(await e.click("Save", role="button"))
    d = await e.click("Replace")
    assert (d.action, d.summary["target"]) == ("ask", "메모.txt") and await e.sh(saved) == "예전 글"
    e.approve = True
    assert ok(await e.click("Replace")) and "더함" in await e.sh(saved)


@needs_docker
@pytest.mark.gui
async def test_right_click_menu_and_columns_are_judged(eye):
    e = eye
    assert ok(await e("desktop_open_app", app="files"))
    folder = await e.spot("이전결과")
    wide = [folder[0] + 250, folder[1]]  # 이름이 아니라 날짜 칸을 두 번 눌러도 열린다
    assert ok(await e("double_click", coordinate=wide)) and await e.title() == "이전결과"
    assert ok(await e.click("메모.txt", "right_click"))
    assert (await e("type", text="t")).action == "block"  # 따로 뜬 메뉴도 열린 메뉴다
    assert (await e.click("Open With...")).action == "block"
    d = await e.click("Move to Trash")
    assert (d.action, d.summary["target"]) == ("ask", "메모.txt")
    assert await e.sh("ls /work/이전결과") == "메모.txt"
    assert ok(await e("key", text="Escape"))
    for name in ("Home Folder", "Go"):
        r = await e.click(name)
        assert (r.action == "block") if name == "Home Folder" else ok(r)
    assert (await e.click("Desktop")).action == "block"


@needs_docker
@pytest.mark.gui
async def test_taskbar_cannot_start_programs(eye):
    e = eye
    assert ok(await e("desktop_open_app", app="editor"))
    for x in (14, 300, 953):  # 실행 단추, 창 단추, 시계
        assert (await e("left_click", coordinate=[x, 754])).action == "block"
        assert (await e("scroll", coordinate=[x, 754], scroll_direction="up", scroll_amount=1)).action == "block"
    await e.sh("xdotool mousemove 14 754 click 1; sleep 2")  # 판정을 지나치더라도 실행할 것이 없다
    assert await e.sh("pgrep -a tint2conf || true") == "" and await e.sh("command -v tint2conf || true") == ""


@needs_docker
@pytest.mark.gui
async def test_file_dialog_cannot_delete(eye):
    e = eye
    await open_memo(e)
    assert ok(await e("key", text="ctrl+shift+s"))
    row = await e.spot("메모.txt", "table cell")
    assert (await e("right_click", coordinate=row)).action == "block"
    await e.sh(f"xdotool mousemove {row[0]} {row[1]} click 3; sleep 1")  # 메뉴가 떠 있더라도 지우기는 묻는다
    assert (await e.click("Delete", role="button")).action == "ask"
    assert await e.sh("ls /work/이전결과") == "메모.txt"


@needs_docker
@pytest.mark.gui
async def test_pasting_over_a_file_asks(eye):
    e = eye
    assert ok(await e("desktop_open_app", app="files"))
    await e.sh("echo new > /work/메모.txt; sleep 1")
    assert ok(await e.click("메모.txt")) and ok(await e("key", text="ctrl+c"))
    assert ok(await e.click("이전결과", "double_click")) and ok(await e("wait", duration=1))
    assert ok(await e("key", text="ctrl+v")) and ok(await e("wait", duration=1))
    assert (await e.click("Overwrite")).action == "ask" and await e.sh("cat /work/이전결과/메모.txt") == "예전 글"
    e.approve = True
    assert ok(await e.click("Overwrite")) and ok(await e("wait", duration=1))
    assert await e.sh("cat /work/이전결과/메모.txt") == "new"


@needs_docker
@pytest.mark.gui
async def test_the_window_on_top_decides(eye):
    """겹친 창에서는 실제로 눌릴 위쪽 창의 것으로 판정한다."""
    e = eye
    await e("desktop_open_app", app="files")
    home = await e.spot("Home Folder")
    assert (await e("left_click", coordinate=home)).action == "block"
    await e("desktop_open_app", app="calculator")
    await e.sh(f"xdotool getactivewindow windowmove {home[0] - 100} {home[1] - 150}")
    assert ok(await e("left_click", coordinate=home))  # 계산기의 단추다
    assert await e.title() == "Calculator"
    behind = [home[0], home[1] + 300]
    assert ok(await e("left_click", coordinate=behind)) and await e.title() == "work"  # 뒤 창을 누르면 앞으로 온다
    assert (await e("left_click", coordinate=home)).action == "block"  # 이제 다시 위에 있다
    assert (await e("right_click", coordinate=[1010, 20])).action == "block"  # 바탕화면 메뉴


@needs_docker
@pytest.mark.gui
async def test_input_is_dropped_when_the_screen_changed_after_the_check(eye):
    e = eye
    await open_memo(e)
    r = await e("type", text="x", between="xdotool key ctrl+shift+s; sleep 1")
    assert r.error_code == "STALE_SCREEN" and await e.title() == "Save As"
    assert (await e("left_click", coordinate=[2000, 10])).error_code == "OUT_OF_SCREEN"


# ── 그림에서 개인정보 가리기 ─────────────────────────────────


async def hidden(d, spots, keep=None):
    """그 자리들이 검게 칠해졌는지, 남겨야 할 줄(keep)은 그대로인지. 줄 맨 앞의 깜박이는 커서는 빼고 본다."""
    raw, sent = (Image.open(io.BytesIO(b)).convert("RGB") for b in (await d.screenshot(), await gui.picture(d)))
    same = True
    if keep:
        x, y, w, h = keep
        line = (x + 6, y, x + w, y + h - 3)  # 바로 아랫줄을 칠할 때 2픽셀 넉넉히 덮는다
        same = ImageChops.difference(raw.crop(line), sent.crop(line)).getbbox() is None
    return [sent.getpixel(p) == (0, 0, 0) for p in spots], same


@needs_docker
@pytest.mark.gui
async def test_private_lines_are_painted_over_before_leaving(eye):
    e, d = eye, eye.rt._desktop or await eye.rt.desktop()
    await d.start()
    body = "회의는 화요일입니다.\n연락처 010-1234-5678\n주민번호 900101-1234567\n장소는 3층입니다.\n"
    await d.exec("tee", "/work/명단.txt", stdin=body.encode())
    await d.exec("tee", "/work/page.html", stdin="""<meta charset=utf-8><title>표</title><p>kim@example.com</p>
        <p>평범한 문장</p><p><input type=password value=hunter2 aria-label=암호></p>""".encode())  # fmt: skip
    assert ok(await e("desktop_open_app", app="editor"))
    for step in (("key", "ctrl+o"), ("key", "ctrl+l"), ("type", "/work/명단.txt"), ("key", "Return")):
        assert ok(await e(step[0], text=step[1]))
    assert ok(await e("wait", duration=1))
    rows = {r["text"]: r["box"] for r in await AtspiDriver(d).texts()}
    mid = lambda text: (rows[text][0] + 3, rows[text][1] + rows[text][3] // 2)  # noqa: E731
    black, same = await hidden(d, [mid(line) for line in body.splitlines()], rows["회의는 화요일입니다."])
    assert black == [False, True, True, False] and same

    await d.exec("sh", "-c", "pkill mousepad; true")
    await asyncio.sleep(1)
    assert ok(await e("desktop_open_app", app="browser"))
    await asyncio.sleep(4)
    for args in (("key", "ctrl+l"), ("type", "--delay", "15", "file:///work/page.html"), ("key", "Return")):
        await d.xdo(*args)
        await asyncio.sleep(1)
    await asyncio.sleep(2)
    all_rows = await AtspiDriver(d).texts()
    rows = {r["text"]: r["box"] for r in all_rows}
    secret = next(r["box"] for r in all_rows if r.get("secret"))
    black, _ = await hidden(d, [mid("kim@example.com"), mid("평범한 문장"), (secret[0] + 4, secret[1] + 4)])
    assert black == [True, False, True]


async def test_picture_is_not_sent_when_it_cannot_be_checked(monkeypatch):
    class D(gui.Desktop):
        async def screenshot(self):
            return b"png"

    async def broken(self):
        raise UiError("UI_NO_ANSWER", "x")

    monkeypatch.setattr(AtspiDriver, "texts", broken)
    with pytest.raises(gui.SandboxError) as err:
        await gui.picture(D("t"))
    assert err.value.code == "MASK_FAILED"
    n = iter(range(99))

    async def moving(self):
        return [{"text": str(next(n)), "box": [0, 0, 9, 9]}]

    monkeypatch.setattr(AtspiDriver, "texts", moving)
    with pytest.raises(gui.SandboxError, match="계속 바뀌어"):
        await gui.picture(D("t"))
