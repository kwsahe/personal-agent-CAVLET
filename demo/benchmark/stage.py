# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""한글과 Excel 비교 시험에서 실제 PC 를 만지는 부분. 시험 사이에 비서의 창을 치우고, 허락받았으면 화면을 녹화한다.

**실제 마우스와 키보드가 움직인다.** run.py 가 --live 와 --allow-mouse 를 함께 받은 때에만 연다. 모의 시험은 이 파일을 열지 않는다.
모델이 일하는 동안 이 파일은 아무것도 누르지 않는다. 창을 닫는 일은 시험이 끝나고 채점까지 적은 뒤에만 한다.
"""

import contextlib
import json
import platform
import subprocess
import sys
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil

ROOT = Path(__file__).resolve().parents[2]
HANCOM = ROOT / "demo/youtube/hancom"
sys.path[:0] = [str(HANCOM), str(ROOT / "demo/windows"), str(ROOT / "backend"), str(ROOT)]
import film as F  # noqa: E402, N812
import shoot  # noqa: E402
import steps  # noqa: E402
from app.host import apps, win32  # noqa: E402
from drive import STOPPED  # noqa: E402

from demo.benchmark import metrics  # noqa: E402
from demo.windows import run as studio  # noqa: E402

Row = dict[str, Any]
RAW = ROOT / "demo/youtube/exaone-vs-claude/raw"
PROGRAMS = {"hancom": ("한글", "hwp.exe"), "excel": ("Excel", "excel.exe")}
# 시험을 시작하기 전에 보는 것. 녹화하지 않으면 녹화에만 필요한 것은 보지 않는다
NEEDED = ("저절로 뜨는 창", "화면 잠금", "화면 크기", "비상 정지 단축키", "전원")
FILMED = ("녹화 도구", "남은 저장 공간")


def is_on(app: str) -> bool:
    return any((p.info["name"] or "").lower() == PROGRAMS[app][1] for p in psutil.process_iter(["name"]))


def installed(app: str) -> tuple[bool, str]:
    """설치된 판. 창을 띄우지 않고 파일만 본다."""
    path = getattr(apps, app)()
    if not path:
        return False, f"설치된 {PROGRAMS[app][0]}을(를) 찾지 못했습니다."
    ask = f"(Get-Item '{path}').VersionInfo.FileVersion"
    said = subprocess.run(["powershell", "-NoProfile", "-Command", ask], capture_output=True, text=True, check=False)
    return True, f"설치됨, {said.stdout.strip()}"


def ready(app: str, film: bool) -> dict[str, tuple[bool, str]]:
    """실제 시험을 시작해도 되는지. 보기만 하고 아무것도 켜거나 움직이지 않는다."""
    rows = {name: (ok, said) for name, ok, said in steps.check()}
    said = "없음" if not is_on(app) else f"{PROGRAMS[app][0]}이(가) 켜져 있습니다. 쓰던 문서를 저장하고 닫아 주세요."
    return {
        "프로그램": installed(app), "켜져 있는 문서": (not is_on(app), said),
        **{n: rows[n] for n in (*NEEDED, "K-EXAONE 키", *(FILMED if film else ()))},
    }  # fmt: skip


def awake(on: bool) -> None:
    """시험하는 동안 화면이 저절로 꺼져 잠기지 않게 한다. 동영상을 볼 때와 같다. PC 의 설정은 바꾸지 않고, 이 도구가 끝나면 풀린다."""
    win32.kernel32.SetThreadExecutionState(0x80000003 if on else 0x80000000)  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED


def _is_hand(p: Any) -> bool:
    """마우스와 키보드를 다루는 제어 프로세스인지. 보는 사이에 끝난 프로세스는 아니다."""
    try:
        return "app.host" in " ".join(p.cmdline())
    except psutil.Error:
        return False


class Scene:
    """시험 하나. 끝나면 run.py 가 성적을 row 에 넣는다."""

    row: Row | None = None


class Stage:
    def __init__(self, bot: Any, a: Any) -> None:
        self.bot, self.log = bot, a.logs / "server.log"
        self.app = a.suite.APP
        self.name = PROGRAMS[self.app][0]
        self.raw = RAW / a.logs.name if a.film else None
        self.a, self.veil, self.curtain, self.before = a, None, 0, set[int]()
        self.since = self.log.stat().st_size

    def __enter__(self) -> "Stage":
        rows = ready(self.app, bool(self.raw))
        if bad := [f"- {n}: {said}" for n, (ok, said) in rows.items() if not ok]:
            raise SystemExit("준비가 되지 않아 시작하지 않습니다.\n" + "\n".join(bad))
        win32.aware_of_dpi()
        awake(True)
        dpi = win32.user32.GetDpiForSystem()
        self.a.setup = {
            self.name: rows["프로그램"][1], "화면": rows["화면 크기"][1].split(" ")[0], "배율": f"{round(dpi / 96 * 100)}%",
            "Windows": platform.version(), "녹화": bool(self.raw),
        }  # fmt: skip
        if self.raw:
            self.raw.mkdir(parents=True, exist_ok=True)
            shoot.frame(self.app)
            self.before = set(win32.windows())
            self.veil = subprocess.Popen([sys.executable, F.__file__, "--curtain"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            self.curtain = int(self.veil.stdout.readline())
        return self

    def __exit__(self, *_: object) -> None:
        awake(False)
        if self.veil:
            self.veil.stdin.close()

    def still(self) -> None:
        """시험마다 같은 자리에서 시작하는지. 남아 있으면 앞의 문서가 보인다."""
        if steps.locked():
            raise SystemExit("화면이 잠겨 있어 시작하지 않습니다. 잠금을 풀고 같은 명령을 다시 쳐 주세요.")
        for _ in range(30):
            if not is_on(self.app):
                return
            time.sleep(0.5)
        raise SystemExit(f"{self.name}이(가) 켜져 있어 시작하지 않습니다. 쓰던 문서를 저장하고 닫은 뒤 같은 명령을 다시 쳐 주세요.")

    @contextlib.contextmanager
    def scene(self, cid: str, model: str, take: int, goal: str) -> Iterator[Scene]:
        self.still()
        scene = Scene()
        if not self.raw:
            yield scene
            return
        stem = f"film_{cid}_{model}_take{take}_{datetime.now():%m%d%H%M%S}"
        cam = shoot.Camera(self.curtain, self.before)
        F.settle(cam)
        cam.start()
        film = F.Film(self.raw / f"{stem}_desktop.mkv")
        time.sleep(1.2)
        start, trouble = None, None
        try:
            yield scene
            time.sleep(3)
        finally:
            cam.on = False
            try:  # 녹화가 끊겨도 돈을 들인 시험의 성적은 남아야 한다
                start = film.finish()
            except (OSError, TypeError, subprocess.SubprocessError) as e:
                trouble = {"at": time.time(), "why": f"녹화가 끊김: {type(e).__name__}"}
        if scene.row:
            self.note(stem, scene.row, goal, cam, start, trouble)

    def note(self, stem: str, row: Row, goal: str, cam: Any, start: float | None, trouble: Row | None) -> None:
        """편집 도구가 읽는 기록. demo/windows/film.py 가 남기는 것과 같은 모양이다. 비서의 화면은 찍지 않는다."""
        ask = lambda q: self.bot.sql(q, row["task"])  # noqa: E731
        t = ask("select * from tasks where id=?")[0]
        out = {
            "scenario": row["case"], "take": row["take"], "model": row["model"], "goal": goal, "task": row["task"], "status": t["status"],
            "detail": t["status_detail"], "error_code": t["error_code"], "result": t["result"], "elapsed_ms": t["elapsed_ms"],
            "started_at": t["started_at"], "finished_at": t["finished_at"] or t["updated_at"], "asked_at": metrics.when(t["created_at"]),
            "desktop_video": f"{stem}_desktop.mkv", "size": list(F.AREA), "desktop_start": start, "assistant_frames": [], "trouble": trouble, "user_clicks": [],
            "resumed": [], "covers": cam.covers, "strangers": cam.strangers, "track": cam.track,
            "calls": ask("select provider,model,status,billable,reserved_micro,actual_micro,usage,latency_ms,error,created_at,updated_at from model_calls where task_id=? order by created_at"),
            "files": ask("select name,size,sha256,meta from artifacts where task_id=? and kind='file'"),
            "events": ask("select type,payload,created_at from task_events where task_id=? order by id"),
            "tools": ask("select tool,args,status,error_code,result,created_at,updated_at from tool_runs where task_id=? order by created_at"),
        }  # fmt: skip
        (self.raw / f"{stem}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
        for s in cam.strangers[:6]:
            print("    모르는 창이 찍혀 영상에는 쓰지 않습니다:", s["class"], s["exe"])

    def put_away(self, docs: list[str]) -> None:
        """문서 창을 닫는다. 닫지 못했거나 그동안 비상 정지를 눌렀으면 다음 시험을 시작하지 않는다."""
        try:
            code = subprocess.run([sys.executable, str(HANCOM / "drive.py"), "--put-away", *docs], timeout=100, check=False).returncode
        except subprocess.TimeoutExpired:
            code = 1
        if code == STOPPED:  # 뒷정리는 시연용 DB 를 쓴다. 지금 도는 비서에도 알려야 멈춘다
            self.bot.call("/api/system/emergency-stop", {"active": True})
            raise SystemExit("창을 치우는 동안 비상 정지를 눌러 멈춥니다. 마친 시험은 남아 있습니다. 이어 하려면 까닭을 확인하고 -ReleaseStop(도구를 직접 켰으면 --release-stop)을 붙여 같은 명령을 다시 쳐 주세요.")
        if code:
            raise SystemExit(f"{self.name} 창을 치우지 못해 멈춥니다. 마친 시험은 남아 있습니다. {self.name}을(를) 닫은 뒤 같은 명령을 다시 쳐 주세요.")

    def clear(self) -> None:
        """비서가 연 창을 닫고 다음 시험을 기다린다. 문서는 저장하지 않고 닫는다. 그 안의 글은 비서가 쓴 것뿐이고 저장한 파일은 이미 채점했다."""
        hand = [p for p in psutil.Process(self.bot.pid).children(recursive=True) if _is_hand(p)]
        self.bot.call("/api/settings", {"windows_control": False}, "PATCH")
        _, left = psutil.wait_procs(hand, timeout=20)  # 비상 정지 단축키를 놓아야 뒷정리하는 쪽이 받는다
        if left:
            raise SystemExit("제어 프로세스가 끝나지 않아 멈춥니다. 비서를 껐다 켠 뒤 같은 명령을 다시 쳐 주세요.")
        ours = studio.opened(self.since, self.log)
        for h, app in ours:
            if app not in apps.PAPERS and not (app == "editor" and win32.title(h).startswith("*")):
                win32.ask_close(h)
        if docs := [f"{h}={app}" for h, app in ours if app in apps.PAPERS]:
            self.put_away(docs)
        self.since = self.log.stat().st_size
        if not self.bot.call("/api/system/status")["emergency_stop"]:
            self.bot.call("/api/settings", {"windows_control": True}, "PATCH")


if __name__ == "__main__":  # 준비 상태만 보인다: stage.py excel [--film]
    now = ready(sys.argv[1], "--film" in sys.argv)
    for name, (fine, about) in now.items():
        print("○" if fine else "✕", name, "-", about)
    sys.exit(0 if all(fine for fine, _ in now.values()) else 1)
