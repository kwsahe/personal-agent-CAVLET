"""이 PC 를 직접 다루는 기능의 규칙. 가짜 장치를 끼워 시험하므로 실제 마우스와 키보드는 움직이지 않는다."""

import math

import pytest

from app.host import apps, win32
from app.host.__main__ import Service
from app.host.guard import Guard, Halt
from app.host.hand import Hand, absolute, chord, path, strokes
from app.host.uia import Fail


class Clock:
    def __init__(self):
        self.now = 100.0
        self.during = []  # 기다리는 동안 일어날 일 (언제, 무엇)

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        end = self.now + seconds
        while self.during and self.during[0][0] <= end:
            at, what = self.during.pop(0)
            self.now = max(self.now, at)
            what()
        self.now = max(self.now, end)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def guard(clock):
    g = Guard(clock=clock, sleep=clock.sleep)
    g.arm()
    return g


class Device:
    """보낸 입력을 적어 두는 가짜 장치. 커서는 보낸 대로 움직인다."""

    def __init__(self, at=(100, 100)):
        self.at, self.sent, self.hook = at, [], None

    def cursor(self):
        return self.at

    def send(self, events):
        for e in events:
            self.sent.append(e)
            if e[0] == "move":
                self.at = e[1:3]
            if self.hook:
                self.hook(e)


@pytest.fixture
def device():
    return Device()


@pytest.fixture
def hand(guard, device, clock):
    return Hand(guard, device, sleep=clock.sleep)


# ── 멈춤 규칙 ────────────────────────────────────────────────


def test_nothing_moves_until_armed(clock, device):
    g = Guard(clock=clock, sleep=clock.sleep)
    with pytest.raises(Halt) as e:
        Hand(g, device, sleep=clock.sleep).move(500, 500)
    assert e.value.code == "NOT_ARMED" and device.sent == []


def test_waits_for_the_user_to_let_go_before_starting(clock):
    g = Guard(clock=clock, sleep=clock.sleep)
    g.user("move", 50)  # '시작하기'를 누르고 손을 떼는 중
    clock.during = [(100.4, lambda: g.user("move", 50)), (100.9, lambda: g.user("move", 5))]
    g.arm(quiet=1.0)
    assert g.state == "armed" and clock.now >= 101.9


def test_gives_up_when_the_user_keeps_working(clock):
    g = Guard(clock=clock, sleep=clock.sleep)
    g.user("key")
    clock.during = [(100 + i / 2, lambda: g.user("key")) for i in range(100)]
    with pytest.raises(Halt) as e:
        g.arm(quiet=1.0, limit=5)
    assert e.value.code == "USER_BUSY" and g.state == "idle"


@pytest.mark.parametrize("kind", ["click", "wheel", "key"])
def test_any_click_or_key_from_the_user_pauses(guard, kind):
    guard.user(kind)
    assert guard.state == "paused"
    with pytest.raises(Halt) as e:
        guard.gate()
    assert e.value.code == "USER_INPUT"


def test_a_real_mouse_move_pauses_but_a_shaking_desk_does_not(guard, clock):
    for _ in range(20):  # 책상이 흔들려 1픽셀씩 튀는 것
        guard.user("move", 1)
        clock.now += 0.2
    assert guard.state == "armed"
    for _ in range(5):
        guard.user("move", 8)
    assert guard.state == "paused"


def test_user_input_is_ignored_while_waiting_for_an_approval(guard):
    guard.disarm()
    guard.user("click")
    assert guard.state == "idle" and not guard.take_touched()


def test_remembers_that_the_user_touched_the_screen(guard):
    guard.user("click")
    guard.arm()
    assert guard.take_touched() and not guard.take_touched()


def test_emergency_stop_cannot_be_undone_by_the_app(guard):
    seen = []
    guard.on_change = lambda state, why: seen.append(state)
    guard.stop("단축키")
    for again in (guard.arm, guard.disarm, lambda: guard.pause("button")):
        try:
            again()
        except Halt as e:
            assert e.code == "EMERGENCY_STOP"
    assert guard.state == "stopped" and seen == ["stopped"]


def test_stop_ends_the_wait_before_starting(clock):
    g = Guard(clock=clock, sleep=clock.sleep)
    g.user("key")
    clock.during = [(100.3, lambda: g.stop("단축키"))]
    with pytest.raises(Halt) as e:
        g.arm(quiet=5)
    assert e.value.code == "EMERGENCY_STOP" and clock.now < 101


# ── 마우스 ──────────────────────────────────────────────────


def test_cursor_glides_and_lands_exactly(hand, device, clock):
    began = clock.now
    hand.move(1700, 900)
    points = [e[1:3] for e in device.sent]
    steps = [math.dist(a, b) for a, b in zip([(100, 100), *points], points, strict=False)]
    assert device.at == (1700, 900) and len(points) > 30
    assert steps[0] < max(steps) / 3 and steps[-1] < max(steps) / 3  # 천천히 떠나 천천히 도착한다
    assert 0.3 < clock.now - began < 1.5


def test_far_moves_take_longer_but_not_forever():
    near, far = path((0, 0), (40, 0)), path((0, 0), (3000, 1500))
    assert len(near) < len(far) and far[-1][2] <= 1.2
    assert path((5, 5), (5, 5)) == []


def test_click_presses_and_releases(hand, device):
    hand.click()
    assert device.sent == [("button", "left", True), ("button", "left", False)]


def test_mouse_stops_midway_when_the_user_grabs_it(hand, device, guard):
    device.hook = lambda e: len(device.sent) == 10 and guard.user("click")
    with pytest.raises(Halt):
        hand.move(1700, 900)
    assert len(device.sent) == 10 and guard.state == "paused"


def test_mouse_stops_midway_on_the_emergency_stop(hand, device, guard):
    device.hook = lambda e: len(device.sent) == 10 and guard.stop("단축키")
    with pytest.raises(Halt):
        hand.move(1700, 900)
    assert len(device.sent) == 10 and guard.state == "stopped"
    with pytest.raises(Halt):  # 다시 시켜도 움직이지 않는다
        hand.move(10, 10)
    assert len(device.sent) == 10


def test_a_cursor_that_is_not_where_we_put_it_means_the_user_moved_it(hand, device, guard):
    def drag_away(e):
        if len(device.sent) == 12:
            device.at = (20, 1000)

    device.hook = drag_away
    with pytest.raises(Halt) as e:
        hand.move(1700, 900)
    assert e.value.code == "USER_INPUT" and guard.take_touched()


def test_stop_during_a_click_still_lets_the_button_go(hand, device, guard):
    device.hook = lambda e: e == ("button", "left", True) and guard.stop("단축키")
    with pytest.raises(Halt):
        hand.click(2)
    assert device.sent == [("button", "left", True), ("button", "left", False)] and hand.held == []


def test_every_pixel_survives_the_conversion():
    """Windows 는 0~65535 로 바꾼 좌표를 다시 픽셀로 내린다. 배율과 음수 좌표에서도 같은 픽셀이어야 한다."""
    for left, width in ((0, 2560), (-1920, 4480), (0, 1366), (-2560, 6400)):
        for x in range(left, left + width):
            n = absolute(x, left, width)
            assert 0 <= n <= 65535 and left + (n * width >> 16) == x


# ── 키보드 ──────────────────────────────────────────────────


def test_korean_goes_in_as_unicode_without_the_ime():
    assert strokes("가A1!") == [("unit", 0xAC00), ("unit", 65), ("unit", 49), ("unit", 33)]
    assert strokes("줄\r\n바\n꿈\t") == [
        *(("unit", 0xC904), ("key", 0x0D), ("unit", 0xBC14), ("key", 0x0D), ("unit", 0xAFC8), ("key", 0x09)),
    ]
    assert strokes("😀") == [("unit", 0xD83D), ("unit", 0xDE00)]  # 두 조각으로 나뉘는 글자


def test_typing_checks_the_guard_for_every_letter(hand, device, guard):
    device.hook = lambda e: len(device.sent) == 6 and guard.stop("단축키")
    with pytest.raises(Halt):
        hand.type("가나다라마바사")
    assert len(device.sent) == 6 and hand.held == []


def test_presses_are_counted_once_and_handed_over(hand):
    """실제로 누른 것만 센다. 커서를 옮기는 것은 누른 것이 아니다. 넘겨준 만큼은 다시 세지 않는다."""
    hand.move(30, 30)
    hand.click(2)
    hand.wheel(-3)
    hand.type("가나")
    hand.press("ctrl+s")
    assert hand.take() == [5, 4] and hand.take() == [0, 0]


def test_shortcut_releases_modifiers_in_reverse(hand, device):
    hand.press("ctrl+shift+s")
    keys = [(e[1], e[2]) for e in device.sent]
    assert keys == [(0x11, True), (0x10, True), (0x53, True), (0x53, False), (0x10, False), (0x11, False)]


def test_unknown_keys_are_refused():
    assert chord("Page_Down") == [0x22] and chord("ctrl+End") == [0x11, 0x23]
    for bad in ("win+r", "super+d", "ctrl+alt+delete+x", "", "ctrl+", "volumeup"):
        with pytest.raises(ValueError):
            chord(bad)


# ── Windows 와 이어지는 곳 ───────────────────────────────────


def test_our_input_carries_a_mark_and_everything_else_is_the_user():
    raw = win32._Raw()
    raw.data.mouse.x, raw.data.mouse.y = 30, -4
    assert win32.read_raw(raw) == ("move", 34)
    raw.data.mouse.extra = win32.MARK
    assert win32.read_raw(raw) is None
    raw.data.mouse.extra, raw.data.mouse.button_flags = 0, 0x0001
    assert win32.read_raw(raw) == ("click", 0)
    raw.data.mouse.button_flags = 0x0400
    assert win32.read_raw(raw) == ("wheel", 0)

    key = win32._Raw()
    key.header.type, key.data.key.vk = 1, 0x41
    assert win32.read_raw(key) == ("key", 0)
    key.data.key.flags = 1  # 떼는 것은 세지 않는다
    assert win32.read_raw(key) is None
    key.data.key.flags, key.data.key.extra = 0, win32.MARK
    assert win32.read_raw(key) is None


def test_events_become_marked_windows_input():
    screen = (0, 0, 2560, 1600)
    made = [win32._input(e, screen) for e in [("move", 2559, 0), ("button", "left", True), ("wheel", -1)]]
    assert all(i.type == 0 and i.mouse.extra == win32.MARK for i in made)
    assert made[0].mouse.dx * 2560 >> 16 == 2559 and made[2].mouse.data == 0xFFFFFF88
    unit, end = win32._input(("unit", 0xAC00, False), screen), win32._input(("key", 0x23, True), screen)
    assert (unit.key.scan, unit.key.flags, unit.key.extra) == (0xAC00, 0x0006, win32.MARK)
    assert end.key.vk == 0x23 and end.key.flags & 1  # 숫자판이 아닌 End


def test_automatic_tests_can_never_move_the_real_mouse():
    with pytest.raises(RuntimeError):
        win32.RealDevice().send([("move", 1, 1)])


def test_does_not_start_without_the_emergency_hotkey():
    first, second = (win32.Watch(lambda *_: None, lambda: None) for _ in range(2))
    if not win32.hotkey_free():
        pytest.skip("다른 프로그램이 Ctrl+Alt+F10 을 쓰고 있다")
    first.start()
    try:
        assert not win32.hotkey_free()
        with pytest.raises(Halt) as e:
            second.start()
        assert e.value.code == "HOTKEY_FAILED"
    finally:
        first.close()
    assert win32.hotkey_free()


# ── 허용 프로그램 ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("image", "cls", "app"),
    [
        (
            r"C:\Program Files\WindowsApps\Microsoft.WindowsCalculator_11.2_x64__8wekyb3d8bbwe\CalculatorApp.exe",
            "ApplicationFrameWindow",
            "calculator",
        ),
        (
            r"C:\Program Files\WindowsApps\Microsoft.WindowsNotepad_11.2_x64__8wekyb3d8bbwe\Notepad\Notepad.exe",
            "Notepad",
            "editor",
        ),
        (r"C:\Windows\System32\notepad.exe", "Notepad", "editor"),
        (r"C:\Windows\explorer.exe", "CabinetWClass", "files"),
        (r"C:\Windows\explorer.exe", "Shell_TrayWnd", None),  # 작업 표시줄
        (r"C:\Windows\explorer.exe", "Progman", None),  # 바탕화면
        (r"C:\Users\me\Downloads\notepad.exe", "Notepad", None),  # 이름만 같은 프로그램
        (r"C:\Users\me\WindowsApps\Microsoft.WindowsNotepad_1\Notepad.exe", "Notepad", None),
        (r"C:\Program Files\Google\Chrome\Application\chrome.exe", "Chrome_WidgetWin_1", "browser"),
        (r"C:\Windows\System32\cmd.exe", "ConsoleWindowClass", None),
        (r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe", "ConsoleWindowClass", None),
        (r"C:\Windows\regedit.exe", "RegEdit_RegEdit", None),
        ("", "Notepad", None),  # 관리자 권한이라 경로를 읽을 수 없는 것
    ],
)
def test_programs_are_known_by_their_file_not_their_title(image, cls, app, monkeypatch):
    monkeypatch.setenv("SYSTEMROOT", r"C:\Windows")
    monkeypatch.setenv("PROGRAMFILES", r"C:\Program Files")
    assert apps.app_of(image, cls) == app


# ── 잠긴 화면 ───────────────────────────────────────────────


@pytest.mark.parametrize(("locked", "code"), [(True, "INPUT_BLOCKED"), (False, "COVERED")])
def test_what_fails_behind_the_lock_screen_is_not_the_models_mistake(monkeypatch, locked, code):
    """잠금 화면이 앞에 있으면 ‘다른 창이 덮고 있다’고 답했다. 모델은 헛되이 다시 해 보고, 비교 시험은 모델의 실패로 적는다."""

    def act(**_):
        raise Fail("COVERED", "다른 창이 그 자리를 덮고 있습니다.")

    service = object.__new__(Service)
    service.op_act = act
    monkeypatch.setattr(win32, "locked", lambda: locked, raising=False)
    with pytest.raises(Halt) as e:
        service.do("act", {"turn": 1})
    assert e.value.code == code and isinstance(e.value, Fail) is not locked
