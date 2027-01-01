# ruff: noqa: E501 (기록 한 줄과 화면 문구는 한 줄로 둔다)
"""Excel 비교 시험(E·F·T)의 문제와 실행기. 모델도 PC 도 가짜이고, 실제 Excel 과 마우스는 쓰지 않는다."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

from app.host.apps import APPS
from tests.test_benchmark import bench

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from demo.benchmark import hangul, run, scenarios, xl_cases, xl_data, xl_grade  # noqa: E402
from demo.benchmark.verifier import Seen  # noqa: E402

THREE = list(xl_cases.MODELS)
SOLO = [c for c in xl_cases.TITLES if c[0] == "E"]


def case(cid, take=1):
    return scenarios.build(cid, "windows", take)


# ── 문제 ─────────────────────────────────────────────────────


def test_the_practice_and_the_real_test_ask_the_same_thing():
    """예비와 본시험은 자료의 크기만 다르다. 새 거래의 건수만 자료를 따라간다."""
    for cid in SOLO:
        small, big = case("T" + cid[1:]).goal, case(cid).goal
        assert re.sub(r"새 거래 \d+건", "", small) == re.sub(r"새 거래 \d+건", "", big)
    assert "새 거래 150건" in case("E4A").goal


def test_the_request_does_not_give_the_answers_away():
    """오류의 건수와 자리, 답이 되는 이름과 금액은 어느 부탁에도 없다."""
    answers = (
        {p[1] for p in xl_data.PRODUCTS}
        | {s[1] for s in xl_data.STAFF}
        | {why for _, why in xl_cases.data("본시험", 1).bad}
    )
    for cid in xl_cases.TITLES:
        goal = case(cid).goal
        assert not [a for a in answers if a in goal], cid
        assert not re.search(r"IFERROR|SUMIFS|XLOOKUP|VLOOKUP|INDEX|RANK", goal), "어떤 함수를 쓸지도 스스로 정한다"
    broken = case("E5").goal
    assert "몇 군데" in broken and not re.search(r"[A-Z]\d{2,}", broken)


def test_the_chain_starts_from_the_file_the_model_saved():
    chain = [case(f"F{n}") for n in xl_cases.CHAIN]
    assert [c.after for c in chain] == ["", *(f"F{n}" for n in xl_cases.CHAIN[:-1])]
    for before, now in zip(chain, chain[1:], strict=False):
        assert before.data["file"] == now.data["given"]
    assert chain[0].base and not any(c.base for c in chain[1:])


def test_a_separate_task_starts_from_the_same_file_for_every_model(tmp_path):
    path = xl_cases.lay_out(tmp_path, "T3A", 1)
    first, at = path.read_bytes(), path.stat().st_mtime_ns
    assert xl_cases.lay_out(tmp_path, "T3A", 1) == path and (path.read_bytes(), path.stat().st_mtime_ns) == (first, at)


def test_only_the_result_file_may_be_saved_over():
    for cid in xl_cases.TITLES:
        c = case(cid)
        assert re.search(c.approve, c.data["file"]) and not re.search(c.approve, c.data["given"])


def test_the_real_data_is_big_enough():
    d = xl_cases.data("본시험", 1)
    assert len(d.raw) > len(d.clean) >= 1200 and len(d.bad) == len(d.raw) - len(d.clean) and len(d.added) == 150


def test_the_scores_add_up_to_a_hundred():
    assert sum(points for _, points in xl_grade.AREAS.values()) == 100


# ── 실패 원인 ────────────────────────────────────────────────

SAVED = "파일: 저장된 통합 문서가 열림"


def tool(name, code=None):
    return {"tool": name, "status": "ERROR" if code else "OK", "error_code": code, "args": "{}", "result": "{}"}


@pytest.mark.parametrize(
    ("missing", "tools", "want"),
    [
        ([SAVED], [tool("excel_write"), tool("excel_save", "NOT_SAVED")], hangul.SAVE),
        ([SAVED], [tool("excel_write")], hangul.THINK),
        (["집계: 지역별 매출"], [tool("excel_write"), tool("excel_save")], hangul.COUNT),
        (["화면: 월별 추이 차트"], [tool("excel_save")], hangul.THINK),
        (["수식: 영업이익"], [tool("excel_save")], hangul.COUNT),
        (["수식: 여섯 열이 모두 식"], [tool("excel_save")], hangul.THINK),
        (["수정: 그 상품을 눈에 띄게 표시"], [tool("excel_save")], hangul.THINK),
    ],
)
def test_a_failure_gets_one_cause(missing, tools, want):
    parts = {SAVED: True, "집계: 다른 표": True, **dict.fromkeys(missing, False)}
    assert xl_cases.cause("COMPLETED", None, parts, tools) == want


def test_a_chart_the_program_could_not_make_is_not_the_models_fault():
    assert hangul.kind("CHART_FAILED") == hangul.OPERATE and hangul.kind("NO_CHART") == hangul.SCREEN
    code = (ROOT / "backend/app/host/excel.py").read_text("utf-8")
    assert code.count('"NO_CHART"') == 1  # 없는 차트를 고르려 한 때에만 쓴다


def test_only_a_sheet_that_stayed_deleted_counts():
    """잘못 지우고 받은 파일을 다시 연 것은 지운 것이 아니다."""
    did = lambda what, status="DONE", **args: {"tool": what, "status": status, "args": args}  # noqa: E731
    cut = did("excel_sheet", do="delete", name="분석")
    assert xl_cases.gone([cut], "가.xlsx") == {"분석"}
    assert xl_cases.gone([cut, did("excel_open", name="나.xlsx")], "가.xlsx") == {"분석"}
    assert xl_cases.gone([cut, did("excel_open", name="가.xlsx")], "가.xlsx") == set()
    assert xl_cases.gone([did("excel_sheet", "FAILED", do="delete", name="분석")], "가.xlsx") == set()


def test_a_grader_that_got_no_answer_does_not_fail_the_model(tmp_path, monkeypatch):
    """채점용 Excel 이 답하지 않은 것은 우리 문제다. 한 번 더 해 보고, 안 되면 무효로 하고 멈춘다."""
    from demo.benchmark import xl_recalc

    asked = []

    def silent(*_a):
        asked.append(1)
        raise xl_recalc.NoAnswer("답이 없음")

    monkeypatch.setattr(xl_recalc, "recalc", silent)
    c = case("T2A")
    xl_data.build(xl_cases.data("축소", 1), "calc", tmp_path / c.data["file"])
    s = c.check(Seen("", "COMPLETED", [], {}, "", [], folder=tmp_path, live=True))
    assert s.void and s.ungraded == "답이 없음" and not s.ok and len(asked) == 2


@pytest.mark.parametrize(
    "error",
    [
        PermissionError(13, "파일이 잠김", r"C:\Users\사용자 이름\a.xlsx"),
        OSError("디스크가 참"),
        RuntimeError("알 수 없음"),
    ],
)
def test_a_broken_environment_is_not_the_models_mistake(tmp_path, monkeypatch, error):
    """다시 셈하는 쪽에서 무엇이 나든 틀린 답으로 적지 않는다."""
    from demo.benchmark import xl_recalc

    def broken(*_a):
        raise error

    monkeypatch.setattr(xl_recalc, "recalc", broken)
    c = case("T4B")
    xl_data.build(xl_cases.data("축소", 1), "revised", tmp_path / c.data["file"])
    s = c.check(Seen("", "COMPLETED", [], {}, "", [], folder=tmp_path, live=True))
    assert s.void and type(error).__name__ in s.ungraded and not s.parts
    assert "사용자 이름" not in s.ungraded  # 까닭은 기록과 화면에 남는다. PC 의 폴더 이름은 넣지 않는다


def test_a_mistake_in_the_grader_is_not_the_models_mistake(tmp_path, monkeypatch):
    from demo.benchmark import xl_grade

    monkeypatch.setattr(xl_grade, "columns", lambda *_a: {}["없는 것"])
    monkeypatch.setitem(xl_grade.GRADERS, "E2A", lambda t, *_a: t.see("수식: 가", lambda: {}["없는 것"]))
    c = case("T2A")
    xl_data.build(xl_cases.data("축소", 1), "calc", tmp_path / c.data["file"])
    s = c.check(Seen("", "COMPLETED", [], {}, "", [], folder=tmp_path))
    assert s.void and "채점기의 오류" in s.ungraded and "KeyError" in s.ungraded


# ── 실행기 ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("argv", "why"),
    [
        (["E1", "K1"], "다른 시험과 함께"),
        (["--model", "claude-opus-5-6", "E1"], "부르지 않는 모델"),
        (["--film", "E1"], "실제로 하는"),
    ],
)
def test_risky_or_mixed_runs_are_refused(argv, why, capsys):
    with pytest.raises(SystemExit) as e:
        run.parse(argv)
    assert why in f"{e.value}{capsys.readouterr().err}"


def test_the_stage_puts_excel_away_like_hangul():
    """실제 화면을 만지는 파일이 두 프로그램을 모두 아는지. 아무것도 켜지 않는다."""
    code = (
        "from demo.benchmark import stage as s; s.shoot.frame('excel');"
        "print(set(s.PROGRAMS) == set(s.apps.PAPERS), 'excel' in s.F.SPOT, s.F.AREA[0] % 2 + s.F.AREA[1] % 2)"
    )
    out = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", code], cwd=ROOT, capture_output=True, text=True, encoding="utf-8"
    )
    assert out.stdout.split() == ["True", "False", "0"], out.stderr[-600:]


@pytest.mark.skipif("excel" not in APPS, reason="이 PC 에 Excel 이 없다")
@pytest.mark.parametrize(
    "asked", [["T5", *[x for m in THREE for x in ("--model", m)]], ["F1", "F2A"]], ids=["세 모델", "연속 업무"]
)
def test_mock_run(tmp_path, asked):
    """가짜 Excel 과 모의 모델로 실제와 같은 길을 지난다. 통합 문서는 진짜 파일로 저장되고 채점기가 그것을 읽는다."""
    p, rows = bench(tmp_path, *asked)
    models = THREE if "T5" in asked else ["k-exaone"]
    assert p.returncode == 0, p.stdout + p.stderr
    assert {k: r["ok"] for k, r in rows.items()} == {
        (c, m): True for c in asked if c in xl_cases.TITLES for m in models
    }, p.stdout
    for (cid, _model), r in rows.items():
        assert r["kind"] == "mock" and r["leaked"] == [] and r["cause"] == "" and r["build"]
        names = {f.name for f in (tmp_path / "logs/docs" / r["docs"]).iterdir()}
        assert {case(cid).data["given"], case(cid).data["file"]} <= names
        assert {n.split(":")[0].replace(xl_grade.SOFT, "") for n, *_ in r["checks"]} <= set(xl_grade.AREAS)
