"""Windows 함수와 이어지는 곳. ctypes 만 쓴다.

비서가 보내는 입력에는 MARK 를 붙인다. 감시(Watch)는 표식이 없는 입력을 모두 사용자의 것으로 본다.
"""

import ctypes
import os
import threading
from collections.abc import Callable
from ctypes import POINTER, Structure, Union, byref, sizeof, wintypes
from pathlib import Path
from typing import Any

from app.host.guard import Halt
from app.host.hand import Event, absolute

MARK = 0x43564C54  # "CVLT"
LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
wtsapi32 = ctypes.WinDLL("wtsapi32", use_last_error=True)


def _f(lib: Any, name: str, res: Any, *args: Any) -> Any:
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = res, args
    return fn


HWND, BOOL, DWORD, UINT, INT = wintypes.HWND, wintypes.BOOL, wintypes.DWORD, wintypes.UINT, ctypes.c_int
RECT, POINT = wintypes.RECT, wintypes.POINT
EnumProc = ctypes.WINFUNCTYPE(BOOL, HWND, wintypes.LPARAM)
WndProc = ctypes.WINFUNCTYPE(LRESULT, HWND, UINT, wintypes.WPARAM, wintypes.LPARAM)

_dpi = _f(user32, "SetProcessDpiAwarenessContext", BOOL, wintypes.HANDLE)
_metric = _f(user32, "GetSystemMetrics", INT, INT)
_cursor = _f(user32, "GetCursorPos", BOOL, POINTER(POINT))
_enum = _f(user32, "EnumWindows", BOOL, EnumProc, wintypes.LPARAM)
_enum_child = _f(user32, "EnumChildWindows", BOOL, HWND, EnumProc, wintypes.LPARAM)
_visible = _f(user32, "IsWindowVisible", BOOL, HWND)
_is_window = _f(user32, "IsWindow", BOOL, HWND)
_enabled = _f(user32, "IsWindowEnabled", BOOL, HWND)
_iconic = _f(user32, "IsIconic", BOOL, HWND)
_zoomed = _f(user32, "IsZoomed", BOOL, HWND)
_text = _f(user32, "GetWindowTextW", INT, HWND, wintypes.LPWSTR, INT)
_class = _f(user32, "GetClassNameW", INT, HWND, wintypes.LPWSTR, INT)
_pid = _f(user32, "GetWindowThreadProcessId", DWORD, HWND, POINTER(DWORD))
_rect = _f(user32, "GetWindowRect", BOOL, HWND, POINTER(RECT))
_foreground = _f(user32, "GetForegroundWindow", HWND)
_set_foreground = _f(user32, "SetForegroundWindow", BOOL, HWND)
_attach = _f(user32, "AttachThreadInput", BOOL, DWORD, DWORD, BOOL)
_top = _f(user32, "BringWindowToTop", BOOL, HWND)
_show = _f(user32, "ShowWindow", BOOL, HWND, INT)
_from_point = _f(user32, "WindowFromPoint", HWND, POINT)
_ancestor = _f(user32, "GetAncestor", HWND, HWND, UINT)


class _Focus(Structure):
    _fields_ = (
        ("size", DWORD), ("flags", DWORD), ("active", HWND), ("focus", HWND), ("capture", HWND), ("menu", HWND),
        ("move", HWND), ("caret", HWND), ("at", RECT),
    )  # fmt: skip


_gui = _f(user32, "GetGUIThreadInfo", BOOL, DWORD, POINTER(_Focus))
_clips = _f(user32, "GetClipboardSequenceNumber", DWORD)
_owner = _f(user32, "GetWindow", HWND, HWND, UINT)
_style = _f(user32, "GetWindowLongPtrW", ctypes.c_ssize_t, HWND, INT)
_set_style = _f(user32, "SetWindowLongPtrW", ctypes.c_ssize_t, HWND, INT, ctypes.c_ssize_t)
_post = _f(user32, "PostMessageW", BOOL, HWND, UINT, wintypes.WPARAM, wintypes.LPARAM)
_hotkey = _f(user32, "RegisterHotKey", BOOL, HWND, INT, UINT, UINT)
_unhotkey = _f(user32, "UnregisterHotKey", BOOL, HWND, INT)
_thread = _f(kernel32, "GetCurrentThreadId", DWORD)
_open = _f(kernel32, "OpenProcess", wintypes.HANDLE, DWORD, BOOL, DWORD)
_close = _f(kernel32, "CloseHandle", BOOL, wintypes.HANDLE)
_image = _f(kernel32, "QueryFullProcessImageNameW", BOOL, wintypes.HANDLE, DWORD, wintypes.LPWSTR, POINTER(DWORD))
_token = _f(advapi32, "OpenProcessToken", BOOL, wintypes.HANDLE, DWORD, POINTER(wintypes.HANDLE))
_token_info = _f(
    advapi32, "GetTokenInformation", BOOL, wintypes.HANDLE, INT, ctypes.c_void_p, DWORD, POINTER(DWORD)
)  # fmt: skip


def aware_of_dpi() -> None:
    """좌표를 모두 실제 픽셀로 다룬다(모니터마다 배율이 달라도). 창을 만들기 전에 한 번 부른다."""
    _dpi(wintypes.HANDLE(-4))  # PER_MONITOR_AWARE_V2


# ── 입력 보내기 ──────────────────────────────────────────────


class _Mouse(Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", DWORD), ("flags", DWORD), ("time", DWORD),
                ("extra", ULONG_PTR)]  # fmt: skip


class _Key(Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", DWORD), ("time", DWORD), ("extra", ULONG_PTR)]


class _Any(Union):
    _fields_ = [("mouse", _Mouse), ("key", _Key)]


class _Input(Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", DWORD), ("u", _Any)]


_send = _f(user32, "SendInput", UINT, UINT, POINTER(_Input), INT)
_map = _f(user32, "MapVirtualKeyW", UINT, UINT, UINT)
_EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2E}


def _input(e: Event, screen: tuple[int, int, int, int]) -> _Input:
    kind, *a = e
    if kind == "move":
        x, y = absolute(a[0], screen[0], screen[2]), absolute(a[1], screen[1], screen[3])
        return _Input(0, _Any(mouse=_Mouse(x, y, 0, 0x8000 | 0x4000 | 0x0001, 0, MARK)))
    if kind == "button":
        return _Input(0, _Any(mouse=_Mouse(0, 0, 0, 0x0002 if a[1] else 0x0004, 0, MARK)))
    if kind == "wheel":
        return _Input(0, _Any(mouse=_Mouse(0, 0, DWORD(a[0] * 120).value, 0x0800, 0, MARK)))
    up = 0 if a[1] else 0x0002
    if kind == "unit":
        return _Input(1, _Any(key=_Key(0, a[0], 0x0004 | up, 0, MARK)))
    flags = up | (0x0001 if a[0] in _EXTENDED else 0)
    return _Input(1, _Any(key=_Key(a[0], _map(a[0], 0), flags, 0, MARK)))


class RealDevice:
    """이 PC 의 마우스와 키보드."""

    def cursor(self) -> tuple[int, int]:
        p = POINT()
        _cursor(byref(p))
        return p.x, p.y

    def send(self, events: list[Event]) -> None:
        if os.environ.get("APP_ENV") == "test":
            raise RuntimeError("시험에서는 실제 입력을 보내지 않습니다.")
        batch = (_Input * len(events))(*(_input(e, screen()) for e in events))
        if _send(len(events), batch, sizeof(_Input)) != len(events):
            # 화면이 잠겼거나 관리자 권한 창(UAC)이 떠 있으면 입력이 들어가지 않는다. 우회하지 않는다.
            raise Halt("INPUT_BLOCKED", "화면이 잠겼거나 권한을 묻는 창이 떠 있어 Windows 가 입력을 받지 않습니다.")


class _Session(Structure):
    """WTSINFOEXW 의 앞부분."""

    _fields_ = [("level", DWORD), ("_", DWORD), ("id", DWORD), ("state", INT), ("flags", INT)]


_ask_session = _f(
    wtsapi32, "WTSQuerySessionInformationW", BOOL, wintypes.HANDLE, DWORD, INT, POINTER(ctypes.c_void_p), POINTER(DWORD)
)
_free_session = _f(wtsapi32, "WTSFreeMemory", None, ctypes.c_void_p)


def locked() -> bool:
    """이 사용자의 화면이 잠겨 있는지. 알 수 없으면 잠기지 않은 것으로 본다."""
    data, size = ctypes.c_void_p(), DWORD()
    if not _ask_session(None, 0xFFFFFFFF, 25, byref(data), byref(size)):  # 지금 세션의 WTSSessionInfoEx
        return False
    try:
        return bool(ctypes.cast(data, POINTER(_Session)).contents.flags == 0)  # WTS_SESSIONSTATE_LOCK
    finally:
        _free_session(data)


def screen() -> tuple[int, int, int, int]:
    """모든 모니터를 합친 화면의 시작점과 크기."""
    return _metric(76), _metric(77), _metric(78), _metric(79)


# ── 창 ──────────────────────────────────────────────────────


def windows() -> list[int]:
    """보이는 최상위 창. 앞에 있는 것부터."""
    out: list[int] = []

    def each(hwnd: int, _: int) -> bool:
        if _visible(hwnd):
            out.append(hwnd)
        return True

    _enum(EnumProc(each), 0)
    return out


def children(hwnd: int) -> list[int]:
    out: list[int] = []

    def each(child: int, _: int) -> bool:
        out.append(child)
        return True

    _enum_child(hwnd, EnumProc(each), 0)
    return out


def title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    _text(hwnd, buf, 512)
    return buf.value


def class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    _class(hwnd, buf, 256)
    return buf.value


def process_of(hwnd: int) -> int:
    pid = DWORD()
    _pid(hwnd, byref(pid))
    return pid.value


def image_of(pid: int) -> str:
    """프로세스의 실행 파일 전체 경로. 읽을 수 없으면(관리자 권한 등) 빈 글."""
    h = _open(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(1024), DWORD(1024)
        return buf.value if _image(h, 0, buf, byref(n)) else ""
    finally:
        _close(h)


def elevated(pid: int) -> bool:
    """관리자 권한으로 도는 프로그램인지. 알 수 없으면 그렇다고 본다."""
    h = _open(0x1000, False, pid)
    if not h:
        return True
    token = wintypes.HANDLE()
    try:
        if not _token(h, 0x0008, byref(token)):
            return True
        value, size = DWORD(), DWORD()
        ok = _token_info(token, 20, byref(value), sizeof(value), byref(size))
        return not ok or bool(value.value)
    finally:
        if token:
            _close(token)
        _close(h)


def box(hwnd: int) -> tuple[int, int, int, int]:
    r = RECT()
    _rect(hwnd, byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def alive(hwnd: int) -> bool:
    return bool(_is_window(hwnd))


def visible(hwnd: int) -> bool:
    return bool(_visible(hwnd))


def enabled(hwnd: int) -> bool:
    """False 면 그 창에 딸린 대화상자가 먼저 답을 기다리는 것이다."""
    return bool(_enabled(hwnd))


def root(hwnd: int) -> int:
    return int(_ancestor(hwnd, 2) or 0) if hwnd else 0


def owner(hwnd: int) -> int:
    return int(_owner(hwnd, 4) or 0)


def foreground() -> int:
    return int(_foreground() or 0)


def copied() -> int:
    """클립보드가 바뀔 때마다 커지는 수. 무엇이 들었는지는 보지 않는다."""
    return int(_clips())


def focused(hwnd: int) -> int:
    """그 창의 프로그램에서 지금 키보드를 받는 안쪽 창."""
    info = _Focus(size=ctypes.sizeof(_Focus))
    return int(info.focus or 0) if _gui(_pid(hwnd, None), byref(info)) else 0


def child_at(x: int, y: int) -> int:
    """그 자리를 누르면 받는 가장 안쪽 창."""
    return int(_from_point(POINT(x, y)) or 0)


def at_point(x: int, y: int) -> int:
    """그 자리를 누르면 받는 최상위 창."""
    return root(child_at(x, y))


def show(hwnd: int, state: str) -> None:
    _show(hwnd, {"maximize": 3, "minimize": 6, "restore": 9}[state])


def shown_as(hwnd: int) -> str:
    return "minimized" if _iconic(hwnd) else "maximized" if _zoomed(hwnd) else "normal"


def bring_front(hwnd: int) -> None:
    """창을 앞으로 가져온다. Windows 는 뒤에 있는 프로그램이 앞을 차지하지 못하게 막으므로
    지금 앞에 있는 창의 입력 줄에 잠깐 붙어 부탁한다."""
    if _iconic(hwnd):
        _show(hwnd, 9)
    me, other = _thread(), _pid(_foreground(), None) if _foreground() else 0
    joined = other and other != me and _attach(me, other, True)
    try:
        _top(hwnd)
        _set_foreground(hwnd)
    finally:
        if joined:
            _attach(me, other, False)


def never_activate(hwnd: int) -> None:
    """눌러도 초점을 가져가지 않고 작업 표시줄에도 나오지 않는 창으로 만든다."""
    _set_style(hwnd, -20, _style(hwnd, -20) | 0x08000000 | 0x00000080)


def ask_close(hwnd: int) -> None:
    """창 닫기를 부탁한다. 강제로 끄지 않는다."""
    _post(hwnd, 0x0010, 0, 0)


# ── 비상 정지 단축키와 사용자 입력 감시 ───────────────────────


HOTKEY = (0x0002 | 0x0001 | 0x4000, 0x79)  # Ctrl+Alt+F10, 누르고 있어도 한 번만


def hotkey_free() -> bool:
    """단축키를 쓸 수 있는지. 켜기 전에 확인한다."""
    if not _hotkey(None, 7, *HOTKEY):
        return False
    _unhotkey(None, 7)
    return True


class _Class(Structure):
    _fields_ = [("style", UINT), ("proc", WndProc), ("cls_extra", INT), ("wnd_extra", INT),
                ("instance", wintypes.HANDLE), ("icon", wintypes.HANDLE), ("cursor", wintypes.HANDLE),
                ("brush", wintypes.HANDLE), ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR)]  # fmt: skip


class _RawDevice(Structure):
    _fields_ = [("page", wintypes.WORD), ("usage", wintypes.WORD), ("flags", DWORD), ("target", HWND)]


class _RawHeader(Structure):
    _fields_ = [("type", DWORD), ("size", DWORD), ("device", wintypes.HANDLE), ("wparam", wintypes.WPARAM)]


class _RawMouse(Structure):
    _fields_ = [("flags", wintypes.WORD), ("_pad", wintypes.WORD), ("button_flags", wintypes.WORD),
                ("button_data", wintypes.WORD), ("raw_buttons", DWORD), ("x", wintypes.LONG), ("y", wintypes.LONG),
                ("extra", DWORD)]  # fmt: skip


class _RawKey(Structure):
    _fields_ = [("make", wintypes.WORD), ("flags", wintypes.WORD), ("reserved", wintypes.WORD), ("vk", wintypes.WORD),
                ("message", UINT), ("extra", DWORD)]  # fmt: skip


class _RawData(Union):
    _fields_ = [("mouse", _RawMouse), ("key", _RawKey)]


class _Raw(Structure):
    _fields_ = [("header", _RawHeader), ("data", _RawData)]


_register_class = _f(user32, "RegisterClassW", wintypes.ATOM, POINTER(_Class))
_create = _f(
    user32, "CreateWindowExW", HWND, DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, DWORD, INT, INT, INT, INT, HWND,
    wintypes.HANDLE, wintypes.HANDLE, ctypes.c_void_p,
)  # fmt: skip
_default = _f(user32, "DefWindowProcW", LRESULT, HWND, UINT, wintypes.WPARAM, wintypes.LPARAM)
_get = _f(user32, "GetMessageW", INT, POINTER(wintypes.MSG), HWND, UINT, UINT)
_dispatch = _f(user32, "DispatchMessageW", LRESULT, POINTER(wintypes.MSG))
_quit = _f(user32, "PostQuitMessage", None, INT)
_destroy = _f(user32, "DestroyWindow", BOOL, HWND)
_raw_devices = _f(user32, "RegisterRawInputDevices", BOOL, POINTER(_RawDevice), UINT, UINT)
_raw_data = _f(user32, "GetRawInputData", UINT, wintypes.HANDLE, UINT, ctypes.c_void_p, POINTER(UINT), UINT)
_module = _f(kernel32, "GetModuleHandleW", wintypes.HANDLE, wintypes.LPCWSTR)


def read_raw(raw: _Raw) -> tuple[str, float] | None:
    """사용자의 입력이면 (종류, 크기). 비서가 보낸 것이거나 키를 떼는 것이면 None."""
    if raw.header.type == 0:
        m = raw.data.mouse
        if m.extra == MARK:
            return None
        if m.button_flags & 0x0C00:
            return "wheel", 0
        if m.button_flags:
            return "click", 0
        # 절대 좌표로 오는 것(원격 접속, 가상 마우스)은 거리를 알 수 없으니 크게 움직인 것으로 본다
        far = 100.0 if m.flags & 1 else float(abs(m.x) + abs(m.y))
        return ("move", far) if far else None
    k = raw.data.key
    return None if k.extra == MARK or k.flags & 1 else ("key", 0)


class Watch:
    """단축키와 사용자의 입력을 듣는 스레드. 시스템의 입력 흐름에 끼어들지 않고 사본만 받는다."""

    def __init__(self, on_user: Callable[[str, float], None], on_hotkey: Callable[[], None]) -> None:
        self.on_user, self.on_hotkey = on_user, on_hotkey
        self.problem = ""
        self._ready = threading.Event()
        self._hwnd = 0
        self._thread = threading.Thread(target=self._run, name="watch", daemon=True)

    def start(self) -> None:
        """듣기 시작한다. 단축키나 감시를 걸지 못하면 Halt 를 내고, 그러면 PC 를 움직이지 않는다."""
        self._thread.start()
        if not self._ready.wait(5):
            self.problem = "입력 감시를 시작하지 못했습니다."
        if self.problem:
            raise Halt("HOTKEY_FAILED", self.problem)

    def close(self) -> None:
        if self._hwnd:
            _post(self._hwnd, 0x0010, 0, 0)
            self._thread.join(3)

    def _run(self) -> None:
        proc = WndProc(self._message)
        cls = _Class(proc=proc, name="CavletWatch", instance=_module(None))
        _register_class(byref(cls))
        hwnd = _create(0, "CavletWatch", "", 0, 0, 0, 0, 0, HWND(-3), None, cls.instance, None)  # 보이지 않는 창
        self._hwnd = hwnd or 0
        devices = (_RawDevice * 2)(_RawDevice(1, 2, 0x100, hwnd), _RawDevice(1, 6, 0x100, hwnd))
        if not hwnd or not _raw_devices(devices, 2, sizeof(_RawDevice)):
            self.problem = "마우스와 키보드 입력을 지켜볼 수 없습니다."
        elif not _hotkey(hwnd, 1, *HOTKEY):
            self.problem = "비상 정지 단축키(Ctrl+Alt+F10)를 다른 프로그램이 쓰고 있습니다."
        self._ready.set()
        if self.problem:
            return
        msg = wintypes.MSG()
        while _get(byref(msg), None, 0, 0) > 0:
            _dispatch(byref(msg))
        _unhotkey(hwnd, 1)
        _destroy(hwnd)

    def _message(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == 0x0312:
            self.on_hotkey()
        elif msg == 0x0010:
            _quit(0)
            return 0
        elif msg == 0x00FF:
            raw, size = _Raw(), UINT(sizeof(_Raw))
            got = _raw_data(lparam, 0x10000003, byref(raw), byref(size), sizeof(_RawHeader))
            if got not in (0, 0xFFFFFFFF) and (seen := read_raw(raw)):
                self.on_user(*seen)
        return int(_default(hwnd, msg, wparam, lparam))


def system_dir() -> Path:
    return Path(os.environ["SYSTEMROOT"])
