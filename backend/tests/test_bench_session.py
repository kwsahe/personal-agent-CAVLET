"""실제 비교 시험의 잠금과 작업 소유권. 한 번에 하나만 돌고, 자기 기록에 있는 작업만 취소한다(ADR 0015)."""

import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from uuid import uuid4

import psutil
import pytest

from app.core.config import ROOT
from tests.test_benchmark import Desk, attempt, row, run, session
from tests.test_benchmark import own_lock as own_lock  # 자동으로 쓰이는 준비물. 진짜 잠금과 기록을 건드리지 않는다

studio = run.studio
HOLD = """
import sys
sys.path.insert(0, sys.argv[1])
from demo.windows import run as studio
studio.LOCK = sys.argv[2]
sys.stdin.readline()
try:
    with studio.only_one():
        print("잡음", flush=True)
        sys.stdin.read()
except SystemExit as e:
    print("거절", e, flush=True)
"""


def other(lock=None):
    """다른 터미널에서 켠 도구. 한 줄을 받으면 잠금을 잡아 보고 결과를 말한다."""
    cmd = [sys.executable, "-X", "utf8", "-c", HOLD, str(ROOT), lock or studio.LOCK]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")


def go(p):
    p.stdin.write("시작\n")
    p.stdin.flush()


# ── 잠금 ─────────────────────────────────────────────────────


def test_of_many_started_at_once_only_one_runs():
    """여러 터미널에서 같은 때에 켜도 하나만 잡는다. 확인과 잡기가 나뉘어 있으면 둘이 함께 지나갈 수 있다."""
    all_ = [other() for _ in range(6)]
    try:
        for p in all_:
            go(p)
        said = [p.stdout.readline().split()[0] for p in all_]
        assert sorted(said) == ["거절"] * 5 + ["잡음"]
    finally:
        for p in all_:
            p.stdin.close()
            p.wait(10)
            p.stdout.close()


def test_a_second_run_touches_nothing(tmp_path, monkeypatch, capsys):
    """전에는 두 번째로 켠 것이 첫 번째의 비서를 끄고 작업까지 취소했다. 이제 비서를 찾기도 전에 멈춘다."""
    for name in ("prepare", "serve", "end_leftover"):
        monkeypatch.setattr(studio, name, lambda *_a: pytest.fail("먼저 켠 시험을 건드리면 안 된다"))
    monkeypatch.setattr(run, "real_bot", lambda: pytest.fail("평소 비서도 부르지 않는다"))
    busy = session.Session("먼저", session.FOLDER, models=["k-exaone"])
    busy.asks("bench-B03", "B03", 2)
    before = {p: p.read_bytes() for p in session.FOLDER.iterdir()}
    with subprocess_holding():
        for more in ([], ["--model", "claude-haiku-5-5", "--budget", "0.5"]):
            with pytest.raises(SystemExit) as e:
                run.main(["--live", "--logs", str(tmp_path / "logs"), *more, "B01"])
            assert "이미 돌고" in str(e.value) and "먼저" in str(e.value) and "B03 2회차" in str(e.value)
    assert {p: p.read_bytes() for p in session.FOLDER.iterdir()} == before and not (tmp_path / "logs").exists()


class subprocess_holding:  # noqa: N801 with 문에서만 쓴다
    def __enter__(self):
        self.p = other()
        go(self.p)
        assert self.p.stdout.readline().startswith("잡음")
        return self.p

    def __exit__(self, *_):
        self.p.kill()
        self.p.wait(10)
        self.p.stdin.close()
        self.p.stdout.close()


def test_the_lock_is_free_again_after_the_tool_is_killed():
    """강제로 꺼지면 치울 틈이 없다. 잠금 파일이었다면 사람이 지울 때까지 아무것도 할 수 없다."""
    with subprocess_holding() as p:
        with pytest.raises(SystemExit), studio.only_one():
            pass
        real = psutil.Process(p.pid).children(recursive=True)  # .venv 의 python.exe 는 진짜 python 을 자식으로 띄운다
        p.kill()
        psutil.wait_procs(real, 10)
        with studio.only_one():
            pass
    with studio.only_one():  # 정상으로 끝나도 다시 잡을 수 있다
        pass


def test_the_other_tools_that_use_the_test_assistant_wait_too(monkeypatch):
    """W01~W12 와 녹화도 같은 비서(8323)를 쓴다. 비교 시험 도중에 켜면 그 비서를 꺼 버린다."""
    monkeypatch.setattr(studio, "prepare", lambda: pytest.fail("진짜로 시작하면 안 된다"))
    with subprocess_holding(), pytest.raises(SystemExit, match="이미 돌고"):
        studio.main(["W01"])
    # 녹화는 불러오기만 해도 화면을 다룰 준비를 하므로 잠금을 거는지 글로만 본다
    assert "@only_one()\ndef main(" in (ROOT / "demo/windows/film.py").read_text("utf-8")


def test_the_windows_tests_do_not_cancel_a_comparison(monkeypatch):
    """두 도구가 같은 DB 를 쓴다. 비교 시험이 남긴 작업은 비교 시험이 치운다."""
    asked, left = (
        [],
        [
            {"id": "t1", "key": None, "status": "WAITING_USER"},
            {"id": "t2", "key": "bench-B01", "status": "WAITING_USER"},
        ],
    )
    monkeypatch.setattr(studio, "sql", lambda *_a: left)
    monkeypatch.setattr(studio, "call", lambda path, *_a: asked.append(path))
    studio.clear_leftovers()
    assert asked == ["/api/tasks/t1/cancel"]
    left[1]["status"] = "RUNNING"
    with pytest.raises(SystemExit, match="비교 시험"):
        studio.clear_leftovers()
    assert asked == ["/api/tasks/t1/cancel"]


def test_mock_runs_do_not_take_the_lock():
    """모의 시험은 임시 비서와 임시 폴더를 쓴다. 자동 시험이 실제 시험을 막거나 막히면 안 된다."""
    with subprocess_holding(), pytest.MonkeyPatch.context() as m:
        m.setattr(run, "go", lambda a: 0)
        assert run.main(["B01"]) == 0


# ── 소유권 ───────────────────────────────────────────────────


class Office(Desk):
    """작업이 미리 들어 있는 비서. 어떤 작업이 취소됐는지 적는다."""

    data = Path("비서/data")

    def __init__(self, *ends, **left):
        super().__init__(*ends)
        for key, status in left.items():
            self.tasks[key.replace("_", "-")] = self._new(status)

    @property
    def cancelled(self):
        return [k for k, t in self.tasks.items() if t["status"] == "CANCELLED"]


def left_by(run_id, office, status="RUNNING", alive=False, data=None, **tasks):
    """지난 실행이 남긴 기록."""
    s = session.Session(run_id, session.FOLDER, data=str(data or office.data))
    for key, opened in tasks.items():
        key = key.replace("_", "-")
        s.about["tasks"][key] = {"id": office.tasks[key]["id"], "open": opened, "by_tool": False}
    s.save(status=status, **({} if alive else {"process_id": 4, "process_started": 1.0}))
    return s


def record(run_id):
    return json.loads((session.FOLDER / f"{run_id}.json").read_text("utf-8"))


def mine(office):
    return session.Session("이번", session.FOLDER, data=str(office.data))


def test_only_what_a_dead_run_left_open_is_cancelled():
    desk = Office(bench_mine="RUNNING", bench_done="COMPLETED", bench_unknown="RUNNING", users_work="RUNNING")
    left_by("지난", desk, bench_mine=True, bench_done=False)
    session.recover(mine(desk), desk, run.end)
    assert desk.cancelled == ["bench-mine"]  # 이름이 bench- 로 시작해도 기록에 없으면 남의 것이다
    got = record("지난")
    assert got["status"] == "INTERRUPTED" and got["tasks"]["bench-mine"] == {"id": "t0", "open": False, "by_tool": True}


def test_tasks_of_another_assistant_are_left_to_it():
    """평소 비서와 시험용 비서는 DB 가 다르다. 같은 이름의 작업이 있어도 다른 작업이다."""
    desk = Office(bench_mine="RUNNING")
    left_by("지난", desk, data="다른 비서/data", bench_mine=True)
    session.recover(mine(desk), desk, run.end)
    assert desk.cancelled == [] and record("지난")["tasks"]["bench-mine"]["open"]


def test_a_run_that_is_still_alive_is_never_recovered():
    desk = Office(bench_mine="RUNNING")
    left_by("지난", desk, alive=True, bench_mine=True)
    with pytest.raises(SystemExit, match="아직 돌고"):
        session.recover(mine(desk), desk, run.end)
    assert desk.cancelled == [] and record("지난")["status"] == "RUNNING"


def test_a_reused_process_number_is_not_the_old_run():
    """컴퓨터를 다시 켜면 같은 번호를 다른 프로그램이 쓴다. 시작한 때까지 같아야 그 도구다."""
    desk = Office(bench_mine="RUNNING")
    left_by("지난", desk, bench_mine=True).save(process_id=psutil.Process().pid, process_started=1.0)
    session.recover(mine(desk), desk, run.end)
    assert desk.cancelled == ["bench-mine"]


def test_a_task_that_is_not_what_was_recorded_is_left_alone():
    desk = Office(bench_mine="RUNNING")
    s = left_by("지난", desk, bench_mine=True)
    s.about["tasks"]["bench-mine"]["id"] = "다른 작업"
    s.save()
    session.recover(mine(desk), desk, run.end)
    assert desk.cancelled == []


def test_a_torn_record_gives_no_right_to_cancel():
    desk = Office(bench_mine="RUNNING")
    left_by("지난", desk, bench_mine=True)
    (session.FOLDER / "지난.json").write_text('{"run_id": "지난", "tasks": {"bench-', "utf-8")
    session.recover(mine(desk), desk, run.end)
    assert desk.cancelled == []


def test_a_task_paused_by_the_budget_waits_for_the_next_day():
    desk = Office(bench_mine="PAUSED_BUDGET")
    left_by("지난", desk, status="PAUSED", bench_mine=True)
    session.recover(mine(desk), desk, run.end)
    assert desk.cancelled == []


@pytest.fixture
def live(tmp_path, monkeypatch):
    """실제 시험의 길. 시험용 비서만 가짜다."""

    def make(desk, *argv, one=None):
        monkeypatch.setattr(run, "studio_bot", lambda: (desk, []))
        if one:
            monkeypatch.setattr(run, "one", one)
        return run.main(["--live", "--logs", str(tmp_path / "logs"), *argv])

    return make


def latest():
    return max((json.loads(p.read_text("utf-8")) for p in session.FOLDER.iterdir()), key=lambda s: s["started_at"])


@pytest.mark.parametrize("theirs", ["users_work", "bench_unknown"])
def test_nothing_starts_while_the_assistant_works_for_someone_else(live, theirs, capsys):
    """누구의 것인지 모르는 작업은 취소하지 않는다. 함께 돌리면 시간도 어긋나므로 시작하지도 않는다."""
    desk = Office(("COMPLETED",), **{theirs: "RUNNING"})
    with pytest.raises(SystemExit, match="t0"):
        live(desk, "B01")
    assert desk.cancelled == [] and len(desk.tasks) == 1 and latest()["status"] == "FAILED"
    live(desk, "--cancel", "t0", "B01")  # 사람이 번호를 적은 것만 취소한다
    assert desk.cancelled == [theirs.replace("_", "-")]


# ── 끊긴 뒤 ──────────────────────────────────────────────────


def test_an_interrupted_run_is_picked_up_where_it_stopped(live, tmp_path):
    """끝난 시험은 다시 하지 않는다. 끊긴 시험은 무효로 적고 처음부터 한 번 더 한다."""
    book = run.Book(tmp_path / "logs/live.jsonl")
    book.add(row("B01", "k-exaone", True, env=run.report.ENV))
    a = run.parse(["--live", "--logs", str(tmp_path / "logs"), "B02"])
    key = run.key_of(a, "B02", "k-exaone", 1, 0)
    desk = Office(("COMPLETED",))
    desk.tasks[key] = desk._new("RUNNING", None, "2026-12-26T00:00:00.000000Z")
    s = left_by("지난", desk)
    s.about["tasks"][key] = {"id": "t0", "open": True, "by_tool": False}
    s.save(logs=str(tmp_path / "logs"))
    code = live(desk, "B01", "B02")
    rows = run.Book(book.path).rows
    assert code == 0 and [(r["case"], r["void"]) for r in rows] == [("B01", False), ("B02", True), ("B02", False)]
    assert desk.cancelled == [key] and len(desk.tasks) == 2
    done = latest()
    assert (done["status"], done["continues"], done["case"]) == ("COMPLETED", "지난", "B02")
    assert record("지난")["status"] == "INTERRUPTED"


def test_a_test_the_user_cancelled_is_not_started_again_by_itself(live, tmp_path):
    """도구가 꺼진 사이에 사용자가 화면에서 취소했다. 무효로 적고 멈춘다. 다시 할지는 사용자가 정한다."""
    a = run.parse(["--live", "--logs", str(tmp_path / "logs"), "B02"])
    key = run.key_of(a, "B02", "k-exaone", 1, 0)
    desk = Office(("COMPLETED",), ("COMPLETED",))
    desk.tasks[key] = desk._new("CANCELLED")
    s = left_by("지난", desk)
    s.about["tasks"][key] = {"id": "t0", "open": True, "by_tool": False}
    s.save()
    code = live(desk, "B02", "B03")
    assert code == 3 and len(desk.tasks) == 1 and latest()["status"] == "CANCELLED"
    rows = run.Book(tmp_path / "logs/live.jsonl").rows
    assert [(r["case"], r["void"]) for r in rows] == [("B02", True)] and "사용자가" in rows[0]["note"]


def test_cancelling_during_a_run_stops_the_rest(live):
    desk = Office(("CANCELLED",), ("COMPLETED",))
    code = live(desk, "B01", "B02")
    assert code == 3 and len(desk.tasks) == 1 and latest()["status"] == "CANCELLED"


def test_a_same_named_task_that_is_not_ours_is_not_taken_over(tmp_path):
    """이름은 아무나 적을 수 있다. 우리 기록에 없으면 이어 받지도 취소하지도 않는다."""
    book = run.Book(tmp_path / "live.jsonl")
    key = run.key_of(run.parse(["B01"]), "B01", "k-exaone", 1, 0)
    desk = Office()
    desk.tasks[key] = desk._new("PAUSED_BUDGET", "BUDGET_DAILY")
    with pytest.raises(SystemExit, match="t0"):
        attempt(desk, book)
    assert "resume" not in desk.asked and desk.cancelled == [] and book.rows == []


def test_an_unknown_bill_is_neither_forgiven_nor_called_again(live, env, monkeypatch):
    """끊긴 유료 호출은 확인할 때까지 예약액을 쓴 것으로 두고, 시험을 새로 시작하지 않는다."""
    from app.budget import guard
    from tests.test_phase5 import HAIKU, last_call, put

    put("claude_check", {"ok": True, "console": "match"})
    held = guard.reserve(task_id=None, model=HAIKU, provider="x", est_input=100, max_output=100, purpose="dev")
    desk = Office(("COMPLETED",))
    ask = desk.call
    desk.call = lambda path, *a, **kw: (
        guard.summary() if path == "/api/budget"
        else {"claude": {"first_check": {"ok": True, "console": "match"}}} if path == "/api/models"
        else ask(path, *a, **kw)
    )  # fmt: skip
    monkeypatch.setattr(run, "real_bot", lambda: desk)
    assert guard.recover_in_flight() == [held]  # 비서가 다시 켜질 때 하는 일
    code = live(desk, "--model", HAIKU, "--budget", "0.5", "B01", one=lambda *_a: pytest.fail("부르면 안 된다"))
    assert code == 3 and desk.tasks == {} and last_call().status == "UNRECONCILED"
    assert latest()["status"] == "PAUSED" and "알 수 없는 호출" in latest()["note"]


def test_the_emergency_stop_comes_before_everything(live):
    """켜져 있으면 남은 작업을 치우지도 않고 멈춘다. 도구가 풀지 않는다."""
    desk = Office(bench_mine="RUNNING")
    desk.stopped = True
    left_by("지난", desk, bench_mine=True)
    with pytest.raises(SystemExit, match="release-stop"):
        live(desk, "B01")
    assert desk.stopped and desk.cancelled == [] and "emergency-stop" not in desk.asked


# ── 기록 ─────────────────────────────────────────────────────


def test_the_record_tells_what_ran(live, tmp_path):
    desk = Office(("COMPLETED",), ("COMPLETED",))
    live(desk, "--takes", "2", "B01")
    s = latest()
    assert s["status"] == "COMPLETED" and s["process_id"] == psutil.Process().pid and s["run_id"]
    assert (s["models"], s["place"], s["case"], s["take"], s["cost_micro"]) == (["k-exaone"], "docker", "B01", 2, 0)
    assert [t["id"] for t in s["tasks"].values()] == ["t0", "t1"] and not any(t["open"] for t in s["tasks"].values())
    assert s["started_at"] <= s["updated_at"]


@pytest.mark.parametrize(("boom", "status"), [(KeyboardInterrupt(), "CANCELLED"), (RuntimeError("고장"), "FAILED")])
def test_how_it_ended_is_written_down(live, boom, status):
    desk = Office((boom,))
    with pytest.raises(type(boom)):
        live(desk, "B01")
    s = latest()
    assert s["status"] == status and desk.cancelled and all(t["by_tool"] for t in s["tasks"].values())


@pytest.mark.parametrize("why", [KeyboardInterrupt(), SystemExit("비서가 답하지 않습니다.")])
@pytest.mark.parametrize("late", [False, True])
def test_a_task_made_without_an_answer_is_cancelled(live, tmp_path, why, late):
    """비서는 작업을 만들었는데 그 답을 받기 전에 끊겼다. 비서는 켜져 있어 보는 사람 없이 돈을 쓴다."""
    desk = Office(("RUNNING",), ("COMPLETED",))
    ask = desk.call

    def call(path, *a, **kw):
        if path != "/api/tasks" or desk.tasks:
            return ask(path, *a, **kw)
        threading.Timer(0.5 if late else 0, ask, (path, *a), kw).start()  # 요청은 이미 비서에 닿았다
        if not late:
            time.sleep(0.1)
        raise why

    desk.call = call
    with pytest.raises(type(why)):
        live(desk, "B01")
    ((key, t),) = latest()["tasks"].items()
    assert desk.cancelled == [key] and t["by_tool"] and not t["open"]
    assert live(desk, "B01") == 0  # 무효로 적고 한 번 더 한다
    assert [r["void"] for r in run.Book(tmp_path / "logs/live.jsonl").rows] == [True, False]


def test_a_paused_test_is_not_lost_when_the_first_request_fails(live, tmp_path):
    """예산으로 멈춘 작업을 이어 하려는데 첫 요청이 실패했다. 새로 도는 것이 없으니 취소하지 않는다. 이미 쓴 돈이 버려진다."""
    desk = Office(("COMPLETED",))
    key = run.key_of(run.parse(["--live", "--logs", str(tmp_path / "logs"), "B01"]), "B01", "k-exaone", 1, 0)
    desk.tasks[key] = desk._new("PAUSED_BUDGET", "BUDGET_DAILY")
    left_by("어제", desk, status="PAUSED", **{key: False})
    ask, fails = desk.call, [SystemExit("비서가 답하지 않습니다.")]

    def call(path, *a, **kw):
        if path == "/api/tasks" and fails:
            raise fails.pop()
        return ask(path, *a, **kw)

    desk.call = call
    with pytest.raises(SystemExit, match="답하지"):
        live(desk, "B01")
    assert desk.tasks[key]["status"] == "PAUSED_BUDGET"
    assert live(desk, "B01") == 0 and list(desk.tasks) == [key]  # 다음에 같은 작업을 이어서 끝낸다


def test_a_refusal_is_not_remembered_as_our_cancel(live, tmp_path):
    """비서가 거절해 취소할 작업이 없었는데 취소했다고 적으면, 나중에 사용자가 취소한 것을 저절로 다시 시작한다."""
    desk = Office()
    ask = desk.call

    def refuse(path, *a, **kw):
        if path == "/api/tasks":
            raise SystemExit("비서가 거절했습니다")
        return ask(path, *a, **kw)

    desk.call = refuse
    with pytest.raises(SystemExit, match="거절"):
        live(desk, "B01")
    ((key, t),) = latest()["tasks"].items()
    assert t == {"id": None, "open": True, "by_tool": False}
    desk.call = ask
    desk.tasks[key] = desk._new("CANCELLED")  # 다음 실행이 맡긴 뒤 꺼졌고, 사용자가 화면에서 취소했다
    s = left_by("두 번째", desk, **{key: True})
    s.save(logs=str(tmp_path / "logs"))
    assert live(desk, "B01") == 3 and list(desk.tasks) == [key]


def test_a_refused_name_gives_no_right_to_someone_elses_task(live, tmp_path):
    """우리는 만들지 못했다. 그 뒤에 같은 이름으로 생긴 작업은 우리 것이 아니다."""
    desk = Office(("COMPLETED",))
    key = run.key_of(run.parse(["--live", "--logs", str(tmp_path / "logs"), "B01"]), "B01", "k-exaone", 1, 0)
    s = session.Session("지난", session.FOLDER, data=str(desk.data))
    s.asks(key, "B01", 1)
    s.save(status="FAILED", process_id=4, process_started=1.0)
    now = mine(desk)
    session.recover(now, desk, run.end)  # 만들어지지 않은 것을 확인했다
    now.save(status="COMPLETED")
    desk.tasks[key] = desk._new("PAUSED_BUDGET", "BUDGET_DAILY")
    with pytest.raises(SystemExit, match="t0"):
        live(desk, "B01")
    assert desk.cancelled == []


def test_a_refused_task_is_not_waited_for(live):
    """비서가 거절했으면 작업이 없다. 취소할 것이 생기기를 오래 기다리지 않는다."""
    desk = Office()
    ask = desk.call
    desk.call = lambda path, *a, **kw: refuse() if path == "/api/tasks" else ask(path, *a, **kw)

    def refuse():
        raise SystemExit("비서가 거절했습니다")

    began = time.time()
    with pytest.raises(SystemExit, match="거절"):
        live(desk, "B01")
    assert time.time() - began < 5 and desk.asked.count("cancel") == 0


def test_cancelling_a_task_that_is_already_over_does_not_stop_the_run(live, capsys):
    """같은 명령을 그대로 다시 치면 지난번에 취소한 번호가 또 온다. 비서는 끝난 작업의 취소를 거절한다."""
    desk = Office(("COMPLETED",), users_work="COMPLETED")
    ask = desk.call

    def call(path, *a, **kw):
        if path.endswith("/cancel"):
            raise SystemExit("비서가 거절했습니다: 이미 끝난 작업입니다.")
        return ask(path, *a, **kw)

    desk.call = call
    assert live(desk, "--cancel", "t0", "B01") == 0 and "이미 끝난" in capsys.readouterr().out


def test_the_name_is_written_before_the_task_is_made(live):
    """만든 다음에 적으면 그 사이에 꺼졌을 때 주인 없는 작업이 된다."""
    seen = []
    desk = Office(("COMPLETED",))
    ask = desk.call

    def call(path, body=None, method=None, key=""):
        if path == "/api/tasks":
            seen.append(latest()["tasks"][key])
        return ask(path, body, method, key)

    desk.call = call
    live(desk, "B01")
    assert seen == [{"id": None, "open": True, "by_tool": False}]


def test_repeating_a_linked_test_says_what_it_may_cost(monkeypatch, tmp_path, capsys):
    """B04 를 이어 하려고 통과한 B03 을 다시 할 때는 돈이 더 든다. 얼마쯤인지 먼저 말하고 성적과 따로 적는다."""
    model = "claude-haiku-5-5"
    book = run.Book(tmp_path / "live.jsonl")
    for c, cost in (("B03", 1_700), ("B04", 2_300)):
        book.add(row(c, model, True, place="windows", micro=cost, effort="medium"))
    a = run.parse(["--place", "windows", "--model", model, "B03", "B04", "B05"])
    again = run.linked([(c, 1) for c in a.cases], [("B05", 1)], book, model, a, "medium")
    said = run.extra(again, book, model, a, "medium")
    assert "B03, B04" in said and "$0.004000" in said and "성적에는 넣지 않" in said
    assert run.extra(set(), book, model, a, "medium") == ""


def test_someone_reading_the_record_does_not_break_the_run():
    """Windows 에서는 다른 프로그램이 읽는 동안 파일을 바꿀 수 없다. 백신이나 편집기가 잠깐 열어도 시험은 계속된다."""
    s = session.Session("이번", session.FOLDER)
    with (session.FOLDER / "이번.json").open(encoding="utf-8") as f:
        threading.Timer(0.3, f.close).start()
        s.asks("bench-B01", "B01", 1)
    assert record("이번")["case"] == "B01"


def test_a_task_is_not_left_alone_when_the_record_cannot_be_written(live, monkeypatch):
    """디스크가 차서 적지 못해도, 이미 맡긴 작업은 취소하고 끝낸다. 유료 모델이면 보는 사람 없이 돈이 나간다."""
    desk, write = Office(("RUNNING",)), session._write

    def full(folder, about):
        if any(t["id"] for t in about["tasks"].values()):
            raise OSError("디스크가 가득 참")
        write(folder, about)

    monkeypatch.setattr(session, "_write", full)
    with pytest.raises(OSError, match="디스크"):
        live(desk, "B01")
    assert len(desk.cancelled) == len(desk.tasks) == 1


# ── 정말로 껐다 켜기 ─────────────────────────────────────────

DRIVER = """
import sys
from pathlib import Path
root, lock, home, *argv = sys.argv[1:]
sys.path.insert(0, root)
from demo.benchmark import run, session
home = Path(home)
run.studio.LOCK, session.FOLDER = lock, home / "sessions"
def studio_bot():
    bot, p = run.start_mock(home)
    return bot, [p.stdin.close, lambda: p.wait(15)]
run.studio_bot = studio_bot
sys.exit(run.main(["--live", "--place", "windows", "--allow-mouse", "--logs", str(home / "logs"), *argv]))
"""


def test_a_run_killed_midway_is_finished_by_the_next_one(tmp_path):
    """도구를 강제로 끄고 다시 켠다. 비서, DB, 잠금, 기록은 진짜이고 모델과 PC 만 가짜다."""
    lock, plan = f"Local\\CAVLET-test-{uuid4()}", ["B01", "B03", "B14"]
    cmd = [sys.executable, "-X", "utf8", "-c", DRIVER, str(ROOT), lock, str(tmp_path), *plan]
    log, records = tmp_path / "logs/live.jsonl", tmp_path / "sessions"

    def told():
        return session.records(records)[::-1]

    def wait_for(done):
        until = time.time() + 60
        while not done():
            assert time.time() < until and first.poll() is None, (tmp_path / "out.txt").read_text("utf-8")
            time.sleep(0.05)

    with (tmp_path / "out.txt").open("w", encoding="utf-8") as out:
        first = subprocess.Popen(cmd, stdout=out, stderr=out)
        wait_for(told)  # 잠금을 잡았다
        second = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert second.returncode == 1 and "이미 돌고" in second.stderr and len(told()) == 1
        wait_for(lambda: log.exists() and any(t["id"] and t["open"] for t in told()[0]["tasks"].values()))
        real = psutil.Process(first.pid).children(recursive=True)
        first.kill()
        psutil.wait_procs([psutil.Process(p.pid) for p in real if p.is_running()], 20)
        first.wait(10)
    cut = told()[0]
    assert cut["status"] == "RUNNING"  # 끝을 적을 틈이 없었다

    done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=100)
    assert done.returncode == 0, done.stdout + done.stderr
    rows = [json.loads(x) for x in log.read_text("utf-8").splitlines()]
    assert [r["case"] for r in rows if r["ok"] and not r["void"]] == plan, done.stdout  # 끝난 시험은 한 번씩만 했다
    assert [r["case"] for r in rows if r["void"]] == [cut["case"]] and len(rows) == 4
    before, after = told()
    assert (before["status"], after["status"], after["continues"]) == ("INTERRUPTED", "COMPLETED", cut["run_id"])
    assert not any(t["open"] for s in (before, after) for t in s["tasks"].values())
