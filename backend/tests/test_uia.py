"""UI Automation 으로 실제 창을 읽고 다루는 시험. 시험용 창만 쓰고 마우스와 키보드 입력은 보내지 않는다."""

import ctypes
import json
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.host import uia, win32
from app.host.guard import Guard, Halt
from app.host.hand import Hand
from tests.test_host import Device

pytestmark = pytest.mark.windows
QUIET, WAIT = 10, 30  # 사용자가 이만큼 손을 떼고 있어야 창을 띄운다. 이만큼 기다려도 쓰고 있으면 건너뛴다(초)


def idle():
    """사용자가 마지막으로 마우스나 키보드를 쓴 뒤 흐른 시간(초)."""
    last = (ctypes.c_uint32 * 2)(8, 0)
    win32.user32.GetLastInputInfo(ctypes.byref(last))
    return ((win32.kernel32.GetTickCount() - last[1]) & 0xFFFFFFFF) / 1000


def alone():
    """시험 창은 초점을 가져온다. 쓰는 중에 띄우면 사용자가 치던 글자가 시험 창으로 들어가고 시험도 떨어진다.

    ponytail: 창을 띄우기 전에만 본다. 시험하는 20초쯤 사이에 쓰기 시작한 것은 막지 못한다.
    """
    end = time.monotonic() + WAIT
    while not win32.locked():
        if idle() >= QUIET:
            return
        if time.monotonic() >= end:
            pytest.skip("사용자가 PC 를 쓰고 있어 시험 창을 띄우지 않았다")
        time.sleep(0.5)
    pytest.skip("화면이 잠겨 있어 시험 창을 띄우지 않았다")


@pytest.mark.parametrize(
    ("locked", "quiet", "why"), [(False, 0, "쓰고 있어"), (True, 99, "잠겨 있어"), (False, 99, None)]
)
def test_no_window_opens_while_the_pc_is_in_use(monkeypatch, locked, quiet, why):
    """2027-01-01 에 사용자가 비서에게 묻던 글자가 시험 창에 들어갔다. 그 전날에는 잠긴 채로 돌려 떨어졌다."""
    monkeypatch.setitem(alone.__globals__, "WAIT", 0)
    monkeypatch.setitem(alone.__globals__, "idle", lambda: quiet)
    monkeypatch.setattr(win32, "locked", lambda: locked)
    if why is None:
        return alone()
    with pytest.raises(pytest.skip.Exception, match=why):
        alone()


@pytest.fixture(scope="module")
def probe():
    alone()
    script = Path(__file__).with_name("host_window.ps1")
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-STA", "-File", str(script)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    yield int(p.stdout.readline())
    p.stdin.close()
    p.wait(10)


@pytest.fixture
def ui(probe):
    win32.aware_of_dpi()
    guard = Guard()
    guard.arm()
    ui = uia.Uia(Hand(guard, Device()), visible=False)
    ui.mine[probe] = "editor"
    return ui


def by_name(state, name):
    return next(e for e in state["elements"] if e["name"] == name)


def test_reads_a_window_as_text(ui):
    s = ui.state(1)
    assert s["active_window"] == {"application": "메모장", "title": s["windows"][0]["title"]}
    plus, body = by_name(s, "더하기"), by_name(s, "본문")
    assert plus["role"] == "button" and plus["id"].startswith("s1-") and "enabled" not in plus
    assert body["role"] == "text" and body["editable"] and body["text"] == "첫 줄"
    assert by_name(s, "꺼진 단추")["enabled"] is False
    assert by_name(s, "파일")["role"] == "menu item"
    assert {"사과", "배", "감"} <= {e["name"] for e in s["elements"] if e["role"] == "row"}
    assert "box" not in plus and len(by_name(ui.state(1, detail=True), "더하기")["box"]) == 4


def test_buttons_are_called_by_their_names(ui):
    """모델은 이름과 번호를 짝지을 때 자주 틀린다. 계산기에서 3 을 누르려다 3번 요소인 창 닫기를 눌렀다."""
    s = ui.state(1)
    n = s["snapshot_id"]
    assert by_name(s, "더하기")["id"] == f"{n}-더하기" and ui.look(2, f"{n}-더하기")["name"] == "더하기"
    assert not [
        e for e in s["elements"] if e["id"].split("-", 1)[1].isdigit() and e["name"] != e["id"].split("-", 1)[1]
    ]
    assert len({e["id"] for e in s["elements"]}) == len(s["elements"])


def test_zero_is_called_like_the_other_digits():
    """한국어 계산기의 0 단추는 이름이 '공'이다. 모델은 다른 숫자처럼 0 이라고 부른다."""
    rows = [(None, {"role": "button", "name": n}) for n in ("1", "공", "더하기")]
    assert uia.codes(rows) == ["1", "0", "더하기"]


def test_parts_of_the_browser_itself_are_not_pages():
    """주소를 적으면 뜨는 추천 목록도 Chrome 안에서는 문서다. 웹페이지로 보면 주소 칸에서 Return 을 못 누른다."""

    def page(url):
        return uia.chrome_ui({"type": 50030, "content": url})

    assert page("chrome://omnibox-popup.top-chrome/")
    assert not page("https://www.lgresearch.ai/") and not page("chrome://settings/") and not page(None)


def test_names_that_cannot_be_numbers():
    def row(name, role="button"):
        return None, {"name": name, "role": role}

    rows = [row("3"), row("저장"), row("저장"), row("창 닫기"), row("a"), row("w1"), row("홍길동", "row"), row("곱")]
    assert uia.codes(rows) == ["3", "b", "c", "d", "a", "e", "f", "곱"]  # 겹치거나 길거나 단추가 아니면 글자로 매긴다
    assert [uia.letters(i) for i in (1, 26, 27, 702, 703)] == ["a", "z", "aa", "zz", "aaa"]


def test_menu_items_under_an_empty_shell_are_shown(ui):
    """탐색기의 새로 만들기 메뉴는 크기도 없고 '숨김'인 껍데기 안에 보이는 항목이 들어 있다."""

    def node(role, name="", offscreen=False, box=(0, 0, 9, 9), kids=()):
        p = {"type": 0, "aid": "", "offscreen": offscreen}
        return SimpleNamespace(role=role, name=name, p=p, box=box, kids=list(kids))

    item, away = node("menu item", "폴더"), node("button", "가려진 단추", offscreen=True)
    root = node("pane", kids=[node("window", "팝업", True, None, [node("menu", kids=[item, away])])])
    ui.describe = lambda n: {"role": n.role, "name": n.name}
    assert [d["name"] for _, d in ui.listed(root, "files", "menu")] == ["폴더"]


def test_a_menu_belongs_to_the_window_that_opened_it(ui, monkeypatch):
    """메뉴가 닫혀도 한동안 그 창이 '앞 창'으로 남는다. 남의 창으로 보고 멈추면 안 된다."""
    main = next(iter(ui.mine))
    monkeypatch.setattr(win32, "owner", lambda h: {901: 900, 900: main}.get(h, 0))
    assert ui.belongs(main) == main and ui.belongs(901) == main  # 보이는지는 따지지 않는다
    assert ui.belongs(555) == 0 and ui.belongs(0) == 0


def test_a_menu_is_not_pulled_to_the_front(ui, monkeypatch):
    """메뉴 창을 앞으로 가져오면 메뉴가 닫힌다. 주인 창이 앞에 있으면 그대로 누른다."""
    main, pulled = next(iter(ui.mine)), []
    monkeypatch.setattr(win32, "owner", lambda h: {900: main, 901: main}.get(h, 0))
    monkeypatch.setattr(win32, "foreground", lambda: main)
    monkeypatch.setattr(win32, "bring_front", pulled.append)
    monkeypatch.setattr(ui, "tree", lambda h: None)
    monkeypatch.setattr(ui, "kind", lambda h, _: {900: "menu", 901: "dialog"}[h])
    assert ui.on_top(900) and not pulled
    ui.on_top(901)
    assert pulled == [901]


def test_the_status_window_does_not_take_the_focus():
    """Tk 는 프로그램의 첫 창을 저절로 활성화한다. 사용자가 쓰던 창이 그대로 앞에 있어야 한다."""
    alone()
    before = win32.foreground()
    code = (
        "from app.host import win32; from app.host.panel import Panel; b = win32.foreground()\n"
        "p = Panel(lambda: 0, lambda: 0, lambda: 0); p.show('waiting', model='시험')\n"
        "p.root.after(400, lambda: (print(win32.foreground() == b, p.hwnd == win32.foreground()), p.root.destroy()))\n"
        "p.root.mainloop()"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=30, cwd=Path(__file__).parents[1]
    )
    assert before and out.stdout.split() == ["True", "False"], out.stderr


def test_the_status_window_can_resume_the_work():
    """멈췄을 때만 ‘이어서 하기’가 된다. 승인처럼 비서 화면에서 봐야 하는 것을 기다릴 때는 누를 수 없다."""
    alone()
    code = (
        "import sys; sys.stdout.reconfigure(encoding='utf-8')\n"
        "from app.host.panel import Panel; hit = []\n"
        "p = Panel(lambda: hit.append('pause'), lambda: 0, lambda: hit.append('resume'))\n"
        "def look(): print(p.pause.cget('text'), p.pause.cget('state'), sep='/')\n"
        "steps = [lambda: p.show('armed'), look, p.pause.invoke, lambda: p.show('paused', '멈춤'), look, p.pause.invoke, look,\n"
        "    lambda: p.show('idle', text='승인'), look, lambda: p.show('idle', text='멈춤', resume=True), look,\n"
        "    lambda: p.show('stopped', '정지'), look, lambda: print(*hit), p.root.destroy]\n"
        "for i, f in enumerate(steps): p.root.after(300 + i * 100, f)\n"
        "p.root.mainloop()"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, encoding="utf-8", timeout=30, cwd=Path(__file__).parents[1]
    )
    assert out.stdout.split("\n")[:7] == [
        "일시 정지/normal", "이어서 하기/normal", "이어서 하기/disabled", "일시 정지/disabled", "이어서 하기/normal",
        "일시 정지/disabled", "pause resume",
    ], out.stderr  # fmt: skip


def test_secrets_never_leave_the_process(ui):
    s = ui.state(1)
    assert "hunter2" not in str(s) and "sk-visible" not in str(s)
    assert by_name(s, "비밀번호")["protected"] and by_name(s, "API 키")["protected"]
    for name in ("비밀번호", "API 키"):
        look = ui.look(2, by_name(s, name)["id"])
        assert look["protected"] and "secret" not in str(look)
        with pytest.raises(uia.Fail) as e:
            ui.read(2, by_name(s, name)["id"], 0, 100)
        assert e.value.code == "PROTECTED"


def test_only_windows_the_assistant_opened_exist(ui, probe):
    del ui.mine[probe]
    s = ui.state(1)
    assert s["windows"] == [] and s["elements"] == [] and s["active_window"] is None


def test_pressing_a_button_reports_the_change(ui):
    s = ui.state(1)
    out = ui.act(2, "invoke", by_name(s, "더하기")["id"])
    assert out["changed"] and out["method"] == "accessibility:invoke"
    assert out["state"]["active_window"]["title"] != s["active_window"]["title"]


def test_numbers_from_an_older_screen_are_refused(ui):
    old = by_name(ui.state(1), "더하기")["id"]
    ui.state(2)
    with pytest.raises(uia.Fail) as e:
        ui.act(3, "invoke", old)
    assert e.value.code == "STALE_ELEMENT"
    with pytest.raises(uia.Fail) as e:  # 지어낸 번호
        ui.act(3, "invoke", "s2-999")
    assert e.value.code == "STALE_ELEMENT"


def test_checks_the_element_again_right_before_acting(ui):
    s = ui.state(1)
    with pytest.raises(uia.Fail) as e:
        ui.act(2, "invoke", by_name(s, "꺼진 단추")["id"])
    assert e.value.code == "DISABLED"
    ui.act(2, "invoke", by_name(s, "사라질 단추")["id"])
    with pytest.raises(uia.Fail) as e:
        ui.act(2, "invoke", by_name(s, "사라질 단추")["id"])
    assert e.value.code in ("ELEMENT_GONE", "HIDDEN")


def test_korean_text_goes_into_a_field(ui):
    text = "CAVLET은 개인용 AI 비서입니다. 100% 한글!\r\n둘째 줄 (특수문자: ~!@#$%^&*)"
    out = ui.act(2, "set_text", by_name(ui.state(1), "본문")["id"], text=text)
    assert by_name(out["state"], "본문")["text"].splitlines() == text.splitlines()
    assert "more" not in by_name(out["state"], "본문")
    out = ui.act(3, "set_text", by_name(out["state"], "본문")["id"], text="세 번째", find="둘째")
    assert "세 번째 줄 (특수" in by_name(out["state"], "본문")["text"]
    got = ui.read(4, by_name(out["state"], "본문")["id"], 0, 6)
    assert got["text"] == "CAVLET" and got["next_offset"] == 6


def test_checkbox_and_list(ui):
    s = ui.state(1)
    out = ui.act(2, "invoke", by_name(s, "자동 줄 바꿈")["id"])
    assert by_name(out["state"], "자동 줄 바꿈")["checked"] is True
    out = ui.act(3, "select", by_name(out["state"], "배")["id"])
    assert by_name(out["state"], "배")["selected"] and not by_name(out["state"], "사과").get("selected")


def test_a_question_must_be_answered_before_the_window_behind_it(ui):
    s = ui.state(1)
    out = ui.act(2, "invoke", by_name(s, "묻기")["id"])["state"]
    assert out["active_window"]["title"] == "확인" and out["windows"][0]["blocks_others"]
    assert "정말 지울까요?" in str(out["elements"])
    look = ui.look(3, by_name(out, "아니요(N)")["id"])
    assert look["window_kind"] == "dialog" and "예(Y)" in look["buttons"]
    with pytest.raises(uia.Fail) as e:
        ui.act(3, "invoke", by_name(s, "더하기")["id"])
    assert e.value.code == "STALE_ELEMENT"
    out = ui.act(3, "invoke", by_name(out, "아니요(N)")["id"])["state"]
    assert out["active_window"]["title"].startswith("CAVLET probe")


def test_nothing_happens_when_paused_or_stopped(ui):
    s = ui.state(1)
    title = s["active_window"]["title"]
    ui.hand.guard.user("click")
    with pytest.raises(Halt) as e:
        ui.act(2, "invoke", by_name(s, "더하기")["id"])
    assert e.value.code == "USER_INPUT" and ui.state(2)["active_window"]["title"] == title


def test_visible_mouse_goes_to_the_real_place(ui, probe):
    """실제 입력 대신 가짜 장치가 받는다. 커서가 단추 안에 도착한 뒤에만 눌러야 한다."""
    ui.visible = True
    ui.on_top = lambda hwnd: True  # 시험 창을 앞으로 끌어내지 않는다
    ui.covered = lambda node, x, y: None
    s = ui.state(1, detail=True)
    x, y, w, h = by_name(s, "더하기")["box"]
    out = ui.act(2, "invoke", by_name(s, "더하기")["id"])
    sent = ui.hand.device.sent
    at = [e for e in sent if e[0] == "move"][-1][1:]
    assert x < at[0] < x + w and y < at[1] < y + h
    assert sent[-2:] == [("button", "left", True), ("button", "left", False)] and out["method"] == "mouse"


def test_many_presses_in_one_turn_keep_the_screen_the_model_saw(ui):
    """계산기는 한 차례에 단추를 여러 번 누른다. 누를 때마다 화면을 새로 읽어도 모델이 본 번호는 살아 있어야 한다."""
    s = ui.state(1)
    for _ in range(uia.KEEP + 2):
        assert ui.look(2, by_name(s, "더하기")["id"])["name"] == "더하기"
        out = ui.act(2, "invoke", by_name(s, "더하기")["id"])
    assert out["target"] == "더하기"  # 번호를 잘못 골랐으면 모델이 알아챌 수 있게, 누른 것의 이름을 알려 준다


def test_a_click_through_overlay_does_not_hide_the_window(ui):
    """LG 그램은 화면 전체에 투명한 창을 늘 덮어 둔다. 누르면 지나가는 창이므로 덮인 것이 아니다."""
    for turn in (1, 3):  # 처음 누르면 투명한 창이 덮이고, 다시 누르면 사라진다
        ui.act(turn + 1, "invoke", by_name(ui.state(turn), "투명 창")["id"])
        s = ui.state(turn + 1)

        def covered(name, s=s, turn=turn):
            node = ui._element(turn + 2, by_name(s, name)["id"])
            return ui.covered(node, *ui._spot(node))

        assert covered("더하기") is None and covered("본문") is None
        assert "다른 것" in covered("깔린 단추")
        assert covered("위 단추") is None  # 탐색기의 이름 칸처럼 줄 위에 뜬 것. 클릭을 받을 안쪽 창으로 가린다


# ── 제어 프로세스 ────────────────────────────────────────────


class Host:
    """진짜 제어 프로세스를 띄워 표준 입출력으로 말한다. APP_ENV=test 라 실제 입력은 보내지 못한다."""

    def __init__(self, folder):
        here = Path(__file__).resolve().parents[1]
        self.p = subprocess.Popen(
            [sys.executable, "-m", "app.host"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=here
        )
        self.n, self.events, self.folder = 0, [], folder

    def ask(self, op, **q):
        self.n += 1
        self.p.stdin.write(json.dumps({"id": self.n, "op": op, **q}) + "\n")
        self.p.stdin.flush()
        while True:
            out = json.loads(self.p.stdout.readline())
            if out.get("id") == self.n:
                if out.get("error") in ("USER_INPUT", "USER_BUSY"):
                    pytest.skip("시험하는 동안 사용자가 PC 를 쓰고 있다")
                return out
            self.events.append(out)

    def close(self):
        self.p.stdin.close()
        return self.p.wait(10)


@pytest.fixture
def host(tmp_path):
    alone()
    h = Host(tmp_path)
    yield h
    if h.p.poll() is None:
        h.close()


def test_the_control_process_reads_and_acts_only_when_started(host, probe):
    assert host.ask("act", turn=2, verb="invoke", element_id="s1-a", args={})["error"] == "NOT_ARMED"
    assert host.ask("start", folder=str(host.folder), windows={}).get("ok") == {}
    arm = {"model": "시험 모델", "visible": False, "capture": False, "folder": str(host.folder)}
    assert host.ask("arm", **arm)["ok"] == {}
    host.ask("tell", text="시험 창을 읽고 있습니다.")
    host.ask("adopt", hwnd=probe, app="editor")
    s = host.ask("state", turn=1, menus=False, detail=False)["ok"]
    assert host.ask("capture")["ok"] == {}  # 허락하지 않으면 찍지 않는다
    out = host.ask("act", turn=2, verb="invoke", element_id=by_name(s, "더하기")["id"], args={})
    assert (
        out["ok"]["changed"] and win32.class_name(win32.foreground()) != "TkTopLevel"
    )  # 상태 표시창은 초점을 안 받는다
    stale = host.ask("act", turn=2, verb="invoke", element_id="s9-1", args={})
    assert stale["error"] == "STALE_ELEMENT" and stale["state"]["elements"]
    host.ask("disarm", text="")
    assert host.ask("act", turn=3, verb="invoke", element_id="s2-a", args={})["error"] == "NOT_ARMED"


def test_the_control_process_ends_with_its_parent(host):
    host.ask("start", folder=str(host.folder), windows={})
    assert not win32.hotkey_free()
    assert host.close() == 0 and win32.hotkey_free()


def test_the_control_process_does_not_start_when_the_hotkey_is_taken(host):
    other = win32.Watch(lambda *_: None, lambda: None)
    other.start()
    try:
        assert host.ask("start", folder=str(host.folder), windows={})["error"] == "HOTKEY_FAILED"
    finally:
        other.close()


async def test_the_worker_side_talks_to_a_real_process(env, probe):
    """일꾼 쪽 HostClient 가 진짜 프로세스를 띄워 읽고, 쉬게 하고, 끝낸다."""
    from app.db import session
    from app.host.client import HostClient
    from app.tools import windows
    from app.tools.ui_driver import UiError

    with session.write() as s:
        session.put_setting(s, "windows_control", {"at": "now"})
    client = HostClient()
    client.model = "시험 모델"
    client.begin(visible=False, folder=windows.folder())
    try:
        await client.ready()
        await client._ask("adopt", hwnd=probe, app="editor")
        s = await client.state(1)
        assert by_name(s, "더하기") and s["active_window"]["application"] == "메모장"
        with pytest.raises(UiError) as e:
            await client.act(2, "invoke", "s9-1")
        assert e.value.code == "STALE_ELEMENT" and e.value.state["elements"]
        client._event("paused", "마우스를 움직이셔서 멈췄습니다.")
        with pytest.raises(UiError, match="마우스"):
            await client.ready()
        await client.rest("승인을 기다립니다.")
        with pytest.raises(UiError) as e:
            await client.act(3, "invoke", "s1-a")
        assert e.value.code == "NOT_ARMED"
    except UiError as e:
        if e.code in ("USER_INPUT", "USER_BUSY"):
            pytest.skip("시험하는 동안 사용자가 PC 를 쓰고 있다")
        raise
    finally:
        p = client._p
        await client.close()
    assert p.returncode == 0 and win32.hotkey_free()
