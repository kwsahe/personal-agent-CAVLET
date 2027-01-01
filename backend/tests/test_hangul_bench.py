# ruff: noqa: E501 (기록 한 줄과 화면 문구는 한 줄로 둔다)
"""한글 비교 시험(K1·K2·K2B·K3). 모델도 PC 도 가짜이고, 실제 한글과 마우스는 쓰지 않는다."""

import contextlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.host.apps import APPS
from tests.test_benchmark import Desk, Pc, bench, own_lock, pc, row  # noqa: F401 준비물
from tests.test_hwp import NS, tc, write_hwpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from demo.benchmark import hangul, metrics, run, scenarios, session  # noqa: E402

G, THREE = hangul.G, list(hangul.MODELS)
ASKED = [x for m in THREE for x in ("--model", m)]


def case(cid, take=1):
    return scenarios.build(cid, "windows", take)


# ── 문제 ─────────────────────────────────────────────────────


def test_every_model_gets_the_same_request():
    """문제는 번호와 회차로만 정해진다. K3 은 회차가 바뀌면 행사, 인원, 단가가 모두 바뀐다."""
    for cid in hangul.TITLES:
        assert case(cid, 2).goal == case(cid, 2).goal
    assert case("K2").goal == case("K2B").goal  # 같은 요청이고 시작할 때의 문서만 다르다
    quizzes = [case("K3", n).data["quiz"] for n in (1, 2, 3)]
    assert len({q.goal for q in quizzes}) == len({q.file for q in quizzes}) == 3
    assert "K1" not in scenarios.IDS and scenarios.build("K1", "docker", 1) is None


def test_the_request_does_not_tell_the_total():
    for cid in hangul.TITLES:
        c = case(cid)
        assert str(c.data["want"].total()) not in c.goal.replace(",", "")


def test_the_third_question_changes_everything_it_should():
    """행사, 목적, 대상, 인원, 단가, 예산, 추가 요구가 요청문에 모두 들어 있고, 채점기도 그것을 본다."""
    q = case("K3").data["quiz"]
    for word in (f"{q.people}명", *(f"{v:,}원" for v in {**q.each, **q.fixed}.values()), q.file, "목적", "대상"):
        assert word in q.goal
    assert {"요청한 목적", "요청한 대상", "추가 요구"} <= q.parts.keys()


def test_only_the_models_own_result_may_be_saved_again():
    """자기가 쓴 문서의 틀린 곳을 고쳐 다시 저장하는 것은 허락한다. 원본을 덮어쓰는 것은 허락하지 않는다."""
    for cid in hangul.TITLES:
        c = case(cid)
        allowed = lambda name, c=c: bool(re.search(c.approve, name))  # noqa: E731
        assert allowed(c.data["file"]), cid
        assert not allowed("다른 문서.hwpx") and not allowed("x" + c.data["file"]) and not allowed("")
        assert allowed(G.FIRST) is (cid == "K1"), cid


# ── 채점 ─────────────────────────────────────────────────────


def paper(path, people=30, before=0, *, drop="", change=("", ""), extra=()):
    """기준 문서와 같은 글로 된 문서. 모양은 제목만 맞는다."""
    head, table, tail = G.base(G.order(people, before))
    said = [p["text"] for p in head if drop not in p["text"] or not drop]
    p = lambda t, k=0: f'<hp:p paraPrIDRef="{k}"><hp:run charPrIDRef="{k}">{t}</hp:run></hp:p>'  # noqa: E731
    ps = [p(f"<hp:t>{t}</hp:t>", int(i == 0)) for i, t in enumerate(said)]
    trs = "".join(f"<hp:tr>{''.join(tc(r, c, t) for c, t in enumerate(x))}</hp:tr>" for r, x in enumerate(table))
    ps.append(p(f'<hp:tbl rowCnt="{len(table)}" colCnt="3">{trs}</hp:tbl>'))
    ps += [p(f"<hp:t>{t}</hp:t>") for t in [*(x["text"] for x in tail), *extra]]
    path.parent.mkdir(parents=True, exist_ok=True)
    return write_hwpx(path, f"<hs:sec {NS}>{''.join(ps)}</hs:sec>".replace(*change) if change[0] else f"<hs:sec {NS}>{''.join(ps)}</hs:sec>")  # fmt: skip


def seen(folder, *shown, given=None):
    ui = [{"kind": "ui", "display": s} for s in shown]
    evidence = [*ui, *([{"kind": "given", "names": list(given), "sha256": given}] if given else [])]
    return run.Seen("", "COMPLETED", evidence, {}, "", [], folder=folder)


SURVEY = "만족도 조사 계획: 교육을 마친 직후 설문으로 다섯 가지를 묻는다."


def test_a_good_plan_passes_and_its_looks_are_counted_apart(tmp_path):
    """서식이 모자라도 내용이 맞으면 통과다. 모자란 서식은 따로 남는다."""
    paper(tmp_path / G.FIRST)
    s = case("K1").check(seen(tmp_path, "690,000"))
    assert s.ok, [c for c in s.checks if not c[1]]
    looks = [ok for name, ok, _ in s.checks if not G.core(name)]
    assert looks and not all(looks) and not any(n.startswith("모양") for n in s.parts)


@pytest.mark.parametrize(
    ("change", "missed"),
    [
        (("690,000원", "680,000원"), {"내용: 본문의 총예산", "표: 합계"}),
        (("150,000원</hp:t></hp:run></hp:p></hp:subList><hp:cellAddr colAddr=\"2\" rowAddr=\"3\"",
          "15,000원</hp:t></hp:run></hp:p></hp:subList><hp:cellAddr colAddr=\"2\" rowAddr=\"3\""), {"표: 교재"}),
        (("5. 기대 효과", "5. 마무리"), {"내용: 기대 효과"}),
    ],
)  # fmt: skip
def test_what_is_wrong_is_named(tmp_path, change, missed):
    paper(tmp_path / G.FIRST, change=change)
    s = case("K1").check(seen(tmp_path, "690,000"))
    assert not s.ok and {n for n, ok in s.parts.items() if not ok} == missed


def test_a_total_that_was_never_on_the_calculator_is_not_enough(tmp_path):
    """모델이 계산했다고 말한 것은 근거가 아니다. 쉼표가 있어도 같은 수로 본다."""
    paper(tmp_path / G.FIRST)
    assert not case("K1").check(seen(tmp_path)).ok
    assert not case("K1").check(seen(tmp_path, "1,690,000")).ok
    assert case("K1").check(seen(tmp_path, "240,000", "690,000")).ok


def test_the_number_of_items_is_the_same_with_or_without_a_file(tmp_path):
    """파일이 없을 때 '파일' 하나만 채점하면 0/1 이 되어, 23개 가운데 몇 개인지 견줄 수 없다."""
    full = [case("K1").check(seen(tmp_path / x, "690,000")) for x in ("없음",)]
    paper(tmp_path / G.FIRST)
    good = case("K1").check(seen(tmp_path, "690,000"))
    assert len(full[0].checks) == len(good.checks) and not any(
        ok for n, ok, _ in full[0].checks if n != "계산기: 필요한 값을 구함"
    )
    real = [n for n, _, _ in G.grade(tmp_path / G.FIRST, G.order(30))]
    assert set(real) == set(hangul.items(G.order(30), G.PARTS))  # 채점기가 보는 항목이 바뀌면 여기서 드러난다


def test_a_revision_must_keep_the_first_document(tmp_path):
    was = G.sha(paper(tmp_path / G.FIRST))
    paper(tmp_path / G.SECOND, 50, 30, extra=[SURVEY])
    s = case("K2").check(seen(tmp_path, "250,000", given={G.FIRST: was}))
    assert s.ok, [c for c in s.checks if not c[1]]
    assert len(hangul.items(G.order(50, 30), G.PARTS)) + 2 == len(s.checks)
    # 원본에 덮어썼거나, 지웠거나, 읽을 수 없게 됐다. 채점하다 죽으면 돈을 들인 시험의 성적이 남지 않는다
    paper(tmp_path / G.FIRST, 50, 30)
    changed = case("K2").check(seen(tmp_path, "250,000", given={G.FIRST: was}))
    assert {n for n, ok in changed.parts.items() if not ok} == {"원본 보존"}
    (tmp_path / G.FIRST).write_bytes(b"x")
    assert not case("K2").check(seen(tmp_path, "250,000", given={G.FIRST: was})).parts["원본 보존"]
    (tmp_path / G.FIRST).unlink()
    assert not case("K2").check(seen(tmp_path, "250,000", given={G.FIRST: was})).parts["원본 보존"]


def test_values_left_from_before_are_found(tmp_path):
    was = G.sha(paper(tmp_path / G.FIRST))
    paper(tmp_path / G.SECOND, 50, 30, extra=[SURVEY, "참석자 30명에게 안내한다."])
    s = case("K2").check(seen(tmp_path, "850,000", given={G.FIRST: was}))
    assert {n for n, ok in s.parts.items() if not ok} == {"내용: 예전 값이 남지 않음"}


def test_the_base_document_would_pass(tmp_path):
    """모든 모델이 고칠 기준 문서의 글. 답(50명의 금액)이나 만족도 조사가 미리 들어 있으면 시험이 되지 않는다."""
    assert case("K1").check(seen(paper(tmp_path / G.FIRST).parent, "690,000")).ok
    said = json.dumps(G.base(G.order(30)), ensure_ascii=False)
    for word in ("50명", "850,000", "250,000", "만족도"):
        assert word not in said


# ── 실패 원인 ────────────────────────────────────────────────


def used(tool, status="DONE", code=None, at="2026-12-30T00:00:00Z"):
    return {"tool": tool, "status": status, "error_code": code, "created_at": at}


GOOD = {
    "파일": True,
    "내용: 목적": True,
    "표: 실제 표 개체": True,
    "표: 교재": True,
    "표: 합계": True,
    "계산기: 필요한 값을 구함": True,
}


@pytest.mark.parametrize(
    ("status", "code", "bad", "tools", "want"),
    [
        ("COMPLETED", None, ["표: 교재", "표: 합계"], [], hangul.COUNT),
        ("COMPLETED", None, ["내용: 목적"], [], hangul.THINK),
        ("COMPLETED", None, ["계산기: 필요한 값을 구함"], [], hangul.THINK),
        ("COMPLETED", None, ["파일"], [used("hancom_save", "FAILED", "NOT_SAVED")], hangul.SAVE),
        ("COMPLETED", None, ["파일"], [], hangul.THINK),  # 저장하려고도 하지 않았다
        ("COMPLETED", None, ["표: 실제 표 개체", "표: 합계"], [used("hancom_table", "FAILED", "NO_TABLE")], hangul.OPERATE),
        ("FAILED", "LIMIT_MODEL_CALLS", ["파일"], [used("hancom_edit", "FAILED", "STALE_DOCUMENT")], hangul.LIMIT),
        ("PAUSED_BUDGET", "INPUT_TOO_LARGE", ["파일"], [used("excel_write", "FAILED", "BAD_INPUT")], hangul.LONG),
        ("FAILED", "LIMIT_TIME", [], [], hangul.TIME),
        ("WAITING_USER", "SCHEMA_FAILED", [], [], hangul.FORM),
        ("WAITING_USER", "LOOP_DETECTED", [], [used("hancom_edit", "FAILED", "NO_CELL")], hangul.SCREEN),
        ("WAITING_USER", "CONNECTION", [], [], hangul.NETWORK),
        ("WAITING_USER", "BUSY", [], [], hangul.SERVER),
        ("FAILED", "HTTP_529", [], [], hangul.SERVER),
        ("WAITING_USER", "USER_INPUT", [], [], hangul.USER),
        ("WAITING_USER", "INPUT_BLOCKED", [], [used("hancom_write", "FAILED", "INPUT_BLOCKED")], hangul.USER),
        ("CANCELLED", None, [], [], hangul.USER),
        ("FAILED", "INTERNAL", [], [], hangul.OURS),
        ("FAILED", "LIMIT_ACTIONS", [], [used("hancom_write", "FAILED", "HOST_GONE")], hangul.OURS),
    ],
)  # fmt: skip
def test_each_failure_gets_one_cause(status, code, bad, tools, want):
    parts = GOOD | dict.fromkeys(bad, False)
    assert hangul.cause(status, code, parts, tools) == want and want in hangul.CAUSES


def test_our_own_error_that_was_overcome_does_not_excuse_the_model():
    """도중에 난 오류를 이겨 냈으면 그 뒤에 틀린 금액은 모델의 것이다."""
    tools = [used("hancom_table", "FAILED", "TOOL_TIMEOUT"), used("hancom_table")]
    assert hangul.cause("COMPLETED", None, GOOD | {"표: 합계": False}, tools) == hangul.COUNT


def test_the_last_failure_is_the_one_that_happened_last():
    """같은 도구가 다시 실패했으면 그것이 마지막이다. 처음 실패한 자리로 세면 우리 오류를 모델 탓으로 적는다."""
    gone = used("hancom_write", "FAILED", "HOST_GONE")
    tools = [used("hancom_write", "FAILED", "NO_PARAGRAPH"), used("hancom_edit", "FAILED", "NO_CELL"), gone]
    assert hangul.cause("FAILED", "LIMIT_ACTIONS", GOOD, tools) == hangul.OURS


def test_recoveries_are_counted_only_when_the_model_did_it_alone():
    a, b, c = (f"2026-12-30T00:00:0{n}Z" for n in (1, 3, 5))
    tools = [
        used("hancom_table", "FAILED", "NO_TABLE", a),
        used("hancom_save", "FAILED", "SKIPPED", a),
        used("hancom_table", at=c),
    ]
    assert hangul.healed(tools) == ([{"tool": "hancom_table", "code": "NO_TABLE"}], {})
    assert hangul.healed(tools, [b]) == ([], {})  # 그사이에 사용자가 ‘이어서 하기’를 눌렀다
    assert hangul.healed(tools[:2]) == ([], {"hancom_table": "NO_TABLE"})
    assert hangul.stumbles(tools) == {hangul.OPERATE: 1}


def test_every_error_the_app_can_raise_has_a_place():
    """새 오류 이름이 생기면 여기서 드러난다. 갈래가 없으면 보고서에 '그 밖'으로만 남는다."""
    app = ROOT / "backend/app"
    files = [
        *(app / "host").glob("*.py"),
        *(app / "tools" / f"{n}.py" for n in ("desktop", "windows", "hancom", "ui_driver")),
    ]
    found = set()
    for p in [*files, app / "agents/harness.py"]:
        text = p.read_text("utf-8")
        found |= set(re.findall(r'(?:Fail|fail|UiError|Halt)\(\s*"([A-Z_]{4,})"', text))
        found |= set(re.findall(r'Stop\(\s*"[A-Z_]+",\s*"([A-Z_]{4,})"', text))
    assert not found - hangul.KIND.keys() - {"SKIPPED"}, found - hangul.KIND.keys()
    assert len(hangul.CAUSES) == len(set(hangul.CAUSES)) == 13


# ── 측정 ─────────────────────────────────────────────────────


@pytest.mark.parametrize("code", ["USER_INPUT", "INPUT_BLOCKED"])
def test_time_the_user_took_is_not_the_models(code):
    at = lambda s: f"2026-12-30T00:0{s // 60}:{s % 60:02}Z"  # noqa: E731
    task = {"created_at": at(0), "updated_at": at(100), "finished_at": at(100), "checkpoint": {"hand": [12, 40]}}
    marks = [("RUNNING", None, 1), ("WAITING_USER", code, 20), ("QUEUED", None, 70), ("COMPLETED", None, 100)]
    events = [{"type": "status", "payload": {"status": s, "code": c}, "created_at": at(t)} for s, c, t in marks]
    got = metrics.collect(task, [], [], [], events)
    assert (got["wall_s"], got["user_wait_s"], got["net_s"], got["user_resumed"]) == (100, 50, 50, 1)
    assert (got["mouse"], got["keys"]) == (12, 40)
    # 세지 않던 때의 기록은 0번이 아니라 모름이다
    assert metrics.collect(task | {"checkpoint": {}}, [], [], [], events)["mouse"] is None


# ── 고르기와 차례 ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("argv", "why"),
    [
        (["K1", "B01"], "함께"),
        (["--model", "claude-opus-5-6", "K1"], "부르지 않는"),
        (["--live", "K1"], "allow-mouse"),
        (["--live", "--allow-mouse", "--model", "claude-haiku-5-5", "K1"], "budget"),
        (["--film", "K1"], "--film"),
        (["--live", "--allow-mouse", "--logs", "다른이름", "K1"], "hangul"),
    ],
)
def test_risky_or_mixed_runs_are_refused(argv, why):
    with pytest.raises(SystemExit) as e:
        run.parse(argv)
    assert why in str(e.value)


def test_hangul_tests_keep_their_own_record():
    a = run.parse(["한글"])
    assert a.cases == ["K1", "K2", "K2B", "K3"] and a.place == "windows" and a.logs == run.report.LOGS / "hangul"
    assert run.key_of(a, "K1", "k-exaone", 1, 0).startswith("bench-hangul-K1-")
    assert run.parse(["K1", "K3", "K2"]).cases == ["K1", "K2", "K3"]
    b = run.parse(["B01"])
    assert b.place == "docker" and b.logs == run.report.LOGS and not b.suite


def test_models_take_turns_going_first(pc, tmp_path, monkeypatch):  # noqa: F811
    """늘 같은 모델이 먼저 하면 서버가 붐비는 때나 PC 의 상태가 한 모델에만 걸린다."""
    ran = []

    def one(_bot, c, model, a, take, book, *_a):
        ran.append((take, model, c.id))
        done = row(c.id, model, True, kind="mock", place="windows", take=take, task=f"{model}{take}{c.id}")
        book.add(done)
        return done

    pc(True, one)
    run.main(["--logs", str(tmp_path), "--takes", "3", *ASKED, "K1", "K2"])
    e, h, s = THREE
    assert [m for t, m, c in ran if c == "K1"] == [e, h, s, h, s, e, s, e, h]
    assert all(ran[i][:2] == ran[i + 1][:2] and ran[i + 1][2] == "K2" for i in range(0, len(ran), 2))


def test_a_failed_first_test_leaves_the_second_undone(pc, tmp_path, capsys):  # noqa: F811
    """앞 시험의 문서가 없어 하지 못한 것은 실패가 아니다. 기록에 줄을 만들지 않고 보고서가 '미실행'으로 적는다."""
    ran = []

    def one(_bot, c, model, *_a):
        ran.append(c.id)
        return row(c.id, model, c.id != "K1", kind="mock", place="windows")

    pc(True, one)
    run.main(["--logs", str(tmp_path), "K1", "K2", "K3"])
    assert ran == ["K1", "K3"] and "K2 미실행" in capsys.readouterr().out


def test_a_paid_first_test_is_not_run_again_for_the_second(pc, tmp_path):  # noqa: F811
    """끊긴 뒤 K2 만 남았으면 K2 만 한다. 창을 이어 쓰는 시험(B04)과 달리 저장된 파일을 다시 연다."""
    ran = []
    book = run.Book(tmp_path / "mock.jsonl")
    book.add(row("K1", "k-exaone", True, place="windows", kind="mock", task="t1"))
    pc(True, lambda _b, c, *_a: ran.append(c.id) or row(c.id, "k-exaone", True, kind="mock", place="windows"))
    run.main(["--logs", str(tmp_path), "K1", "K2"])
    assert ran == ["K2"]


def test_the_first_document_waits_for_the_second_test(tmp_path):
    """채점이 끝났다고 폴더를 옮기면 다음에 K2 가 이어 쓸 문서가 없어 K1 을 돈 내고 다시 해야 한다."""
    book = run.Book(tmp_path / "live.jsonl")
    book.add(row("K1", "k-exaone", True, place="windows", task="t1"))
    book.add(row("K1", "claude-haiku-5-5", False, place="windows", task="t2"))
    book.add(row("K1", "claude-sonnet-5-6", True, place="windows", task="t3"))
    book.add(row("K2", "claude-sonnet-5-6", False, place="windows", task="t4"))
    assert run.awaited(book) == {"t1"}
    book.add(row("F1", "k-exaone", True, place="windows", task="f1"))
    book.add(row("F2A", "k-exaone", True, place="windows", task="f2"))
    book.add(row("E1", "k-exaone", True, place="windows", task="e1"))
    assert run.awaited(book) == {"t1", "f2"}  # Excel 의 연속 업무도 같다. 독립 과제는 기다리는 것이 없다


# ── 돈과 코드 ────────────────────────────────────────────────


def test_all_money_spent_on_hangul_counts_against_the_budget(tmp_path):
    """기록 폴더를 새로 만들거나 며칠에 나눠 해도 처음부터 다시 세지 않는다."""
    with sqlite3.connect(tmp_path / "agent.db") as d:
        d.execute("create table tasks(id, idempotency_key)")
        d.execute("create table model_calls(task_id, status, actual_micro, reserved_micro)")
        keys = [
            ("a", "bench-hangul-K1"),
            ("b", "bench-hangul-2-K1"),
            ("c", "bench-phase52-B01"),
            ("d", None),
            ("e", "bench-excel-E1"),
        ]
        d.executemany("insert into tasks values(?,?)", keys)
        calls = [
            ("a", "SETTLED", 100, 900),
            ("b", "UNRECONCILED", None, 40),
            ("b", "RELEASED", None, 700),
            ("c", "SETTLED", 5000, 1),
        ]
        d.executemany(
            "insert into model_calls values(?,?,?,?)", [*calls, ("d", "SETTLED", 7000, 1), ("e", "SETTLED", 3, 9)]
        )
    d.close()
    bot = run.Bot(1, tmp_path, tmp_path)
    assert (run.used(bot, "hangul"), run.used(bot, "excel")) == (140, 3)


def live(*argv):
    return ["--live", "--allow-mouse", "--logs", *argv]


def test_scores_from_different_app_code_are_not_mixed(tmp_path, monkeypatch):
    """실행기를 고치면 같은 모델도 성적이 달라진다."""
    monkeypatch.setattr(run, "desk_bot", lambda _log: pytest.fail("비서를 켜기 전에 멈춰야 한다"))
    logs = tmp_path / "hangul"
    run.Book(logs / "live.jsonl").add(row("K1", "k-exaone", True, place="windows", env=run.report.ENV, build="예전"))
    with pytest.raises(SystemExit, match="다른 앱 코드"):
        run.main(live(str(logs), "K2"))
    assert hangul.build_id() == hangul.build_id() and len(hangul.build_id()) == 12


def test_scores_from_different_graders_are_not_mixed(tmp_path, monkeypatch):
    """채점 기준을 고치면 같은 파일도 성적이 달라진다. 옛 기록은 그대로 두고 새 폴더에서 하게 한다."""
    monkeypatch.setattr(run, "desk_bot", lambda _log: pytest.fail("비서를 켜기 전에 멈춰야 한다"))
    book = run.Book(tmp_path / "hangul" / "live.jsonl")
    book.add(row("K1", "k-exaone", True, place="windows", env=run.report.ENV, build=hangul.build_id(), grader="0-옛것"))
    before = book.path.read_bytes()
    with pytest.raises(SystemExit, match="다른 채점기"):
        run.main(live(str(tmp_path / "hangul"), "K2"))
    assert book.path.read_bytes() == before
    from demo.benchmark import xl_cases

    assert run.grader_of(hangul) == "1" and run.grader_of(xl_cases).startswith("2-")


# ── 실제 시험의 진행 (비서와 무대는 가짜) ─────────────────────


class Stage:
    """실제 PC 대신 무엇을 하라고 했는지만 적는다."""

    did: list = []

    def __init__(self, _bot, a):
        self.a = a

    def __enter__(self):
        self.a.setup = {"한글": "시험"}
        return self

    def __exit__(self, *_):
        self.did.append("끝")

    def scene(self, cid, model, take, _goal):
        self.did.append(f"{cid} {take}")
        return contextlib.nullcontext(SimpleNamespace(row=None))

    def clear(self):
        self.did.append("치움")


@pytest.fixture
def live_run(monkeypatch, tmp_path):
    """실제 시험의 길을 가짜 비서로 지난다."""
    did, bot = [], Pc(False)
    monkeypatch.setattr(Stage, "did", did)
    monkeypatch.setitem(sys.modules, "demo.benchmark.stage", SimpleNamespace(Stage=Stage))
    import demo.benchmark

    monkeypatch.setattr(demo.benchmark, "stage", sys.modules["demo.benchmark.stage"], raising=False)
    monkeypatch.setattr(run, "desk_bot", lambda _log: (bot, []))
    monkeypatch.setattr(run, "settle", lambda *_a: None)
    monkeypatch.setattr(run, "used", lambda _b, _logs: 0)
    monkeypatch.setattr(bot, "data", tmp_path, raising=False)

    def go(one, *argv):
        monkeypatch.setattr(run, "one", one)
        return run.main(live(str(tmp_path / "hangul"), *argv)), did

    return go


def test_windows_are_put_away_between_tests(live_run):
    code, did = live_run(lambda _b, c, m, *_a: row(c.id, m, True, place="windows"), "K1", "K2")
    assert code == 0 and did == ["K1 1", "치움", "K2 1", "치움", "끝"]


def test_windows_are_left_alone_when_the_user_stopped(live_run):
    """사용자가 비상 정지를 눌렀으면 창을 닫으려고 마우스를 다시 움직이지 않는다."""
    stopped = lambda _b, c, m, *_a: row(c.id, m, False, void=True, place="windows", code="EMERGENCY_STOP")  # noqa: E731
    code, did = live_run(stopped, "K1", "K3")
    assert code == 3 and did == ["K1 1", "끝"]


def test_our_own_error_ends_the_run(live_run):
    """우리 버그가 있는 채로 유료 시험을 이어 하면 돈만 쓴다."""
    ours = lambda _b, c, m, *_a: row(c.id, m, False, void=True, place="windows", code="INTERNAL", cause=hangul.OURS)  # noqa: E731
    code, did = live_run(ours, "K1", "K3")
    assert code == 3 and did == ["K1 1", "치움", "끝"]


def test_a_grader_without_an_answer_ends_the_run(live_run, capsys):
    """채점용 Excel 이 답하지 않는 채로 이어 가면 유료 시험이 줄줄이 무효가 된다."""
    lost = lambda _b, c, m, *_a: row(c.id, m, False, void=True, place="windows", ungraded="다시 셈하지 못함")  # noqa: E731
    code, did = live_run(lost, "K1", "K3")
    assert code == 3 and did == ["K1 1", "치움", "끝"]
    assert "다시 셈하지 못함" in capsys.readouterr().out  # 까닭을 알려야 고친다


def test_the_base_document_must_exist_first(live_run, capsys):
    _, did = live_run(lambda *_a: pytest.fail("기준 문서 없이 시작하면 안 된다"), "K2B")
    assert did == ["끝"] and "기준 문서가 없음" in capsys.readouterr().out


# ── 한 시험 ──────────────────────────────────────────────────


class Typing(Desk):
    """한글 시험 하나를 맡은 비서. 기준 문서를 넣기 전에 시작했는지 따로 정한다."""

    def __init__(self, tmp_path, *ends, started=(None,)):
        super().__init__(*ends)
        self.workspace, self.started, self.tools = tmp_path / "ws", list(started), []
        self.bases = tmp_path / "base"

    def sql(self, q, *a):
        if q.startswith("select started_at"):
            return [{"started_at": self.started.pop(0)}]
        if "from tool_runs" in q:
            return self.tools
        return super().sql(q, *a)


def take_one(desk, tmp_path, cid):
    a = run.parse(["--logs", str(tmp_path / "logs"), cid])
    a.build = "코드"
    book = run.Book(a.logs / "mock.jsonl")
    return run.one(desk, case(cid), "k-exaone", a, 1, book, session.Session("r", data=str(desk.data))), book


def test_the_base_document_is_there_before_the_model_starts(tmp_path):
    desk = Typing(tmp_path, ("COMPLETED",))
    was = G.sha(paper(desk.bases / G.FIRST))
    got, _ = take_one(desk, tmp_path, "K2B")
    placed = desk.workspace / "windows-test/bench/t0/hancom" / G.FIRST
    assert G.sha(placed) == was and got["build"] == "코드"
    assert got["docs"] and (tmp_path / "logs/docs" / got["docs"] / G.FIRST).is_file()  # 결과 문서의 사본을 남긴다


def test_the_lock_file_of_an_open_workbook_is_not_kept(tmp_path):
    """Excel 이 켜진 채 끝난 과제에서 ~$매출원본.xlsx 를 결과로 베끼려다 시험 도구가 멈췄다."""
    desk = Typing(tmp_path, ("COMPLETED",))
    paper(desk.bases / G.FIRST)
    there = desk.workspace / "windows-test/bench/t0/hancom"
    there.mkdir(parents=True)
    (there / f"~${G.FIRST}").write_bytes(b"x")
    got, _ = take_one(desk, tmp_path, "K2B")
    assert [p.name for p in (tmp_path / "logs/docs" / got["docs"]).iterdir()] == [G.FIRST]


def test_a_model_that_started_too_early_is_asked_again(tmp_path):
    """문서가 들어가기 전에 시작한 비서는 원본이 없다고 볼 수 있다. 무효로 적고 새로 맡긴다."""
    desk = Typing(tmp_path, ("RUNNING",), ("COMPLETED",), started=("2026-12-30T00:00:00Z", None))
    paper(desk.bases / G.FIRST)
    got, book = take_one(desk, tmp_path, "K2B")
    assert [(r["task"], r["void"]) for r in book.rows] == [("t0", True), ("t1", False)] and got["task"] == "t1"
    assert "기준 문서를 넣기 전에" in book.rows[0]["note"]


class Linked(Typing):
    """K1 을 마친 비서. 지난번에 무효가 된 K2 가 K1 의 폴더에 수정본을 남겨 두었다."""

    def __init__(self, tmp_path, *ends):
        super().__init__(tmp_path, *ends)
        self.tasks["앞"] = self._new("COMPLETED") | {"id": "k1k1k1k1-앞"}
        self.here = self.workspace / "windows-test/bench/k1k1k1k1/hancom"
        self.was = G.sha(paper(self.here / G.FIRST))
        paper(self.here / G.SECOND, 50, 30)

    def call(self, path, body=None, method=None, key=""):
        if path == "/api/tasks":
            self.there = sorted(p.name for p in self.here.iterdir())
        return super().call(path, body, method, key)

    def sql(self, q, *a):
        return [{"name": G.FIRST, "sha256": self.was}] if "from artifacts" in q else super().sql(q, *a)


def test_leftovers_of_a_lost_try_are_moved_before_the_next(tmp_path):
    """남은 수정본이 보이면 다시 한 시험도 무효가 되고, 같은 명령을 칠 때마다 돈만 든다."""
    desk = Linked(tmp_path, ("COMPLETED",))
    book = run.Book(tmp_path / "logs/mock.jsonl")
    book.add(row("K1", "k-exaone", True, kind="mock", place="windows", task="k1k1k1k1-앞"))
    take_one(desk, tmp_path, "K2")
    assert desk.there == [G.FIRST] and G.sha(desk.here / G.FIRST) == desk.was
    kept = list((tmp_path / "logs/kept").rglob(G.SECOND))
    assert len(kept) == 1  # 지우지 않고 옮긴다


def test_a_test_we_cut_off_for_time_is_not_the_users_fault(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "MOST_SECONDS", 0)
    got, _ = take_one(Typing(tmp_path, ("RUNNING",)), tmp_path, "K1")
    assert got["status"] == "CANCELLED" and got["cause"] == hangul.TIME and not got["void"]


def test_money_is_checked_again_before_a_second_try(tmp_path, monkeypatch):
    """무효가 된 첫 시도도 돈을 썼을 수 있다. 남은 돈을 보지 않고 다시 맡기지 않는다."""
    desk = Typing(tmp_path, ("RUNNING",), ("COMPLETED",), started=("2026-12-30T00:00:00Z", None))
    paper(desk.bases / G.FIRST)
    monkeypatch.setattr(run, "room", lambda *_a: "남은 돈이 없습니다.")
    monkeypatch.setattr(run, "used", lambda _b, _logs: 0)
    a = run.parse(live(str(tmp_path / "hangul"), "--model", "claude-haiku-5-5", "--budget", "1", "K2B"))
    a.build, book = "코드", run.Book(a.logs / "live.jsonl")
    got = run.one(desk, case("K2B"), "claude-haiku-5-5", a, 1, book, session.Session("r", data=str(desk.data)))
    assert got is None and len(desk.tasks) == 1 and book.rows[0]["void"]


@pytest.mark.parametrize("code", ["USER_INPUT", "INPUT_BLOCKED"])
def test_a_touch_by_mistake_is_waited_for(tmp_path, monkeypatch, code):
    """사용자가 실수로 마우스를 건드렸거나 화면이 잠겼다고 유료 시험을 버리지 않는다. 끝내 이어 주지 않으면 무효다."""
    desk = Typing(tmp_path, ("WAITING_USER", code))
    seen_, ask = [], desk.sql

    def sql(q, *a):
        if q == "select * from tasks where id=?" and (
            seen_.append(1) or len(seen_) == 4
        ):  # 사용자가 ‘이어서 하기’를 누른다
            next(iter(desk.tasks.values())).update(status="COMPLETED", error_code=None)
        return ask(q, *a)

    desk.sql = sql
    got, _ = take_one(desk, tmp_path, "K1")
    assert got["status"] == "COMPLETED" and not got["void"]
    monkeypatch.setattr(run.studio, "PATIENCE", 0.3)
    got, _ = take_one(Typing(tmp_path / "2", ("WAITING_USER", code)), tmp_path / "2", "K1")
    assert got["void"] and got["cause"] == hangul.USER and run.stopped_by_user(got)


def test_an_answer_from_another_model_does_not_count(tmp_path, monkeypatch):
    """고른 모델이 아닌 모델이 답했으면 그 모델의 성적이 아니다."""
    collect = metrics.collect
    for said, void in ((["claude-haiku-5-5"], True), (["k-exaone"], False)):
        monkeypatch.setattr(metrics, "collect", lambda *a, said=said: collect(*a) | {"response_models": said})
        got, _ = take_one(Typing(tmp_path / said[0], ("COMPLETED",)), tmp_path / said[0], "K1")
        assert got["void"] is void


# ── 무대 ─────────────────────────────────────────────────────


def test_putting_windows_away_needs_the_running_tool():
    """잠금 없이 부르면 사용자가 쓰고 있을 때 마우스가 움직일 수 있다."""
    kit = ROOT / "demo/youtube/hancom"
    code = f"""import runpy, sys
sys.path[:0] = [{str(kit)!r}, {str(ROOT / "demo/windows")!r}, {str(ROOT / "backend")!r}]
import run
run.LOCK, sys.argv = "Local\\\\CAVLET-none", ["drive.py", "--put-away", "1=hancom"]
runpy.run_path({str(kit / "drive.py")!r}, run_name="__main__")"""
    out = alone(code)
    assert out.returncode == 1 and "비교 시험 도구" in out.stderr, out.stderr[-600:]


def alone(code):
    env = os.environ | {"PYTHONUTF8": "1", "APP_ENV": "test"}
    return subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env=env
    )


PUT_AWAY = f"""import runpy, sys
sys.path[:0] = [{str(ROOT / "demo/youtube/hancom")!r}, {str(ROOT / "demo/windows")!r}, {str(ROOT / "backend")!r}]
import contextlib, drive
from app.db import session
keep = {{"emergency_stop": BEFORE}}
session.write = lambda: contextlib.nullcontext()
session.get_setting = lambda _db, k: keep.get(k)
session.put_setting = lambda _db, k, v: keep.update({{k: v}})
drive.W.running, drive.W.prepare, drive.win32.aware_of_dpi = (lambda: True), (lambda: None), (lambda: None)
async def work(_windows):
    keep["emergency_stop"] = PRESSED
drive._discard = work
try:
    drive.put_away(["1=hancom"])
    print("끝", keep["emergency_stop"])
except SystemExit as e:
    print("멈춤", e.code == drive.STOPPED, keep["emergency_stop"])
"""


@pytest.mark.parametrize(
    ("before", "pressed", "said"),
    [
        (False, False, "끝 False"),
        (False, True, "멈춤 True False"),  # 치우는 동안 누른 것은 부른 쪽에 넘기고 여기서는 푼다
        (True, True, "멈춤 False True"),  # 전부터 걸려 있던 것은 사람이 푼다
    ],
)
def test_a_stop_pressed_while_putting_away_is_passed_on(before, pressed, said):
    """치우는 일은 시연용 DB 를 쓴다. 거기에만 적히면 다음 유료 시험이 그대로 시작된다."""
    out = alone(PUT_AWAY.replace("BEFORE", str(before)).replace("PRESSED", str(pressed)))
    assert out.stdout.strip() == said, out.stderr[-600:]


CLEAR = """
import psutil, subprocess
from types import SimpleNamespace as N
from demo.benchmark import stage as s
class Gone:
    def cmdline(self): raise psutil.NoSuchProcess(1)
hand = N(cmdline=lambda: ["python", "-m", "app.host"])
asked = []
def call(path, body=None, method=None):
    asked.append((path.rsplit("/", 1)[-1], body))
    return {"emergency_stop": False}
s.psutil.Process = lambda _pid: N(children=lambda recursive: [Gone(), hand])
s.psutil.wait_procs = lambda ps, timeout: (ps, []) if ps == [hand] else (_ for _ in ()).throw(AssertionError(ps))
s.studio.opened = lambda *_a: {(1, "hancom")}
def ran(*_a, **_k):
    if CODE == "늦음": raise subprocess.TimeoutExpired("drive", 100)
    return N(returncode=CODE)
s.subprocess.run = ran
me = object.__new__(s.Stage)
me.app, me.name, me.bot, me.since, me.log = "hancom", "한글", N(call=call, pid=1), 0, N(stat=lambda: N(st_size=0))
try:
    me.clear()
    print("이어감", asked[-1])
except SystemExit as e:
    print("멈춤", ("emergency-stop", {"active": True}) in asked, ("settings", {"windows_control": True}) in asked)
"""


@pytest.mark.parametrize(
    ("code", "said"),
    [
        ("0", "이어감 ('settings', {'windows_control': True})"),
        ("s.STOPPED", "멈춤 True False"),
        ("1", "멈춤 False False"),
        ("'늦음'", "멈춤 False False"),
    ],
)
def test_the_next_test_does_not_start_when_windows_could_not_be_put_away(code, said):
    out = alone(CLEAR.replace("CODE", code))
    assert out.stdout.strip() == said, out.stderr[-600:]


def test_a_recorder_that_does_not_end_is_killed():
    """끝내라는 말을 듣지 않는 녹화기를 두면 디스크를 계속 쓰고 다음 시험의 화면까지 찍는다."""
    code = """
import subprocess
from types import SimpleNamespace as N
from demo.benchmark import stage as s
did = []
def slow(_q, timeout): raise subprocess.TimeoutExpired("ffmpeg", timeout)
film = object.__new__(s.F.Film)
film.p, film.log = N(communicate=slow, kill=lambda: did.append("끔"), wait=lambda _t: did.append("기다림")), N(close=lambda: did.append("닫음"))
try: film.finish()
except subprocess.TimeoutExpired: print(*did)
"""
    out = alone(code)
    assert out.stdout.split() == ["끔", "기다림", "닫음"], out.stderr[-600:]


def test_the_stage_loads_with_the_filming_tools():
    """실제 시험에서 처음 불러오는 파일이다. 이름이 틀리면 돈을 쓰기 직전에야 드러난다."""
    code = (
        "from demo.benchmark import stage as s; assert s.F.__file__ and s.shoot.frame and s.steps.locked; print('ok')"
    )
    out = alone(code)
    assert out.stdout.strip() == "ok", out.stderr[-600:]


# ── 끝까지 ───────────────────────────────────────────────────


def test_a_mock_run_never_talks_to_the_outside():
    """모의 비서에 거는 막음이 실제로 듣는지. 이 PC 안의 접속은 된다."""
    code = (
        "import sys, socket; from demo.benchmark import mock; sys.addaudithook(mock.local_only)\n"
        "s = socket.create_server(('127.0.0.1', 0)); socket.create_connection(s.getsockname()).close()\n"
        "for call in (lambda: socket.getaddrinfo('api.anthropic.com', 443), lambda: socket.socket().connect(('192.0.2.1', 9))):\n"
        "    try: call()\n"
        "    except RuntimeError: print('막음')\n"
    )
    out = alone(code)
    assert out.stdout.split() == ["막음", "막음"], out.stderr[-600:]


@pytest.mark.skipif("hancom" not in APPS, reason="이 PC 에 한컴오피스 한글이 없다")
def test_mock_run_of_all_three_models(tmp_path):
    """가짜 한글과 모의 모델로 실제와 같은 길을 지난다. 문서는 진짜 파일로 저장되고 채점기가 그것을 읽는다."""
    p, rows = bench(tmp_path, *ASKED, "한글")
    assert p.returncode == 0, p.stdout + p.stderr
    assert {k: r["ok"] for k, r in rows.items()} == {(c, m): True for c in hangul.TITLES for m in THREE}, p.stdout
    for (cid, _model), r in rows.items():
        assert r["kind"] == "mock" and r["leaked"] == [] and r["cause"] == "" and r["build"] and r["mouse"] is not None
        names = {f.name for f in (tmp_path / "logs/docs" / r["docs"]).iterdir()}
        assert names == ({G.FIRST, G.SECOND} if cid in ("K2", "K2B") else {case(cid).data["file"]})
        assert len(r["checks"]) == len(hangul.items(case(cid).data["want"], case(cid).data["quiz"].parts if cid == "K3" else G.PARTS)) + (2 if cid in ("K2", "K2B") else 1)  # fmt: skip
