# ruff: noqa: E501, F811 (문구는 한 줄로 두고, 앞의 시험이 쓰는 준비를 그대로 빌린다)
"""모델을 견주는 영상(filmkit/versus.py)과 2편의 어댑터(hancom/duel.py). 실제 녹화도, 모델도 쓰지 않는다."""

import importlib
import json
import re
import sys
from pathlib import Path
from statistics import median

import pytest

from tests.test_filmkit import HOME, episode, kit  # noqa: F401

EP2 = HOME / "episodes/exaone_vs_claude.json"
EXAONE, HAIKU, SONNET = "k-exaone", "claude-haiku-5-5", "claude-sonnet-5-6"
OURS = ("duel", "adapter", "asks", "grade", "timeline", "cut", "edit")


@pytest.fixture(scope="module")
def duel(kit):
    before = {n: sys.modules.pop(n, None) for n in OURS}
    yield importlib.import_module("duel")
    for n, m in before.items():
        sys.modules.pop(n, None)
        if m:
            sys.modules[n] = m


@pytest.fixture
def show(kit, duel):
    """2편 설정을 고쳐 가상 자료로 연다. 장면을 하나만 남기면 그 장면만 있는 영상이 된다."""

    def make(scene=None, target="demo", tamper=lambda m: None, **more):
        s = kit.settings.Show("exaone_vs_claude", None, True)
        tamper(s.material)
        if scene:
            film = s.film(target)
            one = next(x for x in film.scenes if x.id == scene)
            changed = type(one).model_validate(one.model_dump() | {"chapter": "", "say": []} | more)
            film = film.model_copy(update={"scenes": [changed]})
            s.film, s.length = lambda t: film, lambda t: (0, 999)
        return s, kit.board.sheet(s, target)

    return make


# ── 2편 설정 ─────────────────────────────────────────────────


@pytest.mark.parametrize("target,least,most", [("demo", 240, 360), ("shorts", 45, 60), ("portfolio", 60, 90)])
def test_every_scene_of_the_second_episode_fits(kit, duel, target, least, most):
    """녹화 전에 가상 자료로 모든 장면을 그려 본다. 글이 넘치거나 해설이 길면 여기서 멈춘다."""
    s = kit.settings.Show("exaone_vs_claude", None, True)
    sheet = kit.board.sheet(s, target)
    assert s.length(target) == (least, most) and least <= sheet.seconds <= most
    kit.make.rehearse(s, [sheet])
    assert s.material.mark == "레이아웃 테스트" and s.out.parent.name == "layout-test"


def test_the_second_episode_writes_no_result_by_hand():
    """모델 이름은 소개 카드의 열쇠와 해설에만 있고, 측정값은 어디에도 직접 적지 않는다."""
    text = EP2.read_text("utf-8")
    d = json.loads(text)
    for never in ("세계 최초", "국내 최초", "C:\\", "C:/", "github", "Opus", "압도", "완승", "1위"):
        assert never not in text
    assert not re.search(r"\$\d|\d+(\.\d+)?초 만에|\d+/\d+", text)
    told = " ".join(d["notices"])
    for must in (
        "컴퓨터 조작 기능을 쓴 것이 아닙니다",
        "화면 그림은 보내지 않았고",
        "잘된 회차를 따로 고르지 않았습니다",
        "칸마다 배속이 다르고",
        "잠정 값",
        "무료 API 이용 조건",
        "공식 영상이 아닙니다",
    ):
        assert must in told
    said = [line for f in d["films"].values() for s in f["scenes"] for line in s.get("say", [])]
    assert "이번에는 같은 일을 Claude에게 맡겨봤습니다." in said
    assert "다음에는 한글을 넘어 엑셀까지 직접 조작할 수 있도록 만들어보겠습니다." in said


# ── 나란히 보기 ──────────────────────────────────────────────


def test_a_whole_race_runs_every_side_at_one_speed(show):
    s, sheet = show("race1")
    shot = sheet.shots[0]
    assert len(shot.runs) == 3 and len({r.speed for r in shot.runs}) == 1
    took = {r.take.split(".")[0]: s.material.takes[r.take].end - s.material.takes[r.take].asked for r in shot.runs}
    for r in shot.runs:
        assert r.frames == pytest.approx(took[r.take.split(".")[0]] * 30 / r.speed, abs=1)
    assert len({r.frames for r in shot.runs}) == 3  # 먼저 끝난 쪽이 화면에서도 먼저 끝난다


def test_a_single_step_may_run_at_its_own_speed_and_says_which(kit, show, monkeypatch):
    s, sheet = show("table1")
    speeds = {r.take.split(".")[0]: r.speed for r in sheet.shots[0].runs}
    assert len(set(speeds.values())) > 1
    told = []
    real = kit.pen.Pen.chip
    monkeypatch.setattr(
        kit.pen.Pen,
        "chip",
        lambda self, im, x, y, text, *a, **k: told.append(text) or real(self, im, x, y, text, *a, **k),
    )
    kit.parts.still(s, sheet, 0, 5, blank=True)
    assert [t for t in told if t.endswith("배속") or t == "실제 속도"] == [
        "실제 속도" if v == 1 else f"{v:g}배속" for v in speeds.values()
    ]


def test_the_side_that_ended_shows_its_grade(kit, show, monkeypatch):
    """끝난 칸은 마지막 화면에 멈추고, '마쳤다'가 아니라 채점 결과를 적는다."""
    s, sheet = show("race2")
    seen = []
    real = kit.pen.Pen.text
    monkeypatch.setattr(
        kit.pen.Pen, "text", lambda self, im, at, text, *a, **k: seen.append(text) or real(self, im, at, text, *a, **k)
    )
    kit.parts.still(s, sheet, 0, 0, blank=True)
    assert "통과" not in seen and not any(t.startswith("실패") for t in seen)
    seen.clear()
    kit.parts.still(s, sheet, 0, sheet.shots[0].frames - 1, blank=True)
    assert "실패: 호출 한도 초과" in seen and "통과" in seen
    clock = s.material.takes[f"{HAIKU}.K2"]
    assert clock.elapsed(clock.end) in seen


def test_a_side_without_a_film_says_why(show):
    _, sheet = show("race2")
    assert sheet.shots[0].lost == {SONNET: "이 시험은 녹화하지 않았습니다"}
    _, sheet = show("race1", tamper=lambda m: m.takes.pop(f"{HAIKU}.K1"))
    assert sheet.shots[0].lost == {HAIKU: "녹화가 없습니다"}


def test_a_step_a_model_did_not_take_is_said_not_shown(show):
    def drop(m):
        rec = m.takes[f"{HAIKU}.K1"]
        rec.actions[:] = [a for a in rec.actions if a.tool != "hancom_table"]

    _, sheet = show("table1", tamper=drop)
    assert sheet.shots[0].lost == {HAIKU: "이 단계를 하지 않았습니다"} and len(sheet.shots[0].runs) == 2


def test_a_side_with_nothing_to_show_gives_its_room_to_the_others(kit, show, monkeypatch):
    """보일 것이 없는 모델은 빈 칸 대신 까닭 한 줄로 적는다. 하나만 남으면 빈 칸을 그대로 둔다."""
    s, sheet = show("race2")
    seen = words(kit, monkeypatch, s, sheet)
    assert "Claude Sonnet 5.6: 이 시험은 녹화하지 않았습니다" in seen and "Claude Sonnet 5.6" not in seen
    s, sheet = show("race2", tamper=lambda m: m.takes.pop(f"{HAIKU}.K2"))
    seen = words(kit, monkeypatch, s, sheet)
    assert "Claude Sonnet 5.6" in seen and "Claude Haiku 5.5" in seen


def test_a_race_with_no_film_at_all_is_refused(kit, show):
    with pytest.raises(kit.settings.Bad, match="녹화가 하나도 없습니다"):
        show("race1", tamper=lambda m: [m.takes.pop(k) for k in list(m.takes) if k.endswith("K1")])
    with pytest.raises(kit.settings.Bad, match="적어도"):
        show("race1", seconds=6)


# ── 그래프와 표 ──────────────────────────────────────────────


def words(kit, monkeypatch, s, sheet):
    seen = []
    real = kit.pen.Pen.text
    monkeypatch.setattr(
        kit.pen.Pen, "text", lambda self, im, at, text, *a, **k: seen.append(text) or real(self, im, at, text, *a, **k)
    )
    kit.parts.still(s, sheet, 0, sheet.shots[0].frames - 1, blank=True)
    return seen


def test_only_tested_models_appear(kit, show, monkeypatch):
    def without_sonnet(m):
        v = m.versus
        v.rivals[:] = [r for r in v.rivals if r.id != SONNET]

    for scene in ("who", "race1", "grade", "time"):
        s, sheet = show(scene, tamper=without_sonnet)
        seen = " ".join(words(kit, monkeypatch, s, sheet))
        assert "Haiku" in seen and "Sonnet" not in seen, scene


def test_a_number_nobody_measured_is_not_drawn_as_zero(kit, show, monkeypatch):
    Score = kit.record.Score  # noqa: N806

    def lost(m):
        m.versus.metrics["time"][1][SONNET] = Score("미측정")

    s, sheet = show("time", tamper=lost)
    bars = []
    real = kit.pen.Pen.shape
    monkeypatch.setattr(
        kit.pen.Pen,
        "shape",
        lambda self, w, h, r, fill, *a, **k: (
            w > h and w > h and bars.append((w, fill)) or real(self, w, h, r, fill, *a, **k)
        ),
    )
    assert "미측정" in words(kit, monkeypatch, s, sheet)
    color = {r.id: r.color for r in s.material.versus.rivals}
    assert sum(1 for w, fill in bars if fill == color[SONNET]) == 1  # 호출 수의 막대만 있고 시간의 막대는 없다
    assert sum(1 for w, fill in bars if fill == color[HAIKU]) == 2


def test_the_longer_bar_is_the_larger_number(kit, show, monkeypatch):
    s, sheet = show("cost")
    bars = {}
    real = kit.pen.Pen.shape
    monkeypatch.setattr(
        kit.pen.Pen,
        "shape",
        lambda self, w, h, r, fill, *a, **k: (
            w > h and w > h and bars.update({fill: w}) or real(self, w, h, r, fill, *a, **k)
        ),
    )
    words(kit, monkeypatch, s, sheet)
    color, scores = {r.id: r.color for r in s.material.versus.rivals}, s.material.versus.metrics["cost"][1]
    assert color[EXAONE] not in bars  # 0원에는 막대가 없다
    assert bars[color[HAIKU]] / bars[color[SONNET]] == pytest.approx(
        scores[HAIKU].value / scores[SONNET].value, abs=0.01
    )


def test_a_metric_the_results_do_not_have_is_refused(kit, show):
    s, sheet = show("time", metrics=["speed"])
    with pytest.raises(kit.settings.Bad, match="결과에 없는 지표"):
        kit.parts.still(s, sheet, 0, 0, blank=True)
    s, sheet = show("who", about={EXAONE: {"by": "LG", "text": "소개"}})
    with pytest.raises(kit.settings.Bad, match="소개가 없는 모델"):
        kit.parts.still(s, sheet, 0, 0, blank=True)


# ── 결과에서 만드는 말 ───────────────────────────────────────


def test_failed_and_undone_runs_are_counted_apart(duel):
    m = duel.rehearsal(1)
    v = m.versus
    # Haiku 는 한 번 실패하고 한 번 하지 못했다. 못 한 회차는 어느 모델에게서도 세지 않는다
    assert {k: s.text for k, s in v.metrics["pass"][1].items()} == {EXAONE: "4/5", HAIKU: "4/5", SONNET: "5/5"}
    assert v.metrics["K1.pass"][1][HAIKU].text == "2/3" and v.metrics["K2.pass"][1][HAIKU].text == "2/2"
    for key in ("time", "cost", "calls"):
        for s in v.metrics[key][1].values():
            assert len(s.runs) == 5 and median(s.runs) == s.value, key  # 점 하나가 시험 하나다
    assert "시험 5개" in m.fields["few"] and "늘 이렇다는 뜻이 아닙니다" in m.fields["few"]
    assert m.fields["say.pass"].startswith("K-EXAONE, 5번 중 4번. Claude Haiku, 5번 중 4번")
    assert "새 문서의 합계" in m.fields["missed"]
    assert m.takes[f"{EXAONE}.K2"].verdict == "실패: 호출 한도 초과" and not m.takes[f"{EXAONE}.K2"].passed


@pytest.mark.parametrize("micro,said", [(None, "미측정"), (0, "0원"), (8_012, "$0.0080"), (1_250_000, "$1.25")])
def test_money_is_written_without_guessing(duel, micro, said):
    assert duel.money(micro) == said


# ── 실제 녹화를 붙일 때 ──────────────────────────────────────


@pytest.fixture
def filmed(duel, tmp_path, monkeypatch):
    """결과 파일과 녹화 기록의 껍데기. 화면을 읽는 부분만 가짜로 바꾼다."""
    from demo.benchmark import hangul_report

    kept = {}
    monkeypatch.setattr(
        hangul_report, "build", lambda rows, kind, real=hangul_report.build: kept.setdefault("d", real(rows, kind))
    )
    fake = duel.rehearsal(1)
    d = kept["d"] | {"kind": "live"}
    raw = tmp_path / "raw"
    raw.mkdir()
    for r in d["runs"]:
        if r["state"] in ("통과", "실패"):
            (raw / f"film_{r['case']}_{r['model']}_take{r['take']}_0.json").write_text(
                json.dumps({"task": r["task"], "desktop_start": 1.0}), "utf-8"
            )
    some = next(iter(fake.takes.values()))
    monkeypatch.setattr(duel.T, "Take", lambda stem: stem)
    monkeypatch.setattr(duel.A, "record", lambda stem: duel.replace(some, key=stem))
    monkeypatch.setattr(duel.A, "stamp", lambda folder, stems: " ".join(stems))

    def load(**change):
        (tmp_path / "results.json").write_text(json.dumps(d | change, ensure_ascii=False), "utf-8")
        return duel.load({"folder": "raw", "results": "results.json", "take": 1}, Path(tmp_path))

    load.raw, load.d = raw, d
    return load


def test_films_are_joined_to_their_own_results(duel, filmed):
    m = filmed()
    assert set(m.takes) == {f"{x}.{c}" for x in (EXAONE, HAIKU, SONNET, "any") for c in ("K1", "K2")} and not m.mark
    assert m.takes[f"{EXAONE}.K2"].verdict == "실패: 호출 한도 초과"  # 실패한 회차도 빼지 않는다
    assert m.takes[f"{HAIKU}.K1"].verdict == "통과"
    first = m.stamp
    assert filmed(made="2027-01-01T00:00").stamp != first  # 결과가 바뀌면 영상도 다시 만든다


def test_a_missing_film_is_named_and_the_rest_goes_on(filmed):
    next(filmed.raw.glob(f"film_K1_{SONNET}_take1_*")).unlink()
    m = filmed()
    assert f"{SONNET}.K1" not in m.takes and m.versus.absent[f"{SONNET}.K1"] == "이 시험은 녹화하지 않았습니다"


def test_a_film_that_broke_off_leaves_only_its_own_side_empty(filmed):
    p = next(filmed.raw.glob(f"film_K1_{SONNET}_take1_*"))
    p.write_text(json.dumps(json.loads(p.read_text("utf-8")) | {"desktop_start": None}), "utf-8")
    m = filmed()
    assert f"{SONNET}.K1" not in m.takes and "녹화가 끊겨" in m.versus.absent[f"{SONNET}.K1"]


def test_a_test_nobody_did_together_still_has_its_row(duel, filmed):
    """한 모델이 K1 에서 떨어져 K2 를 못 했거나 아무도 K2 를 하지 않았어도, 표는 그렇다고 적고 영상은 만들어진다."""
    d = filmed.d
    lone = [r for r in d["runs"] if not (r["case"] == "K2" and r["model"] == HAIKU)]
    tests = [t for t in d["together"]["tests"] if t.startswith("K1")]
    each = d["each"] | {"K2": {m: s for m, s in d["each"]["K2"].items() if m != HAIKU}}
    v = duel.versus(d | {"runs": lone, "each": each, "together": d["together"] | {"tests": tests}}, 1)
    kept = v.metric("K2.kept")[1]
    assert kept[HAIKU].text == v.metric("K2.core")[1][HAIKU].text == "하지 않음"
    assert kept[SONNET].text == "3/3"  # 그 모델이 한 시험을 모두 센다. 핵심 항목과 같은 시험들이다
    none = {k: v for k, v in d["each"].items() if k != "K2"}
    cases = [c for c in d["cases"] if c["id"] != "K2"]
    v = duel.versus(d | {"cases": cases, "each": none, "runs": [r for r in lone if r["case"] != "K2"], "together": d["together"] | {"tests": tests}}, 1)  # fmt: skip
    assert {s.text for k in ("core", "looks", "kept") for s in v.metric(f"K2.{k}")[1].values()} == {"하지 않음"}


def test_a_film_with_another_window_in_it_is_not_used(duel, filmed, monkeypatch):
    real = duel.A.record

    def record(stem):
        if HAIKU in stem:
            raise SystemExit("다른 창이 찍혔습니다")
        return real(stem)

    monkeypatch.setattr(duel.A, "record", record)
    m = filmed()
    assert f"{HAIKU}.K1" not in m.takes and "화면을 쓰지 않습니다" in m.versus.absent[f"{HAIKU}.K1"]


def test_mock_or_mixed_results_never_become_a_film(duel, filmed, tmp_path):
    with pytest.raises(LookupError, match="모의 시험"):
        filmed(kind="mock")
    with pytest.raises(LookupError, match="다른 앱 코드"):
        filmed(builds=["a", "b"])
    with pytest.raises(LookupError, match="아직 하지 않아"):
        filmed(runs=[], builds=[])
    with pytest.raises(LookupError, match="비교 시험의 결과가 없습니다"):
        duel.load({"folder": "raw", "results": "없음.json"}, tmp_path)
    for p in filmed.raw.iterdir():
        p.unlink()
    with pytest.raises(LookupError, match="녹화가 하나도 없습니다"):
        filmed()
