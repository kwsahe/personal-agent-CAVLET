# ruff: noqa: E501 (기록 한 줄과 화면 문구는 한 줄로 둔다)
"""한글 비교 보고서. 기록에 없는 것을 지어내지 않고, 돌리지 않은 것을 실패로 세지 않는지 본다."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from demo.benchmark import hangul  # noqa: E402
from demo.benchmark import hangul_report as R  # noqa: E402, N812

EXA, HAIKU, SONNET = hangul.MODELS


def rec(case, model, take=1, ok=True, **more):
    parts = {"파일": True, "표: 합계": ok, "계산기: 필요한 값을 구함": True}
    checks = [[name, good, "본 것"] for name, good in parts.items()] + [
        ["모양: 제목", True, ""],
        ["모양: 본문", False, ""],
    ]
    row = {
        "kind": "live", "case": case, "title": hangul.TITLES[case][1], "model": model, "take": take, "ok": ok, "void": False,
        "parts": parts, "checks": checks, "cause": "" if ok else hangul.COUNT, "note": "", "status": "COMPLETED", "code": None,
        "at": "2027-01-02T10:00:00", "task": f"{case}{model}{take}", "response_models": [model], "build": "코드", "setup": {}, "docs": None,
        "wall_s": 100.0, "net_s": 90.0, "model_s": 60.0, "ui_s": 20.0, "user_wait_s": 0, "calls": 8, "calls_refused": 1, "actions": 9, "mouse": 12, "keys": 3,
        "tokens_in": 1000, "tokens_out": 100, "tokens_cache": 500, "cost_micro": 0 if model == EXA else 5000, "cost_unknown_calls": 0,
        "healed": 0, "recoveries": [], "asked_user": 0, "user_resumed": 0,
    }  # fmt: skip
    return row | more


def test_a_void_run_says_only_what_really_happened():
    """시험 도구의 잘못으로 무효가 된 것을 사용자나 모델의 탓으로 적지 않는다."""
    d = R.build(
        [rec("K1", EXA, ok=False, void=True, cause=hangul.USER, note="기준 문서를 넣기 전에 비서가 시작함")], "live"
    )
    row = next(r for r in R.every(d)[1] if "무효" in r)
    assert "기준 문서를 넣기 전에 비서가 시작함" in row and hangul.USER not in " ".join(row)


def test_not_run_is_not_a_failure():
    """K1 이 실패해 못 한 K2 는 미실행이다. 성공률의 분모에도, 모델끼리의 비교에도 들어가지 않는다."""
    rows = [rec("K1", EXA, ok=False), rec("K1", HAIKU), rec("K2", HAIKU)]
    d = R.build(rows, "live")
    gap = next(r for r in d["runs"] if (r["case"], r["model"]) == ("K2", EXA))
    assert gap["state"] == "미실행" and "K1" in gap["why"]
    assert EXA not in d["each"]["K2"] and d["each"]["K1"][EXA]["n"] == 1
    assert d["together"]["tests"] == ["K1 1회차"] and d["together"]["models"][HAIKU]["n"] == 1
    assert d["untested"] == ["Claude Sonnet 5.6"]


def test_a_second_test_nobody_could_start_is_still_shown():
    """모두 K1 에서 떨어지면 K2 의 기록이 하나도 없다. 그래도 하지 못했다고 적는다."""
    d = R.build([rec("K1", EXA, ok=False), rec("K1", HAIKU, ok=False)], "live")
    undone = [r for r in d["runs"] if r["state"] == "미실행"]
    assert [(r["case"], r["model"]) for r in undone] == [("K2", EXA), ("K2", HAIKU)] and all(
        "K1" in r["why"] for r in undone
    )
    assert "K2" in [c["id"] for c in d["cases"]] and d["each"]["K2"] == {}
    assert "미실행" in R.markdown(d) and "미실행" in R.page(d, Path())
    some = R.build([rec("K1", EXA), rec("K1", HAIKU, ok=False)], "live")  # 통과했는데 맡기지 않은 것은 적지 않는다
    assert [(r["case"], r["model"]) for r in some["runs"] if r["state"] == "미실행"] == [("K2", HAIKU)]


def test_models_are_compared_on_the_same_tests_only():
    rows = [rec("K1", EXA), rec("K1", HAIKU), rec("K1", HAIKU, 2, ok=False)]
    d = R.build(rows, "live")
    assert d["together"]["models"][HAIKU]["ok"] == d["together"]["models"][HAIKU]["n"] == 1
    assert d["each"]["K1"][HAIKU] | {"n": 2, "ok": 1} == d["each"]["K1"][HAIKU]
    assert R.build([rec("K1", EXA), rec("K2", HAIKU)], "live")["together"] == {"tests": [], "models": {}}


def test_a_void_test_is_shown_with_its_money_but_not_scored():
    lost = rec("K1", HAIKU, void=True, note="앱이 꺼짐", cost_micro=700, task="잃은 것")
    d = R.build([lost, rec("K1", HAIKU), rec("K1", EXA)], "live")
    assert d["each"]["K1"][HAIKU]["n"] == 1
    head, body = R.spent(d)
    haiku = dict(zip(head, next(r for r in body if "Haiku" in r[0]), strict=True))
    assert (haiku["비용"], haiku["그 가운데 무효"], haiku["통과 하나에 든 돈"]) == (
        "$0.005700",
        "$0.000700",
        "$0.005700",
    )
    assert any("앱이 꺼짐" in " ".join(r) and "무효" in r for r in R.every(d)[1])


def test_what_was_not_measured_is_said_so():
    """하나라도 재지 못했으면 합계를 아는 척하지 않는다. 0 으로도 적지 않는다."""
    blind = rec("K1", EXA, mouse=None, keys=None, tokens_cache=None)
    d = R.build([blind, rec("K1", EXA, 2)], "live")
    s = d["each"]["K1"][EXA]
    assert s["mouse"] is None and s["tokens_cache"] is None
    head, body = R.spent(d)
    assert dict(zip(head, body[0], strict=True))["캐시에서 읽음"] == R.NONE
    assert d["runs"][0]["pressed"] is None and d["runs"][1]["pressed"] == 15


def test_what_was_sent_counts_the_cached_part_and_a_run_without_calls():
    """보낸 글에는 캐시에서 읽은 것도 들어간다. 부르지도 않은 시험 하나 때문에 합계를 모른다고 하지 않는다."""
    unborn = rec("K1", EXA, ok=False, void=True, calls=0, calls_refused=0, tokens_in=None, tokens_out=None, tokens_cache=None)  # fmt: skip
    plain = rec("K1", EXA, tokens_cache=None)  # 캐시를 알려 주지 않는 모델
    d = R.build([unborn, plain, rec("K1", HAIKU, tokens_in=34, tokens_cache=900, tokens_cache_write=66)], "live")
    head, body = R.spent(d)
    exa, haiku = (dict(zip(head, b, strict=True)) for b in body)
    assert (exa["보낸 입력 토큰"], exa["출력 토큰"]) == ("1,000", "100")
    assert (haiku["보낸 입력 토큰"], haiku["캐시에서 읽음"]) == ("1,000", "900")


def test_calls_a_busy_server_refused_are_not_the_models():
    """붐비는 서버가 돌려보낸 요청까지 세면, 서버가 붐빈 모델이 더 많이 부른 것처럼 보인다."""
    d = R.build([rec("K1", EXA, calls=21, calls_refused=11), rec("K1", HAIKU, calls=10, calls_refused=0)], "live")
    assert [r["calls"] for r in d["runs"]] == [10, 10] and d["together"]["models"][EXA]["calls_mid"] == 10
    assert "10(11)" in R.markdown(d)


def test_time_waiting_for_the_user_is_taken_out():
    d = R.build([rec("K1", EXA, wall_s=100.0, user_wait_s=40)], "live")
    assert d["runs"][0]["felt_s"] == 60


def test_money_is_called_a_draft_and_free_is_explained():
    text = R.markdown(R.build([rec("K1", EXA), rec("K1", HAIKU, cost_unknown_calls=1)], "live"))
    assert "잠정" in text and "무료 API 이용 조건" in text and "미확정 1건" in text and "말할 수 없습니다" in text


def test_a_failure_on_looks_is_not_a_failure_on_content():
    d = R.build([rec("K1", EXA), rec("K1", HAIKU, ok=False, note="표가 틀림")], "live")
    why = {r[2]: r[4] for r in R.every(d)[1] if r[1].startswith("K1")}
    assert why["K-EXAONE 2.5"] == "서식에서 모자람: 본문" and why["Claude Haiku 5.5"] == f"{hangul.COUNT}. 표가 틀림"
    assert d["runs"][1]["core_ok"] == 2 and d["runs"][1]["looks_ok"] == 1


def test_an_empty_record_makes_no_numbers(tmp_path):
    d, out = R.make(tmp_path, "live")
    assert d["runs"] == [] and "아직 하지 않았습니다" in (out / "report.html").read_text("utf-8")
    assert "|" not in R.markdown(d)  # 표가 하나도 없다


@pytest.mark.parametrize(
    "rows",
    [
        [rec("K1", EXA, void=True, ok=False, note="사용자가 멈췄거나 PC를 씀")],  # 첫 시험을 사용자가 멈췄다
        [rec("K1", EXA), rec("K2", HAIKU)],  # 함께 마친 시험이 없다
    ],
)
def test_a_report_can_be_made_before_anything_is_comparable(rows):
    d = R.build(rows, "live")
    for text in (R.markdown(d), R.page(d, Path())):
        assert "견주지 않습니다" in text and "K-EXAONE 2.5" in text
    assert "사용자가 멈췄거나" in R.markdown(d) or not rows[0]["void"]
    assert "통과한 시험" not in R.page(d, Path())  # 견줄 것이 없으면 그래프도 없다


def test_mock_results_are_marked_and_never_published(tmp_path):
    (tmp_path / "mock.jsonl").write_text(json.dumps(rec("K1", EXA, kind="mock")) + "\n", "utf-8")
    d, out = R.make(tmp_path, "mock")
    assert out.name == "report-mock" and R.build([rec("K1", EXA, kind="mock")], "live")["runs"] == []
    for name in ("report.md", "report.html", "cost.md", "failures.md"):
        assert "모의 시험입니다" in (out / name).read_text("utf-8"), name
    with pytest.raises(SystemExit, match="올리지 않습니다"):
        R.main(["--logs", str(tmp_path), "--mock", "--publish"])


def test_text_from_a_model_cannot_become_a_tag(tmp_path):
    bad = "<img src=x onerror=alert(1)>"
    (tmp_path / "live.jsonl").write_text(json.dumps(rec("K1", EXA, ok=False, note=bad, cause=bad)) + "\n", "utf-8")
    assert "<img" not in (R.make(tmp_path, "live")[1] / "report.html").read_text("utf-8")


def test_publishing_keeps_what_a_person_wrote(tmp_path, monkeypatch):
    doc = tmp_path / "보고서.md"
    doc.write_text(f"앞의 설명\n{R.report.BEGIN}\n옛 결과\n{R.report.END}\n뒤의 설명\n", "utf-8")
    monkeypatch.setattr(R, "DOC", doc)
    monkeypatch.setattr(R, "CSV", tmp_path / "표.csv")
    (tmp_path / "live.jsonl").write_text(json.dumps(rec("K1", EXA)) + "\n", "utf-8")
    R.main(["--logs", str(tmp_path), "--publish"])
    text = doc.read_text("utf-8")
    assert text.startswith("앞의 설명") and text.endswith("뒤의 설명\n") and "옛 결과" not in text and "K1 신규" in text
    assert (tmp_path / "표.csv").read_bytes().startswith(b"\xef\xbb\xbf")  # 엑셀이 한글을 바로 읽는다


@pytest.mark.parametrize("top", [0, 0.4, 3, 12, 48, 372, 5000, 148_000])
def test_the_axis_covers_the_data_with_round_ticks(top):
    ticks = R.nice(top)
    assert ticks[0] == 0 and ticks[-1] >= top and 2 <= len(ticks) <= 7
