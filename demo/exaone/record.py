# ruff: noqa: E501, S310, S608 (문구는 한 줄로 둔다. 주소는 이 PC, 표 이름은 상수뿐이다)
"""실제 K-EXAONE 시연을 녹화한다. 사용법: .venv\\Scripts\\python.exe demo\\exaone\\record.py A B C E D

- 녹화 전용 비서를 8322 포트와 별도 폴더(studio/)로 띄운다. 평소 쓰는 비서의 기록은 건드리지 않는다.
- 가상 데스크톱은 네트워크 이름공간만 함께 쓰는 옆 컨테이너(ffmpeg x11grab)가 밖에서 찍는다.
  가상 데스크톱의 이미지와 실행 옵션은 그대로다.
- 비서 화면은 따로 띄운 헤드리스 Chromium 으로 찍는다. 이 PC 의 화면은 찍지 않는다.
- 스크립트는 사용자 역할(요청 입력, 승인 단추)만 맡는다. 가상 데스크톱의 행동은 모두 모델이 정한다.
"""

import base64
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STUDIO, RAW, LOGS = HERE / "studio", HERE / "raw", HERE / "logs"
PORT = 8322
URL = f"http://127.0.0.1:{PORT}"
RECORDER = "personal-agent-recorder:1"
VIEW = {"width": 648, "height": 900}  # 시연 영상 오른쪽 칸의 크기
MODE = os.environ | {
    "DATA_DIR": str(STUDIO / "data"),
    "WORKSPACE_DIR": str(STUDIO / "workspace"),
    "APP_PORT": str(PORT),
    "MODEL_PROVIDER": "exaone",  # Claude 로 넘어갈 길을 막는다
    "ANTHROPIC_API_KEY": "",
    "ALLOW_LIVE_API": "false",
    "ENABLE_COMPUTER_USE": "true",
    "PYTHONUTF8": "1",
}
# 비서의 '기억'에 넣어 두는 것. 없는 기능을 지어내지 않게 하는 사실과 글 길이 취향이고, 조작 방법은 적지 않는다.
MEMORIES = [
    (
        "semantic",
        "CAVLET은 사용자의 PC에서 실행되는 개인 AI 비서이고, 생각하는 데는 인터넷으로 외부 AI 모델(K-EXAONE 등)을 부른다. "
        "실제로 되는 기능은 웹 브라우저로 자료 찾기, 격리된 가상 데스크톱의 프로그램 다루기, 사용자의 취향과 사실 기억하기, "
        "위험한 일은 먼저 승인받기다. 이메일, 일정, 결제 기능은 없다.",
    ),
    ("preference", "문서는 10줄 안팎으로 짧게 쓰는 것을 좋아한다."),
]
GOALS = {
    "A": "메모장을 열고 CAVLET이라는 개인 AI 비서를 소개하는 한국어 문서를 작성한 뒤 CAVLET_소개.txt로 저장해 줘.",
    "B": "계산기를 실행하고 3480 × 26에서 12500을 뺀 다음 8로 나눈 결과를 알려줘.",
    "C": "기존에 작성한 CAVLET 소개 문서를 열고 주요 기능을 3가지 추가한 뒤 저장해 줘.",
    "D": "파일 관리자를 열고 현재 작업 폴더에 있는 텍스트 파일의 이름과 크기를 확인해 줘.",
    "E": "메모장을 열고 우유, 달걀, 대파를 한 줄에 하나씩 적은 장보기 목록을 만들어 장보기_목록.txt로 저장해 줘.",
}
MAY_APPROVE = {"C": "CAVLET_소개.txt", "E": "장보기_목록.txt", "A": "CAVLET_소개.txt"}  # 시연 문서만 허락한다
DONE = {"COMPLETED", "FAILED", "CANCELLED", "WAITING_USER", "PAUSED_POLICY", "PAUSED_BUDGET", "PAUSED_USER"}


def sql(q: str, *a: object) -> list[dict]:
    with sqlite3.connect(f"file:{(STUDIO / 'data/agent.db').as_posix()}?mode=ro", uri=True) as d:
        d.row_factory = sqlite3.Row
        return [dict(r) for r in d.execute(q, a)]


def call(path: str, body: dict | None = None, method: str | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data, {"Content-Type": "application/json", "Origin": URL}, method=method)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def docker(*a: str) -> str:
    return subprocess.run(["docker", *a], capture_output=True, text=True, encoding="utf-8").stdout.strip()


def prepare() -> None:
    """빈 DB 를 만들고, 사용자가 평소 비서에서 이미 확인한 K-EXAONE 이용 조건과 사용량 기록만 옮긴다."""
    if (STUDIO / "data/agent.db").exists():
        return
    (STUDIO / "data").mkdir(parents=True)
    up = "from app.db.migrate import upgrade; upgrade()"
    subprocess.run([sys.executable, "-c", up], cwd=ROOT / "backend", env=MODE, check=True)
    with sqlite3.connect(f"file:{(ROOT / 'data/agent.db').as_posix()}?mode=ro", uri=True) as real:
        cols = [r[1] for r in real.execute("pragma table_info(settings)")]
        row = real.execute(f"select {','.join(cols)} from settings where key='exaone'").fetchone()
    with sqlite3.connect(STUDIO / "data/agent.db") as d:
        d.execute(f"insert or replace into settings({','.join(cols)}) values({','.join('?' * len(cols))})", row)


def serve() -> subprocess.Popen:
    log = open(LOGS / "server.log", "a", encoding="utf-8")
    p = subprocess.Popen([sys.executable, "-m", "app.main"], cwd=ROOT / "backend", env=MODE, stdout=log, stderr=log)
    for _ in range(120):
        time.sleep(0.5)
        try:
            h = call("/health")
            if h["db"] and h["worker"]:
                return p
        except OSError:
            if p.poll() is not None:
                break
    p.terminate()
    raise SystemExit("녹화용 비서를 켜지 못했습니다. logs/server.log 를 확인하세요.")


class Film(threading.Thread):
    """옆 컨테이너로 가상 데스크톱을 찍는다. 미리 만들어 두고 데스크톱이 켜지는 순간 시작해 창이 열리는 것부터 담는다.

    영상은 곧바로 이 PC 의 파일로 흘러나오므로 가상 데스크톱이 지워져도 남는다.
    """

    def __init__(self, task: str, out: Path) -> None:
        super().__init__(daemon=True)
        self.name_, self.out, self.stop = f"rec-{task}", out, False
        grab = (
            "until grep -q @/tmp/.X11-unix/X99 /proc/net/unix; do sleep 0.05; done; "
            "exec ffmpeg -hide_banner -f x11grab -framerate 30 -draw_mouse 1 -video_size 1024x768 -i :99 "
            "-c:v libx264 -preset ultrafast -qp 0 -g 60 -f matroska pipe:1"
        )
        docker(
            *["create", "--name", self.name_, "--network", f"container:pa-desktop-{task}"],
            *"--read-only --cap-drop ALL --security-opt no-new-privileges --user 1000:1000 --cpus 2".split(),
            *["--entrypoint", "sh", RECORDER, "-c", grab],
        )

    def run(self) -> None:
        log = self.out.with_suffix(".log")
        while not self.stop and not (self.out.exists() and self.out.stat().st_size):
            with open(self.out, "wb") as v, open(log, "wb") as e:
                subprocess.run(["docker", "start", "-a", self.name_], stdout=v, stderr=e)
            time.sleep(0.15)

    def finish(self) -> bool:
        self.stop = True
        self.join(15)
        if self.is_alive():
            docker("stop", "-t", "3", self.name_)
            self.join(15)
        docker("rm", "-f", self.name_)
        if not self.out.stat().st_size:  # 가상 데스크톱을 한 번도 쓰지 않은 작업
            self.out.unlink()
        return self.out.exists()


def clock_gap(task: str) -> float:
    """컨테이너 시계에서 이 PC 시계를 뺀 값(초). 영상의 시각과 실행 기록의 시각을 맞춰 보는 데 쓴다."""
    best = (9.0, 0.0)
    for _ in range(3):
        a = time.time()
        r = float(docker("exec", f"pa-desktop-{task}", "date", "+%s.%N") or 0)
        b = time.time()
        best = min(best, (b - a, r - (a + b) / 2))
    return round(best[1], 3)


def run(key: str, page) -> dict:  # noqa: ANN001 playwright Page
    goal = GOALS[key]
    take = len(list(LOGS.glob(f"{key}_take*.json"))) + 1
    stem = f"{key}_take{take}"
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
    cdp.send("Page.startScreencast", {"format": "png", "maxWidth": 4000, "maxHeight": 4000})
    print(f"\n━━ {stem}\n요청: {goal}", flush=True)
    page.wait_for_timeout(800)
    page.get_by_text("일을 직접 적어 맡기기").click()
    page.wait_for_timeout(500)
    page.get_by_label("할 일").press_sequentially(goal, delay=35)
    page.get_by_label("웹 브라우저").uncheck()
    page.get_by_label("가상 데스크톱").check()
    page.wait_for_timeout(900)
    before = {t["id"] for t in sql("select id from tasks")}
    asked_at = time.time()
    page.get_by_role("button", name="시작하기").click()
    task = None
    while not task:
        page.wait_for_timeout(100)
        task = next((t["id"] for t in sql("select id from tasks") if t["id"] not in before), None)
    mkv = RAW / f"{stem}_desktop.mkv"
    box, rec, gaps, trouble, clicks = f"pa-desktop-{task}", Film(task, mkv), [], None, []
    rec.start()
    seen, status = 0, None
    while True:
        page.wait_for_timeout(250)
        if not gaps and mkv.exists() and mkv.stat().st_size:
            gaps.append(clock_gap(task))
        events = sql("select type,payload,created_at from task_events where task_id=? order by id", task)
        for e in events[seen:]:
            p = json.loads(e["payload"])
            say = p.get("text") or p.get("reason") or p.get("detail") or ""
            if e["type"] != "status" or p.get("status") != status:
                print(f"  [{time.time() - asked_at:5.1f}] {e['type']:13} {p.get('code', '')} {say}"[:260], flush=True)
        seen = len(events)
        # E 만: 쓴 글이 화면에 나타난 뒤, 저장하기 전에 편집기를 밖에서 강제로 끈다. 모델에게는 알려 주지 않는다.
        if key == "E" and trouble is None:
            wrote = [
                i for i, e in enumerate(events) if e["type"] == "action" and "우유" in json.loads(e["payload"])["text"]
            ]
            if wrote and any(e["type"] == "screen" for e in events[wrote[0] :]):
                page.wait_for_timeout(500)
                at = time.time()
                r = subprocess.run(["docker", "exec", box, "pkill", "-9", "mousepad"], capture_output=True)
                trouble = {"at": at, "what": "pkill -9 mousepad", "exit": r.returncode}
                print("  ⚡ 시험을 위해 편집기를 강제 종료함, 종료 코드", r.returncode, flush=True)
        status = sql("select status from tasks where id=?", task)[0]["status"]
        if status == "WAITING_APPROVAL":
            a = sql("select id,summary from approvals where task_id=? and status='PENDING'", task)
            if a and a[0]["id"] not in [c["id"] for c in clicks]:
                s = json.loads(a[0]["summary"])
                ok = MAY_APPROVE.get(key, "\0") in str(s.get("target", ""))
                page.wait_for_timeout(2500)  # 승인 칸을 읽을 시간
                page.get_by_role("button", name="승인하기" if ok else "거절하기").click()
                clicks.append({"id": a[0]["id"], "at": time.time(), "target": s.get("target"), "approved": ok})
                print("  승인 요청:", s.get("title"), s.get("target"), "→", "승인" if ok else "거절", flush=True)
        if status in DONE:
            break
    page.wait_for_timeout(4000)
    cdp.send("Page.stopScreencast")
    filmed = rec.finish()
    m = re.search(r"start: ([\d.]+)", mkv.with_suffix(".log").read_text("utf-8", "replace")) if filmed else None
    t = sql("select * from tasks where id=?", task)[0]
    calls = sql(
        "select provider,model,status,billable,reserved_micro,actual_micro,usage,latency_ms,error,created_at,updated_at "
        "from model_calls where task_id=? order by created_at",
        task,
    )
    files = sql("select name,size,sha256,rel_path,meta from artifacts where task_id=? and kind='file'", task)
    out = {
        "scenario": key, "take": take, "goal": goal, "task": task, "status": t["status"], "detail": t["status_detail"],
        "error_code": t["error_code"], "result": json.loads(t["result"] or "null"), "elapsed_ms": t["elapsed_ms"],
        "started_at": t["started_at"], "finished_at": t["finished_at"], "asked_at": asked_at,
        "desktop_video": mkv.name if filmed else None, "desktop_start": float(m[1]) if m else None, "clock_gap": gaps,
        "assistant_frames": frames, "trouble": trouble, "user_clicks": clicks,
        "calls": calls, "files": files,
        "events": [e | {"payload": json.loads(e["payload"])} for e in sql("select type,payload,created_at from task_events where task_id=? order by id", task)],
        "tools": sql("select tool,args,status,side_effect_status,error_code,result,created_at,updated_at from tool_runs where task_id=? order by created_at", task),
    }  # fmt: skip
    (LOGS / f"{stem}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    for f in files:
        dst = LOGS / "results" / f"{stem}_{f['name']}"
        dst.parent.mkdir(exist_ok=True)
        shutil.copyfile(STUDIO / "workspace" / f["rel_path"], dst)
    bad = [c["error"] for c in calls if c["status"] == "FAILED"]
    cost = sum(c["actual_micro"] or 0 for c in calls)
    print(f"  결과: {t['status']} {t['status_detail'] or ''} | {t['elapsed_ms'] / 1000:.0f}초 | 호출 {len(calls)}(실패 {len(bad)}) "
          f"| 행동 {len(out['tools'])} | 비용 {cost} micro-USD | 공급자 {sorted({c['provider'] for c in calls})}")  # fmt: skip
    print("  답:", (out["result"] or {}).get("text"), flush=True)
    for f in files:
        print(f"  ── {f['name']}\n" + (STUDIO / "workspace" / f["rel_path"]).read_text("utf-8"), flush=True)
    return out


def main(keys: list[str]) -> None:
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(ROOT / ".browsers")
    from playwright.sync_api import sync_playwright

    for d in (RAW, LOGS):
        d.mkdir(parents=True, exist_ok=True)
    prepare()
    server = serve()
    try:
        if not sql("select 1 from memories"):
            for kind, text in MEMORIES:
                call("/api/memories", {"content": text, "type": kind})
            call("/api/settings", {"assistant_name": "CAVLET"}, "PATCH")
        for t in sql("select id from tasks where status not in ('COMPLETED','FAILED','CANCELLED')"):
            call(f"/api/tasks/{t['id']}/cancel", {})  # 녹화 도중 멈춘 회차가 이어서 돌지 않게 한다
            print("끝나지 않은 지난 작업을 취소함:", t["id"], flush=True)
        time.sleep(2)
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport=VIEW, device_scale_factor=2, locale="ko-KR", timezone_id="Asia/Seoul")
            for k in keys:
                if run(k, page)["status"] != "COMPLETED" and k == "A":
                    print("A 의 문서가 없으면 C 와 D 를 할 수 없어 멈춥니다.")
                    break
            browser.close()
    finally:
        server.terminate()


if __name__ == "__main__":
    main(sys.argv[1:] or list("ABCED"))
