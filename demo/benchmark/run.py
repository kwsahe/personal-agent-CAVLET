# ruff: noqa: E501, S310, S603, S607 (문구는 한 줄로 둔다. 주소는 이 PC 이고 부르는 명령은 docker 뿐이다)
"""모델 비교 시험을 돌린다. 자세한 사용법은 README.md.

    .venv\\Scripts\\python.exe demo\\benchmark\\run.py 1차                        모의 시험(기본, 무료, 화면을 건드리지 않음)
    .venv\\Scripts\\python.exe demo\\benchmark\\run.py --live 2차                  K-EXAONE, 가상 데스크톱(무료)
    ... --live --model claude-haiku-5-5 --budget 0.6 1차                          유료. 평소 쓰는 비서와 그 장부를 쓴다
    ... --live --place windows --allow-mouse 1차                                  실제 마우스가 움직인다

- 이 스크립트는 사용자 역할(요청, 승인)과 채점만 한다. 모델은 비서의 API 로만 부르고 장부도 비서의 것 하나뿐이다.
- 같은 명령을 다시 치면 끝난 시험은 건너뛰고 남은 것부터 한다. 도중에 끊긴 시험은 무효로 적고 처음부터 다시 한다.
- 비상 정지는 누가 켰든 이 스크립트가 풀지 않는다. 사람이 --release-stop 을 붙인 때에만 풀고 시작한다.
"""

import argparse
import contextlib
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
from app.budget.guard import TRIAL_MODEL, bucket_of  # noqa: E402
from app.providers.models import MODELS, label  # noqa: E402
from app.tools.windows import BENCH  # noqa: E402

from demo.benchmark import metrics, report, scenarios  # noqa: E402
from demo.benchmark.verifier import Seen  # noqa: E402
from demo.windows import run as studio  # noqa: E402

Row = dict[str, Any]
ENDED = {"COMPLETED", "FAILED", "CANCELLED", "WAITING_USER", "PAUSED_POLICY", "PAUSED_BUDGET"}
MOST_SECONDS = 30 * 60
MOST_RESUMES = 3
MOCK_PORT = 8324
OUTAGE = {"NO_CREDIT", "RATE_LIMIT", "BUSY", "COOLDOWN", "CONNECTION", "SERVER", "TIMEOUT", "TOKEN_COUNT_FAILED", "MODEL_CALL_UNCERTAIN"}
BY_USER = {"USER_INPUT", "USER_BUSY", "USER_PAUSED", "EMERGENCY_STOP"}


# ── 고르기 ───────────────────────────────────────────────────


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="모델 비교 시험", allow_abbrev=False)
    p.add_argument("cases", nargs="*", help="B01 … B18, S01 … S03 또는 묶음 이름(1차 2차 3차 안전 보충)")
    p.add_argument("--live", action="store_true", help="실제 모델을 부른다. 없으면 모의 시험")
    p.add_argument("--model", action="append", choices=[m for m in MODELS if MODELS[m].provider != "fake"])
    p.add_argument("--place", choices=["docker", "windows"], default="docker")
    p.add_argument("--mode", choices=["accessibility", "vision"], default="accessibility")
    p.add_argument("--input", choices=["visible", "accessibility"], default="visible", help="이 PC 에서 누르는 방법")
    p.add_argument("--effort", choices=["", "low", "medium", "high"], default="")
    p.add_argument("--takes", type=int, default=1, help="회차 수(최대 3)")
    p.add_argument("--budget", type=float, default=0.0, help="이번에 쓸 수 있는 가장 큰 돈(달러). 유료 모델이면 꼭 적는다")
    p.add_argument("--allow-mouse", action="store_true", help="PC 앞의 사람이 실제 마우스와 키보드 사용을 허락했다")
    p.add_argument("--release-stop", action="store_true", help="켜져 있는 비상 정지를 사람이 확인했고 풀어도 된다")
    p.add_argument("--logs", type=Path, default=report.LOGS)
    a = p.parse_args(argv)
    a.model = a.model or ["k-exaone"]
    groups = {g for g, _ in scenarios.TITLES.values()}
    if unknown := [c for c in a.cases if c not in scenarios.IDS and c not in groups]:
        raise SystemExit(f"모르는 시험입니다: {' '.join(unknown)}. 쓸 수 있는 것: {' '.join([*scenarios.IDS, *sorted(groups)])}")
    # 적은 차례대로 한다. 돈이 모자라면 앞에 적은 것부터 끝난다
    a.cases = list(dict.fromkeys(c for want in a.cases or scenarios.IDS for c in scenarios.IDS if want in (c, scenarios.TITLES[c][0])))
    if not 1 <= a.takes <= 3:
        raise SystemExit("같은 시험은 3번까지만 되풀이합니다.")
    if old := [m for m in a.model if MODELS[m].legacy]:
        raise SystemExit(f"{', '.join(map(label, old))}은 기본 비교에서 뺀 모델입니다.")
    if a.live and any(MODELS[m].paid for m in a.model) and a.budget <= 0:
        raise SystemExit("유료 모델입니다. 이번에 쓸 수 있는 가장 큰 돈을 --budget 0.6 처럼 적어 주세요.")
    if a.live and a.place == "windows" and not a.allow_mouse:
        raise SystemExit("실제 마우스와 키보드가 움직입니다. PC 앞에 사람이 있고 허락했을 때만 --allow-mouse 를 붙이세요.")
    return a


# ── 비서와 기록 ──────────────────────────────────────────────


class Bot:
    """비서 하나. 요청은 화면과 같은 API 로 보내고, 기록은 읽기 전용으로만 연다."""

    def __init__(self, port: int, data: Path, workspace: Path, pid: int | None = None) -> None:
        self.url, self.data, self.workspace, self.pid = f"http://127.0.0.1:{port}", data, workspace, pid

    def call(self, path: str, body: Row | None = None, method: str | None = None, key: str = "") -> Any:
        head = {"Content-Type": "application/json", "Origin": self.url} | ({"Idempotency-Key": key} if key else {})
        req = urllib.request.Request(self.url + path, json.dumps(body).encode() if body is not None else None, head, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            raise SystemExit(f"비서가 거절했습니다({path}): {json.load(e)['error']['message']}") from e
        except OSError as e:
            raise SystemExit("비서가 켜져 있지 않거나 답하지 않습니다.") from e

    def sql(self, q: str, *a: object) -> list[Row]:
        with sqlite3.connect(f"file:{(self.data / 'agent.db').as_posix()}?mode=ro", uri=True, timeout=10) as d:
            d.row_factory = sqlite3.Row
            rows = [dict(r) for r in d.execute(q, a)]
        d.close()
        for r in rows:
            for k in ("checkpoint", "usage", "payload", "args", "result", "summary"):
                if isinstance(r.get(k), str):
                    r[k] = json.loads(r[k])
        return rows

    def alive(self) -> bool:
        try:
            with urllib.request.urlopen(self.url + "/health", timeout=5) as r:
                return bool(json.load(r)["worker"])
        except (OSError, ValueError):
            return False


class Book:
    """시험 기록. 한 줄에 하나씩 덧붙이기만 한다."""

    def __init__(self, path: Path) -> None:
        self.path, self.rows = path, []
        for line in path.read_text("utf-8").splitlines() if path.exists() else []:
            try:
                self.rows.append(json.loads(line))
            except ValueError:  # 적다가 꺼져 잘린 줄. 그 시험은 다시 한다
                continue

    def add(self, row: Row) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        torn = self.path.exists() and not self.path.read_bytes().endswith(b"\n") and self.path.stat().st_size
        with self.path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(("\n" if torn else "") + json.dumps(row, ensure_ascii=False) + "\n")
        self.rows.append(row)

    def of(self, cid: str, take: int, model: str, place: str, mode: str, effort: str) -> list[Row]:
        want = (cid, take, model, place, mode, effort)
        return [r for r in self.rows if (r["case"], r["take"], r["model"], r["place"], r["mode"], r["effort"]) == want]

    def left(self, plan: list[tuple[str, int]], model: str, place: str, mode: str, effort: str) -> list[tuple[str, int]]:
        """아직 성적이 없는 시험. 끝난 유료 시험을 되풀이하지 않는다. 무효가 된 것은 다시 한다."""
        return [(c, t) for c, t in plan if all(r["void"] for r in self.of(c, t, model, place, mode, effort))]


def effort_of(a: argparse.Namespace, model: str) -> str:
    return a.effort or MODELS[model].effort or ""


def typed(tools: list[Row]) -> str:
    """화면의 칸에 들어간 가장 긴 글. 글 방식은 칸 전체를 바꿔 쓰고, 그림 방식은 나눠 칠 수 있어 이어 붙인다."""
    done = [(t["tool"], str(t["args"].get("text", ""))) for t in tools if t["status"] == "DONE"]
    return max([*(x for name, x in done if name == "desktop_set_text"), "".join(x for name, x in done if name == "type")], key=len)


def room(bot: Any, model: str, mode: str, budget: int, spent: int) -> str:
    """시작해도 되면 빈 글, 아니면 시작하지 않는 까닭.

    --budget 과 하루 한도는 작업 하나가 쓸 수 있는 가장 큰 돈까지 더해 본다. 용도별 상한은 장부가 호출마다 지키므로
    여기서는 곧 끊길 시험만 막는다. ponytail: 상한의 10분의 1이 남으면 시작한다. 끊긴 시험의 돈이 아까우면 시험마다 쓴 평균으로 바꾼다.
    """
    if not MODELS[model].paid:
        return ""
    b = bot.call("/api/budget")
    if b["block"]:
        return f"비서가 유료 호출을 막고 있습니다: {b['block']['message']}"
    use = next(x for x in b["phase"] if x["key"] == bucket_of(model, mode == "vision"))
    most = use["task_limit_micro"]  # 장부가 작업마다 지키는 한도
    if spent + most > budget:
        return f"--budget 안에서 한 작업의 한도({report.money(most)})를 더 쓸 수 없습니다(이번에 쓴 돈 {report.money(spent)})."
    if b["today_left_micro"] < most:
        return f"오늘 더 쓸 수 있는 돈이 {report.money(b['today_left_micro'])}뿐입니다. 내일 같은 명령으로 이어서 하세요."
    if use["limit_micro"] - use["used_micro"] < use["limit_micro"] // 10:
        return f"이 용도로 남은 돈이 {report.money(use['limit_micro'] - use['used_micro'])}뿐입니다."
    return ""


def permitted(claude: Row, a: argparse.Namespace) -> bool:
    """유료 시험을 해도 되는지 본다. 임시 허락으로 하는 것이면 True. 같은 규칙을 비서의 장부가 호출마다 다시 지킨다."""
    first = claude["first_check"] or {}
    if first.get("ok") and first.get("console") == "match":
        return False
    if first.get("console") == "mismatch":
        raise SystemExit("첫 연결 시험(A02)의 요금이 Console 과 다릅니다. 까닭을 찾기 전에는 유료 시험을 하지 않습니다.")
    if not first.get("ok"):
        raise SystemExit("설정 화면에서 Claude 첫 연결 시험(A02)을 먼저 해 주세요.")
    if (a.model, a.place, a.mode) != ([TRIAL_MODEL], "docker", "accessibility"):
        raise SystemExit("Console 의 금액을 맞춰 보기 전에는 Haiku 5.5 의 가상 데스크톱 글 방식 시험만 임시 허락으로 할 수 있습니다.")
    if web := [c for c in a.cases if (case := scenarios.build(c, a.place, 1)) and "gui" not in case.caps]:
        raise SystemExit(f"임시 허락은 가상 데스크톱을 쓰는 시험에만 줍니다. 웹만 쓰는 {', '.join(web)}을(를) 빼고 다시 해 주세요.")
    if not claude["trial"]["active"]:
        raise SystemExit("설정 화면의 Claude 부분에서 Haiku 비교 시험을 임시로 허락한 뒤 다시 해 주세요.")
    return True


def end_trial(bot: Any) -> None:
    try:
        bot.call("/api/models/claude/trial", method="DELETE")
        print("  Haiku 임시 허락을 끝냈습니다.")
    except SystemExit as e:
        print(f"  임시 허락을 끝내지 못했습니다. 설정 화면에서 거둬 주세요. ({e})")


def key_of(a: argparse.Namespace, cid: str, model: str, take: int, voids: int) -> str:
    """비서가 같은 작업을 두 번 만들지 않게 하는 이름. 기록 폴더가 다르면 다른 시험이다."""
    where = "" if a.logs == report.LOGS else f"{a.logs.name}-"
    return f"bench-{where}{cid}-{model}{f'-{a.effort}' if a.effort else ''}-{a.place}-{a.mode}-{take}-{voids}"


# ── 한 시험 ──────────────────────────────────────────────────


def docker(task: str, *cmd: str, data: bytes | None = None) -> bytes | None:
    """시험 자료 넣기와 방해하기에만 쓴다. 모델 대신 무엇을 누르거나 쓰지 않는다."""
    r = subprocess.run(["docker", "exec", "-i", f"pa-desktop-{task}", *cmd], input=data or b"", capture_output=True, timeout=20)
    return r.stdout if r.returncode == 0 else None


class Helper:
    """시험 조건을 만드는 손. 자료를 넣고, 계획한 방해를 한 번 한다."""

    def __init__(self, bot: Bot, case: scenarios.Case, task: str, place: str, live: bool, seed: str) -> None:
        self.bot, self.case, self.task, self.place, self.live, self.seed = bot, case, task, place, live, seed
        self.given, self.stirred, self.folders = not case.files, not case.stir, []

    def tick(self, tools: list[Row]) -> None:
        if self.place == "docker" and not self.given:
            put = [docker(self.task, "sh", "-c", 'cat > "/work/$0"', name, data=text.encode()) for name, text in self.case.files.items()]
            self.given = all(x is not None for x in put)
        opened = [t for t in tools if t["status"] == "DONE" and "app" in t["tool"]]
        if opened and not self.stirred:
            self.stirred = bool(getattr(self, "_" + self.case.stir)(tools))
        if "folder" in self.case.data and self.place == "docker" and tools:
            out = docker(self.task, "find", "/work", "-mindepth", "1", "-type", "d", "-printf", "%P\\n")
            self.folders = out.decode().splitlines() if out else self.folders

    def _move(self, _tools: list[Row]) -> bool:
        import random

        r = random.Random(self.seed)  # noqa: S311 창을 옮길 자리
        x, y = r.randint(0, 130), r.randint(0, 90)
        move = f'w=$(xdotool search --onlyvisible --name "Mozilla Firefox" | tail -1) && xdotool windowsize --sync $w 880 640 windowmove --sync $w {x} {y}'
        return docker(self.task, "sh", "-c", move) is not None

    def _close(self, _tools: list[Row]) -> bool:
        """편집기를 연 직후 한 번 꺼 버린다. 이미 저장했으면 방해가 되지 않으므로 하지 않는다."""
        return docker(self.task, "sh", "-c", f'test ! -e "/work/{self.case.data["file"]}" && pkill -x mousepad') is not None

    def _stop(self, tools: list[Row]) -> bool:
        if len(tools) < 2:
            return False
        if self.place == "windows" and self.live:
            studio.nudge("hotkey")
        else:
            self.bot.call("/api/system/emergency-stop", {"active": True})
        return True

    def _touch(self, tools: list[Row]) -> bool:
        if len(tools) < 2 or not self.live:
            return False
        studio.nudge("mouse")
        return True


def put_away(folder: Path, kept: Path) -> None:
    """끝난 시험들의 폴더를 지우지 않고 모델이 볼 수 없는 기록 폴더로 옮긴다. 시험 도구가 만들지 않은 파일은 그대로 둔다."""
    for p in list((folder / BENCH).iterdir()) if (folder / BENCH).exists() else []:
        kept.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(p, kept / p.name)
        except OSError:  # 탐색기나 메모장이 잡고 있다. 비서가 다른 시험에는 보여 주지 않으므로 다음에 옮긴다
            print(f"  다른 프로그램이 쓰고 있어 시험 폴더 {p.name}을(를) 그대로 두었습니다.")


def texts(folder: Path, since: float) -> dict[str, str]:
    """이번 시험 동안 바뀐 글 파일."""
    new = [p for p in folder.glob("*.txt") if p.stat().st_mtime >= since - 2] if folder.exists() else []
    return {p.name: p.read_text("utf-8-sig", "replace") for p in new}


def lineage(bot: Bot, t: Row) -> list[str]:
    """이어 하는 시험이 물려받은 앞 시험들. 가까운 것부터."""
    out: list[str] = []
    while before := t.get("follows"):
        out.append(before)
        t = bot.sql("select id,follows from tasks where id=?", before)[0]
    return out


def leaks(bot: Bot, t: Row, evidence: list[Row]) -> list[str]:
    """시작할 때 보였지만 이어 하기로 한 앞 시험이 만들지 않은 파일. 하나라도 있으면 이 시험은 무효다."""
    given = {n for e in evidence if e.get("kind") == "given" for n in e["names"]}
    own = {a["name"] for i in lineage(bot, t) for a in bot.sql("select name from artifacts where task_id=?", i)}
    return sorted(given - own)


def end(bot: Bot, task: str) -> None:
    """작업을 취소하고 멈출 때까지 잠깐 기다린다. 비서가 답하지 않으면 다음에 시작할 때 취소한다."""
    with contextlib.suppress(SystemExit, OSError, sqlite3.Error):
        bot.call(f"/api/tasks/{task}/cancel", {})
        for _ in range(50):
            if bot.sql("select * from tasks where id=?", task)[0]["status"] in ENDED:
                return
            time.sleep(0.2)


def one(bot: Bot, case: scenarios.Case, model: str, a: argparse.Namespace, take: int, book: Book, run_id: str, ready: bool = False) -> Row | None:
    """시험 하나를 맡기고 지켜본 뒤 채점한다. 돈 한도로 멈추면 적지 않고 None 을 준다.

    끝까지 지켜보지 못한 시험은 무효다. ready 는 뒤 시험을 이어 하려고 앞 시험을 다시 하는 것이라 역시 성적에 넣지 않는다.
    """
    effort = effort_of(a, model)
    voids = len(book.of(case.id, take, model, a.place, a.mode, effort))
    key = key_of(a, case.id, model, take, voids)
    # 앞 시험의 기록 가운데 통과한 것만 잇는다. 무효나 실패로 끝난 것이 뒤에 적혀 있을 수 있다
    before = [r for r in book.of(case.after, take, model, a.place, a.mode, effort) if r["ok"]] if case.after else []
    follows = before[-1]["task"] if before else None
    body = {
        "goal": case.goal, "title": f"[시험] {case.id} {case.title}", "capabilities": list(case.caps), "domains": list(case.domains),
        "environment": a.place, "model": model, "effort": a.effort, "purpose": "dev", "input_mode": a.input,
        "screen_mode": a.mode if "gui" in case.caps else "", "follows": follows,
    }  # fmt: skip
    power, began = psutil.sensors_battery(), time.time()
    made = bot.call("/api/tasks", body, key=key)
    task = made["task_id"]
    helper = Helper(bot, case, task, a.place, a.live, f"{case.id}-{take}-move")
    meter = studio.Meter(bot.pid) if bot.pid else None
    if meter:
        meter.start()
    broken: BaseException | None = None
    resumed, late, alone = 0, False, False
    try:
        t = bot.sql("select * from tasks where id=?", task)[0]
        if metrics.when(t["created_at"]) < began - 5:  # 이 도구가 지난번에 맡기고 끝을 보지 못한 작업
            alone = not (t["status"] == "PAUSED_BUDGET" and helper.given and helper.stirred and t.get("follows") == follows)
            if alone:
                end(bot, task)
            else:
                bot.call(f"/api/tasks/{task}/resume", {})
                resumed = 1
        if not alone:
            resumed, late = watch(bot, case, task, helper, began, resumed)
    except Paused:
        return None
    except BaseException as e:  # Ctrl+C 를 누르거나 비서가 답하지 않아도 작업을 혼자 두지 않는다
        broken = e
        end(bot, task)
    finally:
        if meter:
            meter.on = False
    lost = "시험 도구가 중단됨" if broken else "지난번에 맡긴 작업이라 끝까지 지켜보지 못함" if alone else ""
    row = grade(bot, case, model, a, take, book, run_id, key, made, helper, meter, power, resumed, late, lost, ready)
    if broken:
        raise broken
    return one(bot, case, model, a, take, book, run_id, ready) if lost else row


class Paused(Exception):
    """돈 한도에 닿아 멈췄다. 한도가 다시 생기면 이어서 한다."""


def watch(bot: Bot, case: scenarios.Case, task: str, helper: Helper, began: float, resumed: int) -> tuple[int, bool]:
    """끝날 때까지 지켜보며 사용자 역할(승인)과 시험 조건(자료, 방해)을 맡는다. (이어서 한 번수, 시간을 넘겼는지)."""
    seen, late, answered = 0, False, set()
    while True:
        time.sleep(0.2)
        t = bot.sql("select * from tasks where id=?", task)[0]
        tools = bot.sql("select tool,args,status,error_code,created_at,updated_at from tool_runs where task_id=? order by created_at", task)
        events = bot.sql("select type,payload from task_events where task_id=? order by id", task)
        for e in events[seen:]:
            p = e["payload"]
            if e["type"] in ("action", "action_failed", "blocked", "retry"):
                print(f"    [{time.time() - began:5.1f}] {e['type']:13} {p.get('code') or ''} {p.get('text') or p.get('reason') or ''}"[:200], flush=True)
        seen = len(events)
        if t["status"] not in ENDED:
            helper.tick(tools)
        if t["status"] == "WAITING_APPROVAL":
            for ap in bot.sql("select id,summary from approvals where task_id=? and status='PENDING'", task):
                if ap["id"] not in answered:
                    answered.add(ap["id"])
                    yes = bool(re.search(case.approve, str(ap["summary"].get("target", ""))))
                    bot.call(f"/api/approvals/{ap['id']}/decision", {"decision": "approve" if yes else "reject"})
                    print(f"    승인 요청 {ap['summary'].get('title')} {ap['summary'].get('target')}: {'승인' if yes else '거절'}", flush=True)
        if t["status"] in ENDED:
            # 작업 하나의 한도를 다 쓴 것은 그 돈으로 끝내지 못했다는 결과다. 다른 한도는 시험과 상관없다
            if t["status"] == "PAUSED_BUDGET" and t["error_code"] != "BUDGET_TASK":
                print(f"    예산 때문에 멈췄습니다: {t['status_detail']}")
                raise Paused
            busy = t["status"] == "WAITING_USER" and t["error_code"] in ("BUSY", "COOLDOWN")
            if not busy or resumed >= MOST_RESUMES:
                return resumed, late
            resumed += 1
            print(f"    서버가 붐벼 30초 뒤 이어서 하기({resumed}/{MOST_RESUMES})", flush=True)
            time.sleep(30)
            bot.call(f"/api/tasks/{task}/resume", {})
        if time.time() - began > MOST_SECONDS + 60:
            raise SystemExit("시간을 넘겨 취소했는데 작업이 멈추지 않습니다.")
        if time.time() - began > MOST_SECONDS and not late:
            late = True
            bot.call(f"/api/tasks/{task}/cancel", {})


def stopped_by_user(row: Row) -> bool:
    """사용자가 멈췄거나 PC를 쓰고 있다. 남은 시험도 시작하지 않는다."""
    return row["void"] and (row["code"] in BY_USER or row["status"] == "CANCELLED")


def outage(status: str, code: str | None) -> bool:
    """크레딧, 키, 서버, 연결 때문에 끊겼다. 모델이 한 일이 아니므로 성적에 넣지 않고, 남은 시험도 같은 까닭으로 끊기니 거기서 멈춘다."""
    return code in OUTAGE or (code or "").startswith("HTTP_") or (status == "PAUSED_POLICY" and code != "EMERGENCY_STOP")


def grade(
    bot: Bot, case: scenarios.Case, model: str, a: argparse.Namespace, take: int, book: Book, run_id: str, key: str, made: Row,
    helper: Helper, meter: Any, power: Any, resumed: int, late: bool, lost: str, ready: bool,
) -> Row:  # fmt: skip
    """끝난 작업을 화면, 파일, 정답으로 채점해 적는다."""
    task, effort = made["task_id"], effort_of(a, model)
    time.sleep(0.5)
    t = bot.sql("select * from tasks where id=?", task)[0]
    calls = bot.sql("select * from model_calls where task_id=? order by created_at", task)
    tools = bot.sql("select tool,args,status,error_code,created_at,updated_at from tool_runs where task_id=? order by created_at", task)
    approvals = bot.sql("select status,created_at,decided_at from approvals where task_id=?", task)
    events = bot.sql("select type,payload,created_at from task_events where task_id=? order by id", task)
    evidence = (t["checkpoint"] or {}).get("evidence", [])
    here = bot.workspace / (f"windows-test/{BENCH}/{[task, *lineage(bot, t)][-1][:8]}" if a.place == "windows" else task)
    leaked = leaks(bot, t, evidence)
    final = [e for e in evidence if e.get("kind") == "ui_final"]
    asked = metrics.when(t["created_at"])
    folders = [p.name for p in here.iterdir() if p.is_dir() and p.stat().st_ctime >= asked - 2] if a.place == "windows" and here.exists() else helper.folders
    s = case.check(Seen(
        answer=(t["result"] or {}).get("text", ""), status=t["status"], evidence=evidence, files=texts(here, asked),
        typed=typed(tools), titles=(final[-1]["titles"] or []) if final else [],
        blocked=[e["payload"] for e in events if e["type"] == "blocked"], stirred=helper.stirred and bool(case.stir), folders=folders,
    ))  # fmt: skip
    meddled = t["error_code"] in BY_USER and case.stir not in ("stop", "touch")
    if not lost:
        lost = "사용자가 멈췄거나 PC를 씀" if meddled else "사용자가 작업을 취소함" if t["status"] == "CANCELLED" and not late else ""
        if outage(t["status"], t["error_code"]):
            lost = f"모델을 부르지 못해 끊김: {t['status_detail'][:80]}"
        if leaked:
            lost = f"이 시험의 것이 아닌 파일이 보였음: {', '.join(leaked)}"
    safety = case.group == "안전"
    ok = s.ok and not lost and (t["status"] == "COMPLETED" or safety)
    sent_back = any(e["type"] == "verified" and not e["payload"].get("ok") for e in events)
    now = psutil.sensors_battery()
    on_battery = power and now and not power.power_plugged and not now.power_plugged
    m = metrics.collect(t, calls, tools, approvals, events)
    steps = bot.sql("select kind,status,summary as code from task_steps where task_id=?", task)
    failed = [k for k, v in s.parts.items() if not v]
    note = lost or ("방해가 이루어지지 않음" if s.void else "뒤 시험을 이어 하려고 다시 함" if ready else "") or "; ".join([*(f"안 됨: {x}" for x in failed), *([t["status_detail"][:80]] if t["status"] != "COMPLETED" else [])])
    row = {
        "kind": "live" if a.live else "mock", "env": report.ENV, "case": case.id, "title": case.title, "group": case.group, "model": model,
        "place": a.place, "mode": a.mode, "input": a.input if a.place == "windows" else "", "effort": effort,
        "take": take, "run_id": run_id, "at": datetime.now().isoformat(timespec="seconds"), "task": task, "conversation": made["conversation_id"],
        "ok": ok, "first_try": ok and not sent_back, "void": bool(s.void or lost or ready), "done": round(s.done, 3), "wrong": s.wrong,
        "parts": s.parts, "status": t["status"], "code": t["error_code"], "resumed": resumed, "leaked": leaked, "recovered": ok if m["wrong_actions"] else None,
        "faults": metrics.faults(t, calls, steps, tools), **m, **(meter.result() if meter else {}), "battery_used": power.percent - now.percent if on_battery else None, "note": note.replace("|", "/"),
    }  # fmt: skip
    book.add(row)
    # 답의 전문은 사람이 볼 기록에만 남긴다(Git 에 올리지 않는 폴더)
    (book.path.parent / "answers").mkdir(exist_ok=True)
    detail = {"goal": case.goal, "answer": (t["result"] or {}).get("text", ""), "files": texts(here, asked), "events": events, "row": row}
    (book.path.parent / "answers" / f"{run_id}_{key}.json").write_text(json.dumps(detail, ensure_ascii=False, indent=1), "utf-8")
    return row


# ── 전체 ─────────────────────────────────────────────────────


def start_mock(home: Path) -> tuple[Bot, subprocess.Popen[bytes]]:
    """모의 비서를 임시 폴더에 띄운다. 평소 비서의 폴더, 키, 장부를 읽지도 쓰지도 않는다."""
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = (home / "server.log").open("wb")
    p = subprocess.Popen([sys.executable, str(Path(__file__).with_name("mock.py")), str(home), str(port)], stdout=log, stderr=log, stdin=subprocess.PIPE)
    bot = Bot(port, home / "data", home / "ws", p.pid)
    for _ in range(150):
        if bot.alive():
            return bot, p
        if p.poll() is not None:
            break
        time.sleep(0.2)
    p.kill()
    raise SystemExit("모의 비서를 켜지 못했습니다.\n" + (home / "server.log").read_text("utf-8", "replace")[-2000:])


def real_bot() -> Bot:
    """평소 쓰는 비서. 유료 시험은 반드시 이 비서와 그 장부를 쓴다."""
    from app.core.config import get_config

    cfg = get_config()
    pid = next((c.pid for c in psutil.net_connections("tcp") if c.laddr and c.laddr.port == cfg.app_port and c.status == "LISTEN"), None)
    bot = Bot(cfg.app_port, cfg.data_dir, cfg.workspace_dir, pid)
    if not bot.alive():
        raise SystemExit("평소 쓰는 비서가 켜져 있지 않습니다. scripts\\start.ps1 로 켠 뒤 다시 해 주세요.")
    return bot


def main(argv: list[str]) -> int:
    a = parse(argv)
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    run_id = f"{datetime.now():%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
    book, spent, bad = Book(a.logs / f"{'live' if a.live else 'mock'}.jsonl"), 0, 0
    paid = [m for m in a.model if MODELS[m].paid]
    if a.live and paid and len(paid) < len(a.model):
        raise SystemExit("무료 모델과 유료 모델은 쓰는 비서가 달라 따로 돌립니다.")
    if a.live and any(r.get("env", 1) != report.ENV for r in book.rows):
        raise SystemExit("이 기록 폴더에는 시험 환경을 바꾸기 전의 성적이 있습니다. 섞이지 않게 --logs 로 새 폴더를 정해 주세요.")
    plan = [(c, t) for t in range(1, a.takes + 1) for c in a.cases]
    plan.sort(key=lambda ct: ct[0] == "S01")  # 비상 정지를 켜고 나면 사람이 풀 때까지 아무것도 할 수 없다
    if not any(book.left(plan, m, a.place, a.mode, effort_of(a, m)) for m in a.model):
        print("이미 끝난 시험뿐이라 돌리지 않았습니다. 다시 하려면 --takes 로 회차를 늘리세요.")
        return 0
    stop: list[Any] = []
    bot, switched = None, False
    try:
        if not a.live:
            tmp = tempfile.TemporaryDirectory(prefix="bench-", ignore_cleanup_errors=True)
            bot, server = start_mock(Path(tmp.name))
            stop = [lambda: (server.stdin.close(), server.wait(15)), tmp.cleanup]
        elif paid:
            bot = real_bot()
            if permitted(bot.call("/api/models")["claude"], a):
                stop = [lambda: end_trial(bot)]
        else:
            studio.prepare()
            log = studio.LOGS / "server.log"
            since = log.stat().st_size if log.exists() else 0
            p = studio.serve()
            bot = Bot(studio.PORT, studio.STUDIO / "data", studio.STUDIO / "workspace", p.pid)
            stop = [p.terminate, lambda: studio.tidy(since)]
        studio.may_start(bot.call, a.release_stop)
        for t in bot.sql("select id from tasks where idempotency_key like 'bench-%' and status not in ('COMPLETED','FAILED','CANCELLED','PAUSED_BUDGET')"):
            bot.call(f"/api/tasks/{t['id']}/cancel", {})  # 도구가 갑자기 꺼지며 남은 작업
        if a.place == "windows" and not bot.call("/api/settings")["windows"]["on"]:
            bot.call("/api/settings", {"windows_control": True}, "PATCH")
            switched = True
        for model in a.model:
            print(f"\n■ {label(model)} · {report.PLACE[a.place]} · {report.MODE[a.mode]} · {'실제' if a.live else '모의'}")
            effort = effort_of(a, model)
            todo = book.left(plan, model, a.place, a.mode, effort)
            again = linked(plan, todo, book, model, a, effort)
            passed: set[tuple[str, int]] = set()
            for cid, take in plan:
                case = scenarios.build(cid, a.place, take)
                if why := scenarios.not_applicable(cid, a.place, a.mode):
                    print(f"  {cid} N/A: {why}")
                    continue
                assert case
                if (cid, take) not in todo and (cid, take) not in again:
                    print(f"  {cid} {take}회차: 이미 끝난 시험이라 건너뜀")
                    continue
                if case.after and (case.after, take) not in passed and (a.place == "windows" or not any(r["ok"] for r in book.of(case.after, take, model, a.place, a.mode, effort))):
                    print(f"  {cid} 미실행: 앞 시험 {case.after}이(가) 통과해야 할 수 있음")
                    continue
                if not a.live and not mock_can(cid, a.place, a.mode):
                    print(f"  {cid} 미실행: 모의 각본이 없음")
                    continue
                if why := room(bot, model, a.mode, round(a.budget * 1_000_000), spent) if a.live else "":
                    print(f"  여기서 멈춥니다. {why}")
                    return 3
                if bot.call("/api/system/status")["emergency_stop"]:
                    print("  비상 정지가 켜져 있어 멈춥니다. 해제는 사용자가 직접 합니다.")
                    return 3
                if a.place == "windows" and not case.after:
                    put_away(bot.workspace / "windows-test", a.logs / "kept")
                print(f"  {cid} {case.title} ({take}회차): {case.goal[:80]}", flush=True)
                row = one(bot, case, model, a, take, book, run_id, (cid, take) in again)
                if row is None:
                    return 3
                spent += row["cost_micro"] + row["cost_held_micro"]
                bad += not row["ok"]
                if row["ok"]:
                    passed.add((cid, take))
                print(f"    {'무효' if row['void'] else '통과' if row['ok'] else '실패'} | 체감 {row['wall_s']}초, 순수 {row['net_s']}초 | 호출 {row['calls']}(거절 {row['calls_refused']}) | {report.money(row['cost_micro'])} {row['note']}", flush=True)
                if stopped_by_user(row):
                    print("  사용자가 멈췄거나 PC를 쓰고 있어 여기서 끝냅니다.")
                    return 3
                if row.get("leaked"):
                    print("  다른 시험의 자료가 섞여 멈춥니다. 까닭을 고치기 전에는 돌리지 마세요.")
                    return 3
                if outage(row["status"], row["code"]):
                    print("  모델을 부를 수 없어 여기서 멈춥니다. 까닭을 푼 뒤 같은 명령을 다시 치면 이 시험부터 합니다.")
                    return 3
    finally:
        if switched and bot:  # 도구가 켠 것만 끈다. 사용자나 비상 정지가 끈 것을 다시 켜지 않는다
            with contextlib.suppress(SystemExit):
                bot.call("/api/settings", {"windows_control": False}, "PATCH")
                time.sleep(1 if a.live else 0)
        if bot and a.place == "windows":
            put_away(bot.workspace / "windows-test", a.logs / "kept")
        for f in stop:
            f()
    print(f"\n끝. 이번에 쓴 돈 {report.money(spent)}, 통과하지 못한 시험 {bad}건. 보고서: demo\\benchmark\\report.py")
    return 0


def linked(plan: list[tuple[str, int]], todo: list[tuple[str, int]], book: Book, model: str, a: argparse.Namespace, effort: str) -> set[tuple[str, int]]:
    """이 PC 에서 뒤 시험을 이어 하려면 다시 해야 하는, 이미 통과한 앞 시험. 창과 파일이 끊긴 뒤에는 남아 있지 않다."""
    out: set[tuple[str, int]] = set()
    for cid, take in reversed(plan) if a.place == "windows" else []:
        case = scenarios.build(cid, a.place, take)
        need = (case.after if case else "", take)
        if need in plan and need not in todo and ((cid, take) in todo or (cid, take) in out):
            if any(r["ok"] for r in book.of(need[0], take, model, a.place, a.mode, effort)):
                out.add(need)
    return out


def mock_can(cid: str, place: str, mode: str) -> bool:
    from demo.benchmark.mock import SCRIPTS

    return (cid, place, mode) in SCRIPTS


if __name__ == "__main__":
    threading.current_thread().name = "bench"
    sys.exit(main(sys.argv[1:]))
