# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""실제 시험의 실행 기록. 한 번 돌릴 때마다 logs/sessions 에 파일 하나를 둔다.

어느 작업을 만들었고, 어느 것을 끝까지 보지 못했고, 어느 것을 도구가 취소했는지를 적는다. 다음에 켠 도구는 이 기록에
있는 작업만 치운다. 기록에 없는 작업은 누구의 것인지 모르므로 건드리지 않는다. 두 개가 함께 돌지 않게 막는 일은
demo/windows/run.py 의 only_one 이 한다. 여기의 status 는 사람이 보고, 다음 실행이 어떻게 끝났는지 아는 데 쓴다.
"""

import contextlib
import json
import os
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import psutil
from app.budget.guard import _patiently  # 다른 프로그램이 파일을 잠깐 열고 있으면 기다렸다 다시 한다

from demo.benchmark import report

Row = dict[str, Any]
FOLDER = report.LOGS / "sessions"
OPEN = ("PENDING", "RUNNING")
# 비서가 시키지 않아도 이어서 하는 상태. 나머지는 사람이 무언가를 해야 움직인다
MOVING = ("QUEUED", "RETRY_WAIT", "PLANNING", "RUNNING", "VERIFYING")
ENDED = ("COMPLETED", "FAILED", "CANCELLED")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _write(folder: Path, about: Row) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / f"{about['run_id']}.json"
    f.with_suffix(".tmp").write_text(json.dumps(about, ensure_ascii=False, indent=1), "utf-8")
    _patiently(lambda: os.replace(f.with_suffix(".tmp"), f))  # 쓰다가 꺼져도 앞의 기록이 남는다


def records(folder: Path | None = None) -> list[Row]:
    """지난 기록. 새것부터. 읽을 수 없는 것은 없는 것으로 친다. 그 안의 작업은 취소할 근거가 없다."""
    out = []
    for p in (folder or FOLDER).glob("*.json"):
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
            s = json.loads(_patiently(partial(p.read_text, "utf-8")))
            out.append((s["started_at"], s["run_id"], s))
    return [s for *_, s in sorted(out, key=lambda x: x[:2], reverse=True)]


def alive(s: Row) -> bool:
    """그 실행의 프로세스가 아직 있는가. 번호는 다시 쓰이므로 시작한 때까지 견준다."""
    try:
        return abs(psutil.Process(s["process_id"]).create_time() - s["process_started"]) < 1
    except psutil.Error:
        return False


def running() -> str:
    """잠겨 있어 시작하지 못할 때 보여 줄, 지금 도는 시험."""
    s = next((s for s in records() if s["status"] in OPEN and alive(s)), None)
    if not s:
        return ""
    at = f", {s['case']} {s['take']}회차" if s["case"] else ""
    return f" 돌고 있는 시험: {s['run_id']}({', '.join(s['models'])}{at})."


class Session:
    def __init__(self, run_id: str, folder: Path | None = None, *, models: list[str] | None = None, data: str = "", **more: Any) -> None:
        """folder 가 없으면 파일에 남기지 않는다. 모의 시험은 임시 비서에서 돌아 이어 갈 것이 없다."""
        me = psutil.Process()
        self.folder = folder
        self.about: Row = {
            "run_id": run_id, "process_id": me.pid, "process_started": me.create_time(), "status": "PENDING", "note": "",
            "started_at": now(), "updated_at": now(), "models": models or [], "data": data, "case": None, "take": None,
            "cost_micro": 0, "tasks": {},
        } | more  # fmt: skip
        self.save()

    def save(self, **kw: Any) -> None:
        self.about |= kw | {"updated_at": now()}
        if self.folder:
            _write(self.folder, self.about)

    def __getitem__(self, k: str) -> Any:
        return self.about[k]

    # ── 작업 ──

    def asks(self, key: str, case: str, take: int) -> None:
        """작업을 만들기 전에 이름부터 적는다. 만든 뒤에 적으면 그 사이에 꺼졌을 때 주인 없는 작업이 된다."""
        self["tasks"][key] = {"id": None, "open": True, "by_tool": False}
        self.save(status="RUNNING", case=case, take=take)

    def note(self, key: str, **kw: Any) -> None:
        self["tasks"][key] |= kw
        self.save()

    def _known(self, key: str) -> list[Row]:
        others = records(self.folder) if self.folder else []
        return [s["tasks"][key] for s in [self.about, *others] if s["data"] == self["data"] and key in s["tasks"]]

    def owns(self, key: str, task: str) -> bool:
        """이 비서에서 우리 도구가 만든 작업인가. 이름은 아무나 적을 수 있어 작업 번호까지 견준다.

        만들어 달라고 하고 답을 받지 못한 것만 이름으로 본다. 적기 전에 같은 이름의 작업이 없던 것을 확인했기 때문이다.
        """
        return any(t["id"] == task or (t["id"] is None and t["open"]) for t in self._known(key))

    def cancelled(self, key: str, task: str) -> bool:
        """도구가 취소한 작업인가. 아니면 사용자가 취소한 것이다."""
        return any(t["by_tool"] and t["id"] == task for t in self._known(key))

    @contextlib.contextmanager
    def closing(self) -> Iterator[None]:
        """예외로 끝난 까닭을 적는다. 강제로 꺼지면 적지 못하고, 다음 실행이 INTERRUPTED 로 바꾼다."""
        try:
            yield
        except KeyboardInterrupt:
            self.save(status="CANCELLED", note="Ctrl+C 로 멈춤")
            raise
        except BaseException as e:
            self.save(status="FAILED", note=(str(e) or type(e).__name__)[:200])
            raise


def recover(mine: Session, bot: Any, end: Callable[[Any, str], bool]) -> None:
    """끝을 적지 못하고 꺼진 실행을 INTERRUPTED 로 바꾸고, 그 실행이 이 비서에 남긴 작업을 취소한다.

    잠금을 얻은 뒤에만 부른다. 프로세스가 아직 있으면 잠금이 잘못된 것이므로 아무것도 하지 않고 멈춘다.
    """
    for s in records(mine.folder):
        if s["run_id"] == mine["run_id"]:
            continue
        if s["status"] in OPEN:
            if alive(s):
                raise SystemExit(f"지난 시험 {s['run_id']}의 프로세스({s['process_id']})가 아직 돌고 있어 시작하지 않습니다.")
            s |= {"status": "INTERRUPTED", "note": "도구가 끝을 적지 못하고 꺼짐", "updated_at": now()}
            print(f"  지난 시험 {s['run_id']}은(는) 도중에 꺼졌습니다. 남은 것을 정리합니다.")
        if s["data"] == mine["data"]:
            for key, t in s["tasks"].items():
                if t["open"]:
                    _tidy(s, key, t, mine, bot, end)
        _write(mine.folder or FOLDER, s)


def _tidy(s: Row, key: str, t: Row, mine: Session, bot: Any, end: Callable[[Any, str], bool]) -> None:
    found = bot.sql("select id,status from tasks where idempotency_key=?", key)
    ours = found and t["id"] in (None, found[0]["id"])
    if ours:
        t["id"] = found[0]["id"]
    if ours and found[0]["status"] not in (*ENDED, "PAUSED_BUDGET"):  # 돈 한도로 멈춘 것은 다음에 이어서 한다
        t["by_tool"] = True
        _write(mine.folder or FOLDER, s)  # 취소하기 전에 적는다. 거꾸로면 사용자가 취소한 것으로 보일 수 있다
        t["open"] = not end(bot, found[0]["id"])
    else:
        t["open"] = False
