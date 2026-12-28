"""실제 프로세스를 띄우는 시험. A01 설치 뒤 첫 실행 · A06 재시작 · A07 PC 전용 · A08 유휴 비용 · A16 비상정지."""

import json
import os
import socket
import subprocess
import sys
import time

import httpx2
import pytest

from app.core.config import ROOT, get_config

pytestmark = pytest.mark.browser


def wait(check, seconds=40, every=0.2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if r := check():
            return r
        time.sleep(every)
    raise AssertionError("시간 안에 되지 않았습니다.")


def processes(root):
    """root 아래에서 도는 (pid, 명령) 목록.

    Windows 는 끝난 프로세스의 번호를 다시 쓴다. 부모보다 먼저 생긴 것은 번호만 같은 남의 프로세스이므로 뺀다.
    """
    script = (
        "Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,CommandLine,"
        "@{n='Born';e={[string]$_.CreationDate.Ticks}} | ConvertTo-Json -Compress"
    )
    raw = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, check=True).stdout
    rows = json.loads(raw.decode("utf-8", "replace"))
    born = {r["ProcessId"]: int(r["Born"] or 0) for r in rows}
    found, todo = [], [root] if root in born else []
    while todo:
        parent = todo.pop()
        for r in rows:
            mine = r["ParentProcessId"] == parent and born[r["ProcessId"]] >= born[parent]
            if mine and r["ProcessId"] not in {f[0] for f in found}:
                found.append((r["ProcessId"], r["CommandLine"] or ""))
                todo.append(r["ProcessId"])
    return found


def alive(pid):
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, errors="replace")
    return str(pid) in out.stdout


def kill(pid):
    subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, check=True)


class Server:
    extra: dict[str, str] = {}

    def __init__(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.start()

    def start(self):
        env = {
            **os.environ, "APP_PORT": str(self.port), "MODEL_PROVIDER": "fake", "ALLOW_LIVE_API": "false",
            "ANTHROPIC_API_KEY": "", "EXAONE_API_KEY": "", "PYTHONUTF8": "1", **self.extra,
        }  # fmt: skip
        self.p = subprocess.Popen([sys.executable, "-m", "app.main"], cwd=ROOT / "backend", env=env)
        self.http = httpx2.Client(base_url=f"http://127.0.0.1:{self.port}", timeout=10)
        wait(self.healthy)

    def healthy(self):
        try:
            return self.http.get("/health").status_code == 200
        except httpx2.HTTPError:
            return False

    def worker(self):
        return next(pid for pid, cmd in processes(self.p.pid) if "app.worker" in cmd)

    def task(self, goal, **kw):
        r = self.http.post("/api/tasks", json={"goal": goal, "capabilities": ["web"], **kw})
        assert r.status_code == 202, r.text
        return r.json()["task_id"]

    def get(self, tid):
        return self.http.get(f"/api/tasks/{tid}").json()

    def until(self, tid, *states):
        return wait(lambda: (t := self.get(tid))["status"] in states and t)

    def close(self):
        tree = processes(self.p.pid)
        if self.p.poll() is None:
            kill(self.p.pid)
        self.p.wait()
        return [pid for pid, _ in tree]


@pytest.fixture
def server(site):
    s = Server()
    yield s
    for pid in s.close():
        if alive(pid):
            time.sleep(8)
            if alive(pid):
                kill(pid)


def test_first_run_and_restart_survive(server, site):
    # A01 키 없이 일을 끝낸다
    a = server.task(f"{site.url}/ 영업시간을 확인해 영업시간.md 로 저장")
    t = server.until(a, "COMPLETED", "FAILED")
    assert t["status"] == "COMPLETED", t["status_detail"]
    assert {f["name"] for f in t["files"]} == {"영업시간.md", "결과 보고.md"} and t["cost"]["settled_micro"] == 0

    # A06 하던 중에 일꾼이 죽어도 다시 떠서 이어 간다
    b = server.task(f"{site.url}/books 와 {site.url}/slow 를 확인해 정리.md 로 저장")
    wait(lambda: "/slow" in site.gets)
    old = server.worker()
    kill(old)
    t = server.until(b, "COMPLETED", "FAILED", "WAITING_USER")
    assert t["status"] == "COMPLETED", t["status_detail"]
    assert site.gets.count("/books") == 1 and server.worker() != old  # 끝낸 단계는 되풀이하지 않는다

    # A06 · A17 서버까지 강제로 꺼도 일꾼이 홀로 남지 않고, 다시 켜면 이어 간다
    site.gets.clear()
    c = server.task(f"{site.url}/books 와 {site.url}/slow 를 확인해 정리.md 로 저장")
    wait(lambda: "/slow" in site.gets)
    left = server.close()
    wait(lambda: not any(alive(p) for p in left), 20)
    server.start()
    assert server.until(c, "COMPLETED", "FAILED", "WAITING_USER")["status"] == "COMPLETED"
    assert len(server.http.get("/api/tasks").json()) == 3


def test_local_only_stop_and_idle(server, site):
    # A07 다른 주소로는 연결 자체가 되지 않는다
    for info in socket.getaddrinfo(socket.gethostname(), server.port, socket.AF_INET, socket.SOCK_STREAM):
        if not info[4][0].startswith("127."):
            with socket.socket() as s:
                s.settimeout(1)
                assert s.connect_ex(info[4]) != 0

    # A16 실행 중 비상 정지
    tid = server.task(f"{site.url}/slow 를 확인해 줘")
    wait(lambda: "/slow" in site.gets)
    assert server.http.post("/api/system/emergency-stop", json={}).json()["emergency_stop"]
    t = server.until(tid, "PAUSED_POLICY")
    assert t["error_code"] == "EMERGENCY_STOP"
    seen = len(site.gets)
    server.http.post("/api/system/emergency-stop", json={"active": False})

    # A08 할 일이 없으면 모델을 부르지 않는다
    before = server.http.get("/api/budget").json()
    time.sleep(3)
    after = server.http.get("/api/budget").json()
    assert before == after and after["free_calls"] <= 1 and len(site.gets) == seen

    # 멈춘 작업은 사용자가 누르면 이어진다
    server.http.post(f"/api/tasks/{tid}/resume", json={})
    assert server.until(tid, "COMPLETED", "FAILED")["status"] == "COMPLETED"


def test_login_window_keeps_cookie_and_marks_site(site):
    """창을 닫은 뒤에도 로그인이 남고, 거쳐 간 사이트가 기록된다."""
    import asyncio

    from app.db.session import get_setting, read
    from app.tools import login

    async def go():
        job = asyncio.create_task(login.run(f"{site.url}/", headless=True))
        for _ in range(100):
            await asyncio.sleep(0.1)
            if "/" in site.gets:
                break
        await asyncio.sleep(0.5)
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job

    asyncio.run(go())
    assert "/" in site.gets and login.profile_dir().exists()
    with read() as s:
        assert get_setting(s, "login_sites") == [site.host]
    assert get_config().data_dir in login.profile_dir().parents
