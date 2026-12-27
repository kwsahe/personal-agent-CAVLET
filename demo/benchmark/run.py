# ruff: noqa: E501, S310, S603, S607 (문구는 한 줄로 둔다. 주소는 이 PC 이고 부르는 명령은 docker 뿐이다)
"""모델 비교 시험을 돌린다. 자세한 사용법은 README.md.

    .venv\\Scripts\\python.exe demo\\benchmark\\run.py 1차                        모의 시험(기본, 무료, 화면을 건드리지 않음)
    .venv\\Scripts\\python.exe demo\\benchmark\\run.py --live 2차                  K-EXAONE, 가상 데스크톱(무료)
    ... --live --model claude-haiku-5-5 --budget 0.6 1차                          유료. 평소 쓰는 비서와 그 장부를 쓴다
    ... --live --place windows --allow-mouse 1차                                  실제 마우스가 움직인다

- 이 스크립트는 사용자 역할(요청, 승인)과 채점만 한다. 모델은 비서의 API 로만 부르고 장부도 비서의 것 하나뿐이다.
- 같은 명령을 다시 치면 끝난 시험은 건너뛰고 남은 것부터 한다. 도중에 끊긴 시험은 무효로 적고 처음부터 다시 한다.
- 실제 시험은 이 PC 에서 한 번에 하나만 돈다. 이미 돌고 있으면 아무것도 건드리지 않고 멈춘다(session.py).
- 비상 정지는 누가 켰든 이 스크립트가 풀지 않는다. 사람이 --release-stop 을 붙인 때에만 풀고 시작한다.
"""

import argparse
import contextlib
import json
import re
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
from app.budget.guard import bucket_of  # noqa: E402
from app.providers.models import MODELS, label  # noqa: E402
from app.tools.windows import BENCH  # noqa: E402

from demo.benchmark import metrics, report, scenarios, session  # noqa: E402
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
    p.add_argument("--cancel", action="append", default=[], metavar="작업번호", help="비서에 남은 일 가운데 사람이 취소하기로 한 것")
    p.add_argument("--logs", type=Path, default=report.LOGS)
    a = p.parse_args(argv)
    a.model = a.model or ["k-exaone"]
    groups = {g for g, _ in scenarios.TITLES.values()}
    if unknown := [c for c in a.cases if c not in scenarios.IDS and c not in groups]:
        raise SystemExit(f"모르는 시험입니다: {' '.join(unknown)}. 쓸 수 있는 것: {' '.join([*scenarios.IDS, *sorted(groups)])}")
    # 적은 차례대로 한다. 돈이 모자라면 앞에 적은 것부터 끝난다. 이어 하는 시험만 앞 시험 바로 뒤로 당긴다(이 PC 에서는 창을 이어 쓴다)
    wanted = dict.fromkeys(c for want in a.cases or scenarios.IDS for c in scenarios.IDS if want in (c, scenarios.TITLES[c][0]))
    a.cases = []
    for c in wanted:
        case = scenarios.build(c, a.place, 1)
        a.cases.insert(a.cases.index(case.after) + 1 if case and case.after in a.cases else len(a.cases), c)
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
    if b["unreconciled"]:
        return "요금이 나갔는지 알 수 없는 호출이 있습니다. 비용 화면에서 실제 금액을 적은 뒤 다시 해 주세요."
    use = next(x for x in b["phase"] if x["key"] == bucket_of(model, mode == "vision"))
    most = use["task_limit_micro"]  # 장부가 작업마다 지키는 한도
    if spent + most > budget:
        return f"--budget 안에서 한 작업의 한도({report.money(most)})를 더 쓸 수 없습니다(이번에 쓴 돈 {report.money(spent)})."
    if b["today_left_micro"] < most:
        return f"오늘 더 쓸 수 있는 돈이 {report.money(b['today_left_micro'])}뿐입니다. 내일 같은 명령으로 이어서 하세요."
    if use["limit_micro"] - use["used_micro"] < use["limit_micro"] // 10:
        return f"이 용도로 남은 돈이 {report.money(use['limit_micro'] - use['used_micro'])}뿐입니다."
    return ""


def permitted(claude: Row) -> None:
    """유료 시험을 해도 되는지 먼저 본다. 같은 규칙을 비서의 장부가 호출마다 다시 지킨다."""
    first = claude["first_check"] or {}
    if first.get("console") == "mismatch":
        raise SystemExit("첫 연결 시험(A02)의 요금이 Console 과 다릅니다. 까닭을 찾기 전에는 유료 시험을 하지 않습니다.")
    if not (first.get("ok") and first.get("console") == "match"):
        raise SystemExit("설정 화면에서 Claude 첫 연결 시험(A02)을 마치고 Console 의 금액과 같은지 먼저 확인해 주세요.")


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


def put_away(bot: Bot, book: Book, kept: Path) -> None:
    """이 기록에 채점까지 적힌 시험의 폴더를 지우지 않고 기록 폴더로 옮긴다.

    함께 쓰는 시험 가운데 하나라도 채점되지 않았으면 다음에 이어 할 것이므로 둔다. 기록에 없는 폴더는 남의 것이라 둔다.
    """
    root = bot.workspace / "windows-test" / BENCH
    if not root.is_dir():
        return
    done = {r["task"] for r in book.rows}
    groups: dict[str, set[str]] = {}
    for t in bot.sql("select id,follows from tasks where purpose='dev' and environment='windows'"):
        groups.setdefault([t["id"], *lineage(bot, t)][-1][:8], set()).add(t["id"])
    for name, tasks in groups.items():
        if tasks <= done and (root / name).is_dir():
            kept.mkdir(parents=True, exist_ok=True)
            try:  # ponytail: 이름만 바꾼다. 복사하고 지우면 잡혀 있을 때 반만 옮겨진다. --logs 가 다른 드라이브면 옮기지 못한다
                (root / name).rename(kept / name)
            except OSError:  # 비서가 다른 시험에는 보여 주지 않으므로 다음에 옮긴다
                print(f"  시험 폴더 {name}을(를) 옮기지 못해 그대로 두었습니다. 다른 프로그램이 쓰고 있을 수 있습니다.")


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
    """시작할 때 보였지만 이어 하기로 한 앞 시험이 만들지 않은 파일. 하나라도 있으면 이 시험은 무효다.

    회차마다 같은 이름으로 저장하므로 내용의 지문까지 견준다. 지문이 없으면(앱을 고친 뒤 다시 켜지 않은 비서) 확인할 수 없으니 남의 것으로 친다.
    """
    given = {(n, e.get("sha256", {}).get(n)) for e in evidence if e.get("kind") == "given" for n in e["names"]}
    own = {(a["name"], a["sha256"]) for i in lineage(bot, t) for a in bot.sql("select name,sha256 from artifacts where task_id=?", i)}
    return sorted({name for name, _ in given - own})


def end(bot: Bot, task: str) -> bool:
    """작업을 취소하고 멈출 때까지 잠깐 기다린다. 멈춘 것을 보지 못했으면 False. 다음에 시작할 때 다시 취소한다."""
    with contextlib.suppress(SystemExit, OSError, sqlite3.Error):
        bot.call(f"/api/tasks/{task}/cancel", {})
        for _ in range(50):
            if bot.sql("select * from tasks where id=?", task)[0]["status"] in ENDED:
                return True
            time.sleep(0.2)
    return False


def unanswered(bot: Bot, key: str) -> str:
    """만들어 달라는 요청의 답을 받지 못했을 때, 그래도 만들어진 작업의 번호. 조금 뒤에 생길 수 있어 2초 기다린다. 없으면 빈 글."""
    with contextlib.suppress(OSError, sqlite3.Error):
        for _ in range(10):
            if t := bot.sql("select id from tasks where idempotency_key=?", key):
                return str(t[0]["id"])
            time.sleep(0.2)
    return ""


def one(bot: Bot, case: scenarios.Case, model: str, a: argparse.Namespace, take: int, book: Book, ses: session.Session, ready: bool = False) -> Row | None:
    """시험 하나를 맡기고 지켜본 뒤 채점한다. 돈 한도로 멈추면 적지 않고 None 을 준다.

    끝까지 지켜보지 못한 시험은 무효로 적고 한 번 더 한다. 사용자가 취소한 것이면 다시 하지 않는다. ready 는 뒤 시험을 이어 하려고 앞 시험을 다시 하는 것이라 역시 성적에 넣지 않는다.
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
    old = bot.sql("select * from tasks where idempotency_key=?", key)  # 지난번에 맡기고 끝을 보지 못한 작업
    if old and not ses.owns(key, old[0]["id"]):
        raise SystemExit(f"비서에 같은 이름의 작업이 있는데 이 도구의 기록에는 없습니다({old[0]['id']}). 누구의 것인지 몰라 건드리지 않습니다. 새 --logs 폴더로 해 주세요.")
    helper = Helper(bot, case, "", a.place, a.live, f"{case.id}-{take}-move")
    meter = studio.Meter(bot.pid) if bot.pid else None
    ses.asks(key, case.id, take)
    made: Row = {}
    broken: BaseException | None = None
    resumed, late, alone, theirs = 0, False, False, False

    def stop(task: str) -> None:
        try:
            ses.note(key, id=task, by_tool=True)
        finally:  # 기록하지 못해도 작업은 멈춘다
            gone = end(bot, task)
        ses.note(key, open=not gone)

    try:
        made = bot.call("/api/tasks", body, key=key)
        task = helper.task = made["task_id"]
        ses.note(key, id=task)
        if meter:
            meter.start()
        if t := old and old[0]:
            alone = not (t["status"] == "PAUSED_BUDGET" and helper.given and helper.stirred and t.get("follows") == follows)
            theirs = t["status"] == "CANCELLED" and not ses.cancelled(key, task)
            if not alone:
                bot.call(f"/api/tasks/{task}/resume", {})
                resumed = 1
            elif t["status"] not in session.ENDED:
                stop(task)
        if not alone:
            resumed, late = watch(bot, case, task, helper, began, resumed)
        ses.note(key, open=False, **({"by_tool": True} if late else {}))
    except Paused:
        ses.note(key, open=False)
        return None
    except BaseException as e:  # Ctrl+C 를 누르거나 비서가 답하지 않아도 작업을 혼자 두지 않는다
        broken = e
        # 지난번 작업을 다시 부르려던 요청이 실패했으면 새로 도는 것이 없다. 예산으로 멈춘 것은 다음에 이어서 한다
        if left := made.get("task_id") or ("" if old else unanswered(bot, key)):
            stop(left)
    finally:
        if meter:
            meter.on = False
    if broken and not made:  # 채점할 작업의 번호를 받지 못했다. 만들어졌다면 다음 실행이 무효로 적는다
        raise broken
    lost = "시험 도구가 중단됨" if broken else "사용자가 작업을 취소함" if theirs else "지난번에 맡긴 작업이라 끝까지 지켜보지 못함" if alone else ""
    row = grade(bot, case, model, a, take, book, ses["run_id"], key, made, helper, meter, power, resumed, late, lost, ready)
    if not alone:  # 지난 실행이 쓴 돈은 그 작업의 줄에만 남긴다
        ses.save(cost_micro=ses["cost_micro"] + row["cost_micro"] + row["cost_held_micro"])
    if broken:
        raise broken
    return one(bot, case, model, a, take, book, ses, ready) if alone and not theirs else row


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
        "parts": s.parts, "status": t["status"], "code": t["error_code"], "resumed": resumed, "leaked": leaked, "ready": ready, "recovered": ok if m["wrong_actions"] else None,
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


def studio_bot() -> tuple[Bot, list[Any]]:
    """시험용 비서를 새로 켠다. 무료 모델의 실제 시험에 쓴다. 뒤의 것은 끝날 때 할 일이다."""
    studio.prepare()
    log = studio.LOGS / "server.log"
    since = log.stat().st_size if log.exists() else 0
    p = studio.serve()
    return Bot(studio.PORT, studio.STUDIO / "data", studio.STUDIO / "workspace", p.pid), [p.terminate, lambda: studio.tidy(since)]


def main(argv: list[str]) -> int:
    a = parse(argv)
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    if not a.live:  # 모의 시험은 임시 비서와 임시 폴더를 써서 다른 시험과 부딪치지 않는다
        return go(a)
    with studio.only_one(session.running):  # 비서를 찾거나 켜기 전에 잡는다
        return go(a)


def settle(ses: session.Session, bot: Bot, a: argparse.Namespace) -> None:
    """시작하기 전에 지난 실행이 남긴 것을 치운다. 우리 기록에 있거나 사람이 번호를 적은 작업만 취소한다."""
    for task in a.cancel:
        if any(t["status"] in session.ENDED for t in bot.sql("select status from tasks where id=?", task)):
            print(f"  {task}은(는) 이미 끝난 일이라 취소하지 않았습니다.")
        else:
            bot.call(f"/api/tasks/{task}/cancel", {})
    session.recover(ses, bot, end)
    if a.cancel:
        time.sleep(2)  # 하던 일은 1초 안에 멈춘다
    marks = ",".join("?" * len(session.MOVING))
    if left := bot.sql(f"select id,title from tasks where status in ({marks})", *session.MOVING):  # noqa: S608 물음표뿐이다
        told = ", ".join(f"{t['id']}({t.get('title', '')[:30]})" for t in left)
        raise SystemExit(f"비서가 다른 일을 하고 있어 시작하지 않습니다: {told}. 끝난 뒤에 다시 하거나, 취소해도 되는 일이면 --cancel 작업번호 를 붙여 주세요.")


def go(a: argparse.Namespace) -> int:
    run_id = f"{datetime.now():%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
    book, bad = Book(a.logs / f"{'live' if a.live else 'mock'}.jsonl"), 0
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
    before = next((s for s in session.records() if s.get("logs") == str(a.logs)), None) if a.live else None
    ses = session.Session(
        run_id, session.FOLDER if a.live else None, models=a.model, place=a.place, mode=a.mode, effort=a.effort,
        logs=str(a.logs), continues=before["run_id"] if before and before["status"] != "COMPLETED" else None,
    )  # fmt: skip

    def halt(status: str, why: str) -> int:
        print(f"  {why}")
        ses.save(status=status, note=why)
        return 3

    try:
        with ses.closing():
            if not a.live:
                tmp = tempfile.TemporaryDirectory(prefix="bench-", ignore_cleanup_errors=True)
                bot, server = start_mock(Path(tmp.name))
                stop = [lambda: (server.stdin.close(), server.wait(15)), tmp.cleanup]
            elif paid:
                bot = real_bot()
                permitted(bot.call("/api/models")["claude"])
            else:
                bot, stop = studio_bot()
            studio.may_start(bot.call, a.release_stop)
            if a.live:
                ses.save(data=str(bot.data))
                settle(ses, bot, a)
            if a.place == "windows" and not bot.call("/api/settings")["windows"]["on"]:
                bot.call("/api/settings", {"windows_control": True}, "PATCH")
                switched = True
            for model in a.model:
                print(f"\n■ {label(model)} · {report.PLACE[a.place]} · {report.MODE[a.mode]} · {'실제' if a.live else '모의'}")
                effort = effort_of(a, model)
                todo = book.left(plan, model, a.place, a.mode, effort)
                again = linked(plan, todo, book, model, a, effort)
                if again:
                    print(extra(again, book, model, a, effort))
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
                    if why := room(bot, model, a.mode, round(a.budget * 1_000_000), ses["cost_micro"]) if a.live else "":
                        return halt("PAUSED", f"여기서 멈춥니다. {why}")
                    if bot.call("/api/system/status")["emergency_stop"]:
                        return halt("CANCELLED", "비상 정지가 켜져 있어 멈춥니다. 해제는 사용자가 직접 합니다.")
                    print(f"  {cid} {case.title} ({take}회차): {case.goal[:80]}", flush=True)
                    row = one(bot, case, model, a, take, book, ses, (cid, take) in again)
                    if row is None:
                        return halt("PAUSED", "예산이 다시 생기면 같은 명령으로 이어서 합니다.")
                    bad += not row["ok"]
                    if row["ok"]:
                        passed.add((cid, take))
                    print(f"    {'무효' if row['void'] else '통과' if row['ok'] else '실패'} | 체감 {row['wall_s']}초, 순수 {row['net_s']}초 | 호출 {row['calls']}(거절 {row['calls_refused']}) | {report.money(row['cost_micro'])} {row['note']}", flush=True)
                    if stopped_by_user(row):
                        return halt("CANCELLED", "사용자가 멈췄거나 PC를 쓰고 있어 여기서 끝냅니다. 이어서 하려면 같은 명령을 다시 치세요.")
                    if row.get("leaked"):
                        return halt("FAILED", "다른 시험의 자료가 섞여 멈춥니다. 까닭을 고치기 전에는 돌리지 마세요. 비서를 켜 둔 채 앱을 고쳤다면 비서부터 다시 켜세요.")
                    if outage(row["status"], row["code"]):
                        return halt("PAUSED", "모델을 부를 수 없어 여기서 멈춥니다. 까닭을 푼 뒤 같은 명령을 다시 치면 이 시험부터 합니다.")
            ses.save(status="COMPLETED")
    finally:
        if switched and bot:  # 도구가 켠 것만 끈다. 사용자나 비상 정지가 끈 것을 다시 켜지 않는다
            with contextlib.suppress(SystemExit):
                bot.call("/api/settings", {"windows_control": False}, "PATCH")
                time.sleep(1 if a.live else 0)
        if bot and a.place == "windows":  # 도중에 치우면 뒤에서 이어 할 시험의 파일까지 없어진다
            with contextlib.suppress(OSError, sqlite3.Error):  # 옮기지 못해도 비서는 끈다
                put_away(bot, book, a.logs / "kept")
        for f in stop:
            f()
    print(f"\n끝. 이번에 쓴 돈 {report.money(ses['cost_micro'])}, 통과하지 못한 시험 {bad}건. 보고서: demo\\benchmark\\report.py")
    return 0


def extra(again: set[tuple[str, int]], book: Book, model: str, a: argparse.Namespace, effort: str) -> str:
    """이미 통과한 시험을 준비로 다시 할 때 더 들 돈의 어림. 지난번에 든 돈 가운데 큰 쪽으로 본다."""
    if not again:
        return ""
    most = sum(max(r["cost_micro"] for r in book.of(c, t, model, a.place, a.mode, effort)) for c, t in again)
    names = ", ".join(c if a.takes == 1 else f"{c} {t}회차" for c, t in sorted(again))
    return f"  이어 하려면 이미 통과한 {names}을(를) 준비로 다시 해야 합니다. 지난번에 든 돈으로 어림한 추가 비용은 {report.money(most)}이고, 성적에는 넣지 않습니다."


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
