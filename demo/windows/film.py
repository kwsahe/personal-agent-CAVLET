# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""이 PC 를 다루는 실제 K-EXAONE 을 녹화한다. 사용법: .venv\\Scripts\\python.exe demo\\windows\\film.py A B C

**사용자가 녹화를 허락한 때에만 돌린다.** 실제 마우스와 키보드가 움직이고 화면 일부가 녹화된다.

- 화면 전체를 단색 배경막으로 덮고 그 위에 비서가 연 창만 보이게 한다. 왼쪽 위 1920x1440 만 찍으므로
  작업 표시줄과 오른쪽 아래의 알림은 찍히지 않는다.
- 탐색기와 저장 창의 폴더 목록에는 개인 폴더 이름이 보일 수 있다. 그 자리를 함께 적어 두고 편집할 때 가린다.
- 배경막 위에 모르는 창이 뜨면 기록에 남기고, 편집 도구는 그런 회차를 쓰지 않는다.
- 스크립트는 사용자 역할(요청 입력)과 카메라 역할(창을 찍는 자리 안으로 옮기기)만 맡는다. 클릭과 글은 모두 모델이 정한다.
"""

import base64
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))  # 배경막은 이 파일만 따로 띄운다
from app.host import win32  # noqa: E402
from app.host.__main__ import program_of  # noqa: E402
from run import (  # noqa: E402
    HERE,
    LOGS,
    MEMORIES,
    ROOT,
    STUDIO,
    TEST,
    URL,
    call,
    clear_leftovers,
    may_start,
    only_one,
    prepare,
    put_away,
    serve,
    sql,
    tidy,
)

RAW, NOTES = HERE / "raw", LOGS  # 영상과 실행 기록을 두는 곳
AREA = (1920, 1440)  # 찍는 자리. 화면의 왼쪽 위에서 시작한다
VIEW = {"width": 648, "height": 900}  # 시연 영상 오른쪽 칸의 크기
SPOT = {"calculator": (560, 240, 800, 960), "editor": (240, 200, 1440, 1040), "files": (240, 200, 1440, 1040)}
GOALS = {
    "A": "계산기를 실행하고 3480 곱하기 26에서 12500을 뺀 다음 8로 나눈 결과를 알려줘.",
    "B": "메모장을 열고 CAVLET이라는 개인용 AI 비서를 소개하는 한국어 문서를 5문장으로 작성해서 CAVLET_소개.txt라는 이름으로 테스트 폴더에 저장해줘.",
    "C": "파일 탐색기로 테스트 폴더를 열고, 저장된 파일의 이름과 크기를 확인해서 알려줘.",
}
DONE = {"COMPLETED", "FAILED", "CANCELLED", "WAITING_USER", "WAITING_APPROVAL", "PAUSED_POLICY", "PAUSED_BUDGET"}
FRESH, NEEDED = {"A", "B"}, {"B"}  # 빈 폴더에서 시작할 것, 끝나지 않으면 다음을 할 수 없는 것
CLOSES: set[str] = set()  # 끝나면 비서가 연 창을 닫고 다음을 시작할 것
OURS = {"notepad.exe", "calculatorapp.exe"}  # 창이 뜨는 도중에는 어느 프로그램인지 아직 모를 수 있다
LISTS = {"SysTreeView32", "NamespaceTreeControl"}  # 왼쪽 폴더 목록
CURTAIN = "#dbe7e2"
user32 = ctypes.windll.user32


HARMLESS = {"lgdisplayservice.exe"}  # LG 화면 관리 프로그램은 픽셀이 투명한 창으로 화면을 늘 덮고 있다. 찍히는 것이 없다


# ── 배경막 ─────────────────────────────────────────────────────


def lift(hwnd: int) -> None:
    """배경막을 지금 있는 창들 바로 위로 올린다. 늘 위로 올렸다가 풀면 그 자리에 놓인다."""
    for after in (-1, -2):
        user32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(after), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)


def curtain() -> None:
    """화면 전체를 덮는 창. 표준 입력이 닫히면(부른 쪽이 끝나면) 스스로 사라진다."""
    import tkinter as tk

    win32.aware_of_dpi()
    r = tk.Tk()
    r.withdraw()
    r.overrideredirect(True)
    r.configure(bg=CURTAIN)
    w, h = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    r.geometry(f"{w}x{h}+0+0")
    tk.Label(
        r, text="녹화 중\n\n마우스와 키보드에서\n손을 떼 주세요\n\n멈추기\nCtrl+Alt+F10", bg=CURTAIN, fg="#15302d",
        font=("맑은 고딕", 18),
    ).place(x=AREA[0] + 60, y=200)  # fmt: skip
    r.deiconify()
    r.update()
    hwnd = win32.root(r.winfo_id())
    win32.never_activate(hwnd)
    lift(hwnd)
    print(hwnd, flush=True)
    threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
    r.mainloop()


def settle(cam: "Camera") -> None:
    """녹화 직전에 배경막 위를 비운다. 앞에서 닫은 창이 늦게 사라지면 Windows 가 그때 사용자의 창을 올린다."""
    quiet = 0
    for _ in range(40):  # 길어야 20초
        if any(exe not in HARMLESS for _, _, exe, _ in cam.above()):
            lift(cam.curtain)
            quiet = 0
        elif (quiet := quiet + 1) == 4:
            win32.bring_front(cam.curtain)  # 상태 표시창은 뜰 때 앞에 있던 창을 도로 올린다. 사용자의 창이 올라오지 않게 한다
            return
        time.sleep(0.5)
    raise SystemExit("배경막 위에 다른 창이 남아 있어 녹화를 시작하지 않습니다.")


def cloaked(hwnd: int) -> bool:
    v = ctypes.c_int()
    ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(hwnd), 14, ctypes.byref(v), 4)
    return bool(v.value)


class Camera(threading.Thread):
    """배경막 위의 창을 지켜본다. 비서의 창은 찍는 자리로 옮기고, 가릴 자리와 모르는 창을 적는다."""

    def __init__(self, hwnd: int, before: set[int]) -> None:
        super().__init__(daemon=True)
        self.curtain, self.before, self.on = hwnd, before, True
        self.placed: set[int] = set()
        self.covers: list[tuple[float, list]] = []
        self.strangers: list[dict] = []
        self.track: list[tuple] = []  # (시각, 커서 자리, 눌렀는지, 앞에 있는 창의 프로그램과 자리, 글자 커서 자리)
        self.calm = threading.Event()

    def above(self) -> list[tuple[int, str, str, tuple[int, int, int, int]]]:
        """(번호, 종류, 프로그램, 자리). 위에 있는 창부터."""
        out = []
        for h in win32.windows():
            if h == self.curtain:
                return out
            x, y, w, t = win32.box(h)
            if cloaked(h) or w < 2 or t < 2 or x >= AREA[0] or y >= AREA[1] or x + w <= 0 or y + t <= 0:
                continue
            out.append((h, win32.class_name(h), Path(win32.image_of(win32.process_of(h))).name.lower(), (x, y, w, t)))
        return []  # 배경막이 없으면 아무것도 믿을 수 없다

    def odd(self, kind: str, exe: str, box: object) -> None:
        if not kind:  # 보는 사이에 사라진 창이다. 있는 창은 종류가 비지 않는다
            return
        if not any((s["class"], s["exe"]) == (kind, exe) for s in self.strangers):
            self.strangers.append({"at": time.time(), "class": kind, "exe": exe, "box": box})

    def hide(self, hwnd: int, cls: str, app: str, box: tuple, over: list) -> list[list]:
        """이 창에서 가릴 자리. [자리, 그 안에서 그대로 보일 자리들]"""
        names = ((c, win32.class_name(c)) for c in win32.children(hwnd))
        return [[win32.box(c), list(over)] for c, n in names if n in LISTS or (cls == "#32770" and n == "SHELLDLL_DefView")]

    def caret(self) -> list[int] | None:
        """글자를 쓰고 있는 자리. 여기서는 보지 않는다."""

    def follow(self, above: list) -> None:
        """커서와 누름을 읽기만 한다. 편집할 때 어디를 크게 보일지 정하는 데 쓴다."""
        p = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(p))
        down = bool(user32.GetAsyncKeyState(1) & 0x8001)  # 지금 눌려 있거나 지난번에 본 뒤로 눌렀다
        front = next(([program_of(h)[0] or exe, box] for h, _, exe, box in above if h == win32.foreground()), None)
        now = ([p.x, p.y], down, front, self.caret())
        if not self.track or self.track[-1][1:] != now:
            self.track.append((time.time(), *now))

    def look(self) -> None:
        now, covers, over = time.time(), [], []
        if not win32.alive(self.curtain):
            self.odd("배경막 없음", "", None)
        above = self.above()
        self.follow(above)
        for h, cls, exe, box in above:
            app = program_of(h)[0]
            mine = h not in self.before and (app or exe in OURS or win32.owner(h) in self.placed)
            if not mine and exe not in HARMLESS and (exe or win32.alive(h)):  # 읽는 사이에 사라진 창은 프로그램을 알 수 없다
                self.odd(cls, exe, box)
            if app in SPOT and mine and h not in self.placed:
                self.placed.add(h)
                if user32.IsZoomed(ctypes.c_void_p(h)):
                    user32.ShowWindow(ctypes.c_void_p(h), 4)  # 최대화를 풀되 초점은 건드리지 않는다
                user32.SetWindowPos(ctypes.c_void_p(h), None, *SPOT[app], 0x0004 | 0x0010)
            covers += self.hide(h, cls, app, box, over)
            if cls == "Auto-Suggest Dropdown":
                covers.append([box, list(over)])
            if mine:
                over.append(box)
        if not self.covers or self.covers[-1][1] != covers:
            self.covers.append((now, covers))

    def run(self) -> None:
        while self.on:
            try:
                self.look()
            except OSError:
                pass  # 보는 사이 닫힌 창
            time.sleep(0.03)


class Film:
    """화면의 왼쪽 위 자리만 찍는다. 첫 줄에 적히는 시작 시각은 이 PC 의 시계다."""

    def __init__(self, out: Path) -> None:
        self.out, self.log = out, open(out.with_suffix(".log"), "wb")
        cmd = ["ffmpeg", "-hide_banner", "-y", "-f", "gdigrab", "-framerate", "30", "-draw_mouse", "1", "-offset_x", "0", "-offset_y", "0"]
        cmd += ["-video_size", f"{AREA[0]}x{AREA[1]}", "-i", "desktop", "-c:v", "libx264", "-preset", "ultrafast", "-qp", "8", "-g", "60"]
        self.p = subprocess.Popen([*cmd, str(out)], stdin=subprocess.PIPE, stdout=self.log, stderr=self.log)

    def finish(self) -> float:
        try:
            self.p.communicate(b"q", timeout=30)
        except subprocess.TimeoutExpired:  # 두면 디스크를 계속 쓰고 다음 화면까지 찍는다
            self.p.kill()
            self.p.wait(10)
            raise
        finally:
            self.log.close()
        return float(re.search(r"start: ([\d.]+)", self.out.with_suffix(".log").read_text("utf-8", "replace"))[1])


def run(key: str, page, hwnd: int, before: set[int]) -> dict:  # noqa: ANN001 playwright Page
    goal = GOALS[key]
    take = len(list(NOTES.glob(f"film_{key}_take*.json"))) + 1
    stem = f"film_{key}_take{take}"
    shots = RAW / f"{stem}_assistant"
    shots.mkdir(parents=True, exist_ok=True)
    frames: list[tuple[float, str]] = []
    cdp = page.context.new_cdp_session(page)

    def keep(e: dict) -> None:
        name = f"{len(frames):05}.png"
        (shots / name).write_bytes(base64.b64decode(e["data"]))
        frames.append((e["metadata"]["timestamp"], name))
        cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})

    cdp.on("Page.screencastFrame", keep)
    page.goto(f"{URL}/tasks/")
    page.wait_for_load_state("networkidle")
    cam = Camera(hwnd, before)
    settle(cam)
    cam.start()
    film = Film(RAW / f"{stem}_desktop.mkv")
    cdp.send("Page.startScreencast", {"format": "png", "maxWidth": 4000, "maxHeight": 4000})
    print(f"\n━━ {stem}\n요청: {goal}", flush=True)
    try:
        page.wait_for_timeout(1200)
        page.get_by_text("일을 직접 적어 맡기기").click()
        page.wait_for_timeout(500)
        page.get_by_label("할 일").press_sequentially(goal, delay=35)
        page.get_by_label("이 PC", exact=True).check()
        page.wait_for_timeout(1200)
        old = {t["id"] for t in sql("select id from tasks")}
        asked_at = time.time()
        page.get_by_role("button", name="이 PC에서 시작하기").click()
        task = None
        while not task:
            page.wait_for_timeout(100)
            task = next((t["id"] for t in sql("select id from tasks") if t["id"] not in old), None)
        seen, status, resumed = 0, None, []
        while status not in DONE:
            page.wait_for_timeout(250)
            events = sql("select type,payload,created_at from task_events where task_id=? order by id", task)
            for e in events[seen:]:
                p = json.loads(e["payload"])
                if e["type"] != "model_call" and p.get("code") != "BUSY":
                    print(f"  [{time.time() - asked_at:5.1f}] {e['type']:13} {p.get('code') or ''} {p.get('text') or p.get('reason') or p.get('detail') or ''}"[:200], flush=True)
            seen = len(events)
            now = sql("select status,error_code from tasks where id=?", task)[0]
            status = now["status"]
            if status == "WAITING_USER" and now["error_code"] == "BUSY" and len(resumed) < 3:  # 무료 서버가 붐빌 때만
                print("  서버가 붐벼 30초 뒤 사용자 대신 ‘이어서 하기’를 누름", flush=True)
                page.wait_for_timeout(30_000)
                resumed.append(time.time())
                page.get_by_role("button", name="이어서 하기").first.click()
                page.wait_for_timeout(1500)
                status = None
        page.wait_for_timeout(4000)
    finally:
        cdp.send("Page.stopScreencast")
        cam.on = False
        start = film.finish()
    t = sql("select * from tasks where id=?", task)[0]
    calls = sql("select provider,model,status,billable,reserved_micro,actual_micro,usage,latency_ms,error,created_at,updated_at "
                "from model_calls where task_id=? order by created_at", task)  # fmt: skip
    files = sql("select name,size,sha256,rel_path,meta from artifacts where task_id=? and kind='file'", task)
    out = {
        "scenario": key, "take": take, "goal": goal, "task": task, "status": t["status"], "detail": t["status_detail"],
        "error_code": t["error_code"], "result": json.loads(t["result"] or "null"), "elapsed_ms": t["elapsed_ms"],
        "started_at": t["started_at"], "finished_at": t["finished_at"] or t["updated_at"], "asked_at": asked_at,
        "desktop_video": f"{stem}_desktop.mkv", "desktop_start": start, "assistant_frames": frames, "trouble": None,
        "user_clicks": [], "resumed": resumed, "covers": cam.covers, "strangers": cam.strangers, "track": cam.track, "calls": calls, "files": files,
        "events": [e | {"payload": json.loads(e["payload"])} for e in events],
        "tools": sql("select tool,args,status,error_code,result,created_at,updated_at from tool_runs where task_id=? order by created_at", task),
    }  # fmt: skip
    (NOTES / f"{stem}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    for f in files:
        dst = NOTES / "results" / f"{stem}_{f['name']}"
        dst.parent.mkdir(exist_ok=True)
        shutil.copyfile(STUDIO / "workspace" / f["rel_path"], dst)
    bad = sum(c["status"] == "FAILED" for c in calls)
    print(f"  결과: {t['status']} {t['status_detail'] or ''} | {t['elapsed_ms'] / 1000:.0f}초 | 호출 {len(calls)}(실패 {bad}) | 행동 {len(out['tools'])} "
          f"| 비용 {sum(c['actual_micro'] or 0 for c in calls)} | {sorted({c['provider'] for c in calls})} | 모르는 창 {len(cam.strangers)}")  # fmt: skip
    for s in cam.strangers[:6]:
        print("   모르는 창:", s["class"], s["exe"], s["box"])
    print("  답:", ((out["result"] or {}).get("text") or "")[:400], flush=True)
    return out


@only_one()
def main(keys: list[str], released: bool = False) -> None:
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(ROOT / ".browsers")
    from playwright.sync_api import sync_playwright

    prepare()
    RAW.mkdir(exist_ok=True)
    win32.aware_of_dpi()
    log = LOGS / "server.log"
    since = log.stat().st_size if log.exists() else 0
    if FRESH & set(keys):
        put_away()
    before = set(win32.windows())
    server = serve()
    veil = subprocess.Popen([sys.executable, __file__, "--curtain"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        hwnd = int(veil.stdout.readline())
        if not sql("select 1 from memories"):
            for kind, text in MEMORIES:
                call("/api/memories", {"content": text, "type": kind})
            call("/api/settings", {"assistant_name": "CAVLET"}, "PATCH")
        clear_leftovers()
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport=VIEW, device_scale_factor=2, locale="ko-KR", timezone_id="Asia/Seoul")
            may_start(call, released)
            call("/api/settings", {"windows_control": True}, "PATCH")
            for k in keys:
                if call("/api/system/status")["emergency_stop"]:
                    print("비상 정지가 켜져 있어 여기서 멈춥니다.")
                    break
                r = run(k, page, hwnd, before)
                if r["error_code"] in ("USER_INPUT", "USER_BUSY", "EMERGENCY_STOP"):
                    print("사용자가 PC를 쓰고 있어 여기서 멈춥니다.")
                    break
                if r["status"] != "COMPLETED" and k in NEEDED:
                    print(f"{k} 의 파일이 없으면 다음 것을 할 수 없어 멈춥니다.")
                    break
                if r["strangers"]:
                    print("모르는 창이 찍혀 이 녹화는 쓸 수 없습니다. 여기서 멈춥니다.")
                    break
                if k in CLOSES:
                    tidy(since)
                    time.sleep(3)
            browser.close()
        call("/api/settings", {"windows_control": False}, "PATCH")
        time.sleep(1.5)
    finally:
        server.terminate()
        veil.stdin.close()
        tidy(since)
    print("시험 폴더:", sorted(p.name for p in TEST.iterdir()))


if __name__ == "__main__":
    if "--curtain" in sys.argv:
        curtain()
    else:
        main([a for a in sys.argv[1:] if not a.startswith("--")] or list(GOALS), "--release-stop" in sys.argv)
