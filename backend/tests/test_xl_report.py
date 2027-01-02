# ruff: noqa: E501 (기록 한 줄과 화면 문구는 한 줄로 둔다)
"""Excel 비교 보고서. 세 가지 시험을 섞지 않고, 재지 못한 것을 점수로 만들지 않는지 본다."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.benchmark import hangul, xl_cases, xl_grade  # noqa: E402
from demo.benchmark import xl_report as R  # noqa: E402, N812

from tests.test_hangul_report import EXA, HAIKU, SONNET  # noqa: E402
from tests.test_hangul_report import rec as hangul_rec  # noqa: E402


def rec(case, model, ok=True, take=1, **more):
    """과제에 있는 갈래마다 핵심 항목 둘. 떨어진 시험은 하나씩 틀린다."""
    names = [k for k, where in xl_grade.WHERE.items() if case[1:] in where]
    parts = {f"{k}: {n}": ok or n == "가" for k in names for n in "가나"}
    row = hangul_rec("K1", model, take, ok)
    return (
        row
        | {
            "case": case,
            "title": xl_cases.TITLES[case][1],
            "group": xl_cases.TITLES[case][0],
            "parts": parts,
            "checks": [[n, v, ""] for n, v in parts.items()],
            "grader": xl_cases.GRADER,
        }
        | more
    )


def solo(model, bad=(), skip=()):
    return [rec(f"E{n}", model, n not in bad) for n in xl_grade.TASKS if n not in skip]


def test_every_area_belongs_to_a_task_that_exists():
    assert set(xl_grade.WHERE) == set(xl_grade.AREAS) and {t for w in xl_grade.WHERE.values() for t in w} == set(
        xl_grade.TASKS
    ) == set(xl_cases.NAMES)


def test_a_full_round_gets_a_total_out_of_a_hundred():
    p, q = R.build([*solo(EXA), *solo(HAIKU, bad=["5"])], "live")["points"]
    assert p["total"] == 100
    assert q["areas"]["복구"] == (5.0, 1, 1) and q["total"] == round(100 - 5 - 10 / 16, 1)


def test_an_area_measured_in_part_has_no_total():
    """과제를 하나라도 하지 않았으면 합계를 내지 않고, 덜 잰 갈래라고 적는다."""
    d = R.build(solo(EXA, skip=["3B", "5"]), "live")
    (row,) = R.score_table(d)[1]
    assert d["points"][0]["total"] is None and "내지 않음" in row
    assert "과제 2개 중 1개만 잼" in row and R.R.NONE in row and "0" not in row


def test_each_models_own_total_says_how_much_of_it_was_done():
    """함께 한 과제로 견준 표와 따로, 모델마다 제가 한 과제 전부의 합계를 낸다. 하지 않은 과제는 실패에 넣지 않는다."""
    rows = [*solo(HAIKU, bad=["3A", "5"]), *solo(SONNET, skip=["3A", "3B", "4A", "4B", "5"]), rec("T1", HAIKU)]
    rows += [rec("E1", HAIKU, False, void=True, cause="환경")]
    next(r for r in rows if r["case"] == "E3A")["cause"] = hangul.LONG
    head, body = R.whole(R.build(rows, "live"))
    t = {b[0]: dict(zip(head[1:], b[1:], strict=True)) for b in body}
    haiku, sonnet = "Claude Haiku 5.5", "Claude Sonnet 5.6"
    assert (t["마친 과제"][haiku], t["마친 과제"][sonnet]) == ("8개 중 8개", "8개 중 3개")
    assert (t["통과"][haiku], t["통과"][sonnet]) == ("6/8 (75%)", "3/3 (100%)")
    assert t["그 밖의 시간"][sonnet] == "1분 0초"  # 100초 가운데 대기 60초, 조작 20초
    assert (t["과제 하나의 평균 비용"][haiku], t["통과 하나에 든 비용"][haiku]) == ("$0.005000", "$0.006667")
    assert (t["입력 길이 한도에 걸린 과제"][haiku], t["입력 길이 한도에 걸린 과제"][sonnet]) == ("1", "0")


def test_practice_and_chain_never_enter_the_score():
    d = R.build([*solo(EXA), rec("T1", EXA, False), rec("F1", EXA), rec("F2A", EXA, False)], "live")
    assert d["points"][0]["total"] == 100 and [len(d["sets"][k]["together"]["tests"]) for k in "EFT"] == [8, 2, 1]
    assert d["chain"] == [{"model": EXA, "label": "K-EXAONE 2.5", "take": 1, "steps": 1, "of": 7}]


def test_what_follows_a_failure_in_the_chain_was_not_run():
    """앞 과제에서 막히면 뒤의 다섯은 실패가 아니라 미실행이고, 막은 과제가 무엇인지 적는다."""
    d = R.build([rec("F1", EXA), rec("F2A", EXA, False)], "live")
    undone = [r for r in d["sets"]["F"]["runs"] if r["state"] == "미실행"]
    assert [r["case"] for r in undone] == ["F2B", "F3A", "F3B", "F4A", "F4B"] and all("F2A" in r["why"] for r in undone)
    assert d["sets"]["F"]["each"]["F2A"][EXA]["n"] == 1 and not d["sets"]["F"]["each"]["F3A"]


def test_a_round_cut_short_can_still_be_reported():
    """한 모델은 앞에서 막히고 다른 모델은 뒤를 아직 하지 않았어도 보고서가 나온다."""
    text = R.page(R.build([rec("F1", EXA, False), rec("F1", HAIKU)], "live"))
    assert "F1을(를) 통과하지 못해" in text and "아직 하지 않음" in text


def test_all_the_money_is_counted_once():
    rows = [
        rec("E1", HAIKU, cost_micro=100),
        rec("F1", HAIKU, cost_micro=20),
        rec("T1", HAIKU, cost_micro=3),
        rec("T1", HAIKU, cost_micro=7, void=True),
    ]
    ((_, n, spent, lost, *_),) = R.R.spent(R.build(rows, "live"))[1]
    assert (n, spent, lost) == ("4", R.R.won(130), R.R.won(7))


def test_the_routing_record_leaves_out_what_was_not_measured():
    rows = R.routing(
        R.build([rec("E1", EXA), rec("E2A", SONNET, False), rec("E5", HAIKU, void=True), rec("F1", EXA, False)], "live")
    )
    assert [(r["case"], r["model"], r["state"]) for r in rows] == [
        ("E1", EXA, "통과"),
        ("E2A", SONNET, "실패"),
        ("F1", EXA, "실패"),
    ]
    assert rows[0]["task"] == "1" and rows[0]["cost_micro"] == 0


def test_the_files_are_made_and_marked(tmp_path):
    (tmp_path / "mock.jsonl").write_text(
        "\n".join(json.dumps(r | {"kind": "mock"}, ensure_ascii=False) for r in solo(EXA)), "utf-8"
    )
    d, out = R.make(tmp_path, "mock")
    assert {p.name for p in out.iterdir()} == {
        "results.json",
        "routing.json",
        "report.html",
        "report.md",
        "cost.md",
        "failures.md",
        "results.csv",
    }
    assert "모의 시험입니다" in (out / "report.html").read_text("utf-8") and "모의 시험입니다" in (
        out / "report.md"
    ).read_text("utf-8")
    assert R.DESIGN in R.page(d) and "아직 하지 않았습니다" in R.page(d)
    with pytest.raises(SystemExit):
        R.main(["--logs", str(tmp_path), "--mock", "--publish"])


def test_scores_from_another_grader_are_marked_and_never_mixed():
    """채점 기준이 다른 성적은 한 표에 놓지 않는다. 옛 기준으로만 매긴 기록은 볼 수 있되 그렇다고 적는다."""
    old = R.build([rec("E1", EXA, grader="1")], "live")
    assert old["grader"] == "1" and "옛 채점 기준(1판)" in R.page(old)
    now = R.build([rec("E1", EXA)], "live")
    assert now["grader"] == xl_cases.GRADER and "옛 채점 기준" not in R.page(now) and xl_cases.GRADER in R.page(now)
    with pytest.raises(SystemExit, match="채점 기준이 다른 기록"):
        R.build([rec("E1", EXA, grader="1"), rec("E1", HAIKU)], "live")


def test_a_task_with_many_items_does_not_fill_the_area():
    """차트 과제에 항목이 스무 개 있고 지표 과제에 두 개 있어도 갈래 안에서 두 과제의 무게는 같다."""
    many = [[f"화면: {i}", True, ""] for i in range(20)]
    done = {"3A": [["화면: 가", False, ""], ["화면: 나", False, ""]], "3B": many}
    assert xl_grade.points_of(done)["화면"] == (7.5, 2, 2)
    lost = {"3A": [[xl_grade.SAVED, False, ""], ["파일: 받은 파일을 그대로 둠", True, ""]], "3B": many}
    points = xl_grade.points_of(lost)
    assert points["파일"][0] == 0.0  # 결과를 남기지 않았으면 원본이 그대로인 것만으로 점수를 주지 않는다


def test_an_empty_record_makes_no_numbers(tmp_path):
    d, out = R.make(tmp_path, "live")
    said = (out / "report.md").read_text("utf-8")
    assert "실제 시험을 아직 하지 않았습니다" in said and "|" not in said and not d["points"]


def test_a_limit_that_binds_one_maker_only_is_said():
    """호출 하나의 입력 길이 한도는 Claude 가 더 낮다. 거기에 걸린 과제의 이름과 함께 한계에 적는다."""
    rows = [*solo(EXA), *(r | {"cause": hangul.LONG} if r["case"] == "E5" else r for r in solo(HAIKU, bad=["5"]))]
    (said,) = [x for x in R.limits(R.build(rows, "live")) if "입력 길이" in x]
    assert "40,000" in said and "200,000" in said and f"{R.label(HAIKU)} E5" in said and R.label(EXA) not in said
    (clean,) = [x for x in R.limits(R.build(solo(EXA), "live")) if "입력 길이" in x]
    assert "걸린 과제는 없습니다" in clean


def test_a_cause_written_by_the_runner_is_in_the_table():
    d = R.build([rec("E1", EXA, False, cause=hangul.SAVE)], "live")
    assert R.R.causes(d)[1] == [[hangul.SAVE, "1"]]
