"""3D 장면(demo/youtube/filmkit3d)과 2편의 어댑터. Blender 도, 모델도, 마우스도 쓰지 않는다."""

import json
import re
import sys
import types
from pathlib import Path

import pytest
from PIL import Image

from tests.test_filmkit import HOME, NAMES

MINE = ["filmkit", *(f"filmkit.{n}" for n in (*NAMES, "sound", "space")), "filmkit3d", "filmkit3d.render"]
MINE += ["filmkit3d.look", "adapter", "duel", "timeline", "verify", "captions", "cut", "edit", "run", "film"]


@pytest.fixture(scope="module")
def kit():
    import importlib

    path, before = list(sys.path), {n: sys.modules.pop(n, None) for n in MINE}
    sys.path[:0] = [str(HOME), str(HOME / "excel"), str(HOME / "hancom")]
    found = {n.split(".")[-1]: importlib.import_module(n) for n in ("filmkit.settings", "filmkit.board")}
    found |= {n: importlib.import_module(f"filmkit.{n}") for n in ("record", "make", "sound", "voice", "parts", "pen")}
    found |= {"render": importlib.import_module("filmkit3d.render"), "duel": importlib.import_module("duel")}
    yield type("Kit", (), found)
    sys.path[:] = path
    for n, m in before.items():
        sys.modules.pop(n, None)
        if m:
            sys.modules[n] = m


DATA = {"component": "Scene3D", "scene": "unfold", "take": "first", "pick": {"tool": "shape_table"}}
DATA |= {"cards": [{"label": "줄", "value": "많음"}]}
LOGO = {"component": "Scene3D", "scene": "logo"}


@pytest.fixture
def show(kit, tmp_path):
    """가상 에피소드에 3D 장면만 넣는다."""

    def make(*scenes, **more):
        (tmp_path / "sample.py").write_bytes((HOME / "filmkit/sample.py").read_bytes())
        d = json.loads((HOME / "episodes/layout_test.json").read_text("utf-8"))
        d |= {"adapter": "sample.py", "out": "out"} | more
        name = next(iter(re.findall(r'"take": "(\w+)"', json.dumps(d["films"]))))
        rows = [
            {"id": f"s{n}", "seconds": 2.0} | s | ({"take": name} if s.get("take") else {})
            for n, s in enumerate(scenes)
        ]
        film = d["films"]["demo"] | {"scenes": rows, "length": [1, 60], "steps": []}
        d["films"] = {"demo": film, "portfolio": film | {"suffix": "P"}}
        p = tmp_path / "test.json"
        p.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
        return kit.settings.Show(str(p))

    return make


def test_a_scene_says_what_it_is_missing(kit, show):
    with pytest.raises(kit.settings.Bad, match="unfold 장면에는 cards 가 있어야 합니다"):
        show(DATA | {"cards": []})
    with pytest.raises(kit.settings.Bad, match="take 와 pick 이 있어야 합니다"):
        show({"component": "Scene3D", "scene": "laptop"})


def test_the_same_scene_is_drawn_once_and_again_only_when_it_changed(kit, show):
    """본편과 포트폴리오가 같은 장면을 쓰면 한 번만 그린다. 글이 바뀐 장면만 다시 그린다."""
    s = show(DATA, LOGO)
    sheets = [kit.board.sheet(s, t) for t in ("demo", "portfolio")]
    first = kit.render.jobs(s, sheets)
    assert [j.body["scene"] for j in first] == ["unfold", "logo"]
    other = show(DATA | {"cards": [{"label": "줄", "value": "더 많음"}]}, LOGO)
    again = kit.render.jobs(other, [kit.board.sheet(other, "demo")])
    assert again[0].folder != first[0].folder and again[1].folder == first[1].folder


def test_changing_one_scene_keeps_the_frames_of_the_others(kit, tmp_path, monkeypatch):
    for p in kit.render.INSIDE.glob("*.py"):
        (tmp_path / p.name).write_bytes(p.read_bytes())
    monkeypatch.setattr(kit.render, "INSIDE", tmp_path)
    before = {n: kit.render.code(n) for n in ("laptop", "flow", "bars")}
    p = tmp_path / "scenes.py"
    p.write_text(re.sub(r"(def flow\(.*?\n)", r"\1    here = 1\n", p.read_text("utf-8")), "utf-8")
    after = {n: kit.render.code(n) for n in before}
    assert after["flow"] != before["flow"] and after["laptop"] == before["laptop"] and after["bars"] == before["bars"]


def test_a_broken_render_goes_on_from_the_next_frame(kit, show, monkeypatch):
    """Blender 가 도중에 죽어도 그린 것은 두고, 남은 프레임만 다시 맡긴다."""
    asked = []

    class Fake:
        def __init__(self, cmd, **_):
            body = json.loads(Path(cmd[-1]).read_text("utf-8"))
            asked.append(body["frames"])
            todo = body["frames"][: 20 if len(asked) == 1 else None]
            for n in todo:
                Image.new("RGB", (8, 8)).save(Path(body["out"]) / f"{n:05}.png")
            self.stdout = iter(f"FRAME {n} 0.1\n" for n in todo)

        def wait(self):
            return 0

    monkeypatch.setattr(kit.render, "blender", lambda: "blender")
    monkeypatch.setattr(kit.render.subprocess, "Popen", Fake)
    s = show(LOGO)
    sheet = kit.board.sheet(s, "demo")
    kit.render.ready(s, [sheet])
    # 한 장 걸러 그리다 20장에서 끊겼다. 남은 것만 이어 그리고, 사이는 앞뒤가 같아 그리지 않고 채운다
    assert asked == [[*range(0, 60, 2), 59], [*range(40, 60, 2), 59]]
    kit.render.ready(s, [sheet])
    assert len(asked) == 2 and all(j.have(n) for j in kit.render.jobs(s, [sheet]) for n in range(60))


def test_a_click_is_heard_only_where_the_picture_runs_at_real_speed(kit, show, monkeypatch):
    """빨리 돌린 화면의 누르는 소리는 실제와 다르다. 붙은 소리는 하나만 낸다."""
    real = {"component": "ScreenDemo", "take": "first", "pick": {"tool": "shape_open"}, "seconds": 2.6, "speed": 1}
    fast = real | {"speed": 2, "seconds": 1.6, "preview": True}
    s = show(real, LOGO, fast)
    for n in (1, 2):  # 챕터의 길이 규칙(10초)과 상관없이 소리의 자리만 본다
        object.__setattr__(s.episode.films["demo"].scenes[n], "chapter", "새 대목")
    monkeypatch.setattr(kit.board, "chapters", lambda sheet: [])
    sheet = kit.board.sheet(s, "demo")
    cues = kit.sound.cues(s, sheet)
    starts = [x.start / kit.board.FPS for x in sheet.shots]
    clicks = [t for t, name in cues if name == "click"]
    assert clicks and all(t < starts[1] for t in clicks)
    assert [t for t, name in cues if name == "change"] == pytest.approx(starts[1:], abs=0.01)
    assert all(b - a >= kit.sound.SPARE for (a, _), (b, _) in zip(cues, cues[1:]))  # noqa: B905
    assert {n for _, n in cues} <= set(kit.sound.LEVEL) and all(kit.sound.sound(n).exists() for n in kit.sound.LEVEL)


def test_the_finished_film_is_exported_under_its_given_name(kit, show):
    s = show(LOGO)
    sheet = kit.board.sheet(s, "demo")
    done = s.out / "x.mp4"
    done.parent.mkdir(parents=True, exist_ok=True)
    done.write_bytes(b"1")
    assert kit.make.export(s, sheet, done) is None  # 이름을 적지 않았으면 내보내지 않는다
    object.__setattr__(sheet.film, "final", "CAVLET_Test")
    out = kit.make.export(s, sheet, done)
    done.write_bytes(b"2")
    kit.make.export(s, sheet, done)
    assert out.read_bytes() == b"2" and len(list(out.parent.glob("archive/*"))) == 1


# ── 2편의 어댑터 ─────────────────────────────────────────────


def run(model, case, ok=True, **more):
    row = {
        "model": model,
        "case": case,
        "take": 1,
        "state": "통과" if ok else "실패",
        "ok": ok,
        "task": f"{model}{case}",
    }
    row |= {"core_ok": 5 if ok else 3, "core_all": 5, "looks_ok": 1, "looks_all": 2, "felt_s": 100.0, "model_s": 60.0}
    return (
        row
        | {"ui_s": 30.0, "calls": 7, "cost_micro": 6000, "healed": 1, "cause": "" if ok else "결과 오류", "cap": 12}
        | more
    )


def result(runs, both):
    models = [
        {"id": m, "label": {"a": "Ana", "b": "Bea", "c": "Cleo"}.get(m, m) + " 5", "color": "#112233"}
        for m in dict.fromkeys(r["model"] for r in runs)
    ]
    mine = {"models": models, "runs": runs, "together": {"tests": [f"{c} 1회차" for c in both]}}
    return {
        "kind": "live",
        "sets": {"E": mine},
        "points": [],
        "made": "2027-01-02T05:00:00",
        "grader": "2-x",
        "builds": ["a"],
    }


def test_models_are_compared_only_on_what_all_of_them_did(kit):
    """한쪽만 한 과제는 합계에 넣지 않고, 하지 않은 과제는 0 이 아니라 '하지 않음'으로 적는다."""
    rows = [run("a", "E1"), run("a", "E2A"), run("a", "E5", ok=False), run("b", "E1", ok=False), run("b", "E2A")]
    rows += [run("b", "E5") | {"state": "미실행", "ok": False}, run("b", "E4A") | {"state": "무효", "ok": False}]
    v = kit.duel.versus(result(rows, ["E1", "E2A"]), 1)
    assert [v.metrics["pass"][1][m].text for m in "ab"] == ["2/2", "1/2"]
    assert v.metrics["E5.core"][1]["b"].value is None and v.metrics["E5.core"][1]["b"].text == "하지 않음"
    assert v.metrics["three.pass"][1]["a"].text == "하지 않음"
    assert v.absent == {"b.E5": "이 과제는 하지 않았습니다", "b.E4A": "환경 문제로 무효가 된 시험입니다"}


def test_a_model_that_did_only_some_tasks_is_not_added_up(kit):
    """여덟 과제를 모두 한 모델이 둘 이상이면 그들끼리 합계를 견주고, 일부만 한 모델은 몇 개를 했는지만 적는다."""
    rows = [run(m, c) for m in "ab" for c in kit.duel.NAMES]
    rows += [
        run("c", c) if c in ("E1", "E2A") else run("c", c) | {"state": "미실행", "ok": False} for c in kit.duel.NAMES
    ]
    d = result(rows, ["E1", "E2A"])
    v = kit.duel.versus(d, 1)
    for key in ("pass", "time", "cost"):
        assert v.metrics[key][1]["c"].value is None and v.metrics[key][1]["c"].text == "2개만 시험"
    assert v.metrics["pass"][1]["a"].text == "8/8" and v.metrics["time"][1]["a"].value == 800
    assert v.metrics["one.pass"][1]["c"].text == "2/2"  # 첫째 대결은 셋 다 했다
    f = kit.duel.fields(d, v, 1)
    assert (
        f["say.pass"] == "과제 8개 가운데 Ana는 8개, Bea는 8개를 통과했습니다. Cleo는 2개만 시험해서 합계에서 뺐습니다"
    )
    assert "Cleo 5, 2개만" in f["few"] and f["tasks"] == "8"
    # 셋 다 한 과제만 견준 값은 따로 있다
    assert f["same"] == "2" and f["say.same"] == "Ana는 2개, Bea는 2개, Cleo는 2개를 통과했습니다"
    assert {m: v.metrics["same.time"][1][m].value for m in "abc"} == {"a": 200, "b": 200, "c": 200}


def test_what_is_said_comes_from_the_result(kit):
    rows = [run("a", "E1"), run("b", "E1", ok=False, cost_micro=0)]
    d = result(rows, ["E1"])
    f = kit.duel.fields(d, kit.duel.versus(d, 1), 1)
    assert (
        f["say.pass"] == "과제 1개 가운데 Ana는 1개를 통과했고, Bea는 하나도 통과하지 못했습니다"
        and f["causes"] == "결과 오류 1건"
    )
    assert f["say.cost"] == "Ana는 약 0.6센트, Bea는 0달러입니다" and "1개를 한 번씩" in f["few"]


def test_practice_runs_never_become_a_film(kit, tmp_path):
    (tmp_path / "r.json").write_text(json.dumps(result([run("a", "E1")], ["E1"]) | {"kind": "mock"}), "utf-8")
    with pytest.raises(LookupError, match="모의 시험"):
        kit.duel.load({"folder": ".", "results": "r.json", "files": ".", "sheets": {}}, tmp_path)


@pytest.mark.parametrize(
    "micro,said",
    [(0, "0달러"), (6_000, "약 0.6센트"), (76_938, "약 8센트"), (1_126_000, "약 1달러 13센트"), (999_600, "약 1달러")],
)
def test_money_is_read_aloud_the_way_people_say_it(kit, micro, said):
    assert kit.duel.spoken(micro) == said


@pytest.mark.parametrize("name,tail", [("excel_ai_battle", ""), ("excel_ai_battle_v2", "_v2")])
def test_the_second_episode_keeps_to_the_rules(kit, name, tail):
    """실제 에피소드의 설정. 녹화가 없는 PC 에서도 볼 수 있는 것만 본다."""
    path = HOME / f"episodes/{name}.json"
    d = kit.settings.shared(path, json.loads(path.read_text("utf-8")))  # 공통 템플릿의 장면과 안내까지 합친 것
    text = json.dumps(d, ensure_ascii=False)
    for never in ("세계 최초", "국내 최초", "화면 인식", "C:\\", "C:/", "github", "BGM", "승자", "압도"):
        assert never not in text
    kit.settings.Episode.model_validate(d)
    names = ["CAVLET_FilmKit3D_Preview"] if not tail else []  # 미리 보기는 첫 판의 것을 그대로 쓴다
    names += [f"CAVLET_Excel_AI_Battle_3D_{n}{tail}" for n in ("Demo", "Shorts", "Portfolio")]
    assert [f["final"] for f in d["films"].values()] == names
    said = " ".join(d["notices"])
    for told in ("컴퓨터 조작 기능을 쓴 것이 아닙니다", "화면 그림은 보내지 않았고", "자동화 기능", "3D 장면은", "잠정 값", "공식 영상이 아닙니다", "가렸습니다"):  # fmt: skip
        assert told in said


def test_an_action_with_no_pause_after_it_gives_its_spare_time_to_the_wait_before(kit):
    """식을 쓰자마자 다음 일을 시작한 녹화. hold 가 0 이면 결과에 머무는 대신 앞의 기다림을 더 보인다."""
    Action, Recording = kit.record.Action, kit.record.Recording  # noqa: N806
    acts = [Action(0, 10, "excel_read", "done"), Action(30, 41, "excel_write", "done"), Action(41.05, 47, "excel_format", "done")]  # fmt: skip
    rec = types.SimpleNamespace(key="가상", actions=acts, asked=0, last=60)
    rec.find, rec.room = Recording.find.__get__(rec), Recording.room.__get__(rec)
    shown = kit.settings.ScreenDemo(
        id="a",
        component="ScreenDemo",
        title="제목",
        seconds=14,
        take="가상",
        pick={"tool": "excel_write"},
        plan=1,
        hold=0,
    )
    wait, act = kit.board.spread(rec, shown, "가상")
    assert (wait.kind, act.kind, act.speed) == ("plan", "act", 1) and wait.frames + act.frames == 14 * 30
    assert wait.b == pytest.approx(30, abs=0.05) and wait.frames == 3 * 30
    with pytest.raises(kit.settings.Bad, match="다음 일이 시작됩니다"):
        kit.board.spread(rec, shown.model_copy(update={"hold": 1}), "가상")


def test_a_folder_list_fully_behind_the_excel_window_is_not_veiled(kit):
    """탐색기의 폴더 목록은 보이는 동안 늘 가리고, 화면을 꽉 채운 Excel 뒤로 완전히 들어간 뒤에만 가림막을 걷는다."""
    # 가림 검사(cut.check)가 쓰는 촬영본에는 track 속성이 없고 기록에만 있다
    size, excel, folders, name = (2560, 1528), [-11, -11, 2582, 1550], [254, 404, 231, 786], [1021, -11, 1550, 84]
    small, clear = [2041, 1276, 495, 228], [0, 0, 2560, 1600]  # 비서의 상태 표시창과, 화면 관리 프로그램의 투명 창
    take = types.SimpleNamespace(
        log={"covers": [[10, [[folders, [small]]]], [20, [[name, [small]], [folders, [small, excel]]]], [30, [[folders, [small, clear]]]]],
             "track": [[10, [0, 0], False, ["files", folders], None], [20, [0, 0], False, ["excel", excel], None]]},
        start=0, end=40, last_live=45,
    )  # fmt: skip
    seen = kit.duel.Desktop.__new__(kit.duel.Desktop)
    kit.duel.E.SRC, was = size, kit.duel.E.SRC
    try:
        seen.setup(take, size)
        veiled = {t: set(seen.hidden(t)) for t in (15, 20.1, 25, 35)}
    finally:
        kit.duel.E.SRC = was
    assert tuple(folders) in veiled[15] and tuple(folders) in veiled[20.1]  # Excel 이 막 떴을 때는 아직 가린다
    assert veiled[25] == {tuple(name)}  # 계정 이름의 자리는 그대로 가린다
    assert tuple(folders) in veiled[35]  # 투명한 창은 덮은 것으로 치지 않는다


def test_the_result_is_said_as_a_sentence(kit):
    """소리 내어 읽을 글이다. 하나도 못 한 것, 하지 않은 것도 말이 되게 적는다."""
    rows = [run("k-exaone", "E1", ok=False), run("claude haiku", "E1"), run("claude sonnet", "E1")]
    rows += [run("k-exaone", "E2A", ok=False), run("claude haiku", "E2A", ok=False), run("claude sonnet", "E2A")]
    rows += [
        run("k-exaone", "E3B"),
        run("claude haiku", "E3B"),
        run("claude sonnet", "E3B") | {"state": "미실행", "ok": False},
    ]
    d = result(rows, ["E1", "E2A"])
    for m, name in zip(
        d["sets"]["E"]["models"], ("K-EXAONE 2.5", "Claude Haiku 5.5", "Claude Sonnet 5.6"), strict=True
    ):
        m["label"] = name
    f = kit.duel.fields(d, kit.duel.versus(d, 1), 1)
    assert (
        f["say.one"]
        == "과제 2개 가운데 엑사원은 하나도 통과하지 못했고, Claude Haiku는 1개, Claude Sonnet은 2개를 통과했습니다"
    )
    assert f["say.two"].endswith("Claude Sonnet은 시험하지 않았습니다")
    assert f["say.time"] == "엑사원은 3분 20초, Claude Haiku는 3분 20초, Claude Sonnet은 3분 20초가 걸렸습니다"


def test_why_a_model_waited_and_failed_is_counted_from_the_record(kit):
    """기다린 시간과 움직인 시간, 실패한 까닭, 오래 걸린 답. 문구에 손으로 적지 않고 기록에서 센다."""
    rows = [run("k-exaone", "E1", ok=False, cause="호출 한도 초과", model_s=3084.0, ui_s=246.0, calls=4)]
    rows += [run("k-exaone", "E2A", ok=False, cause="시간 제한 초과", model_s=0.0, ui_s=0.0, calls=0)]
    rows += [run("k-exaone", "E3B", ok=False, cause="호출 한도 초과", model_s=0.0, ui_s=0.0, calls=0)]
    rows += [run("b", "E1"), run("b", "E2A", ok=False, cause="계산 오류"), run("b", "E3B")]
    d = result(rows, ["E1", "E2A", "E3B"])
    v = kit.duel.versus(d, 1)
    f = kit.duel.fields(d, v, 1, {"k-exaone": [3.0, 9.0, 100.0, 300.0], "b": [1.0]})
    assert (f["k-exaone.wait.about"], f["k-exaone.hands.about"]) == ("약 51분", "약 4분")
    assert (f["k-exaone.slow"], f["k-exaone.slow.share"], f["k-exaone.quick"]) == ("2번", "97퍼센트", "2번")
    assert "b.slow" not in f  # 녹화에 남은 호출이 결과의 호출 수와 다르면 세지 않는다
    assert f["k-exaone.why"] == "호출 한도 초과 2건, 시간 제한 초과 1건" and f["b.why"] == "계산 오류 1건"
    assert f["say.why"] == "k-exaone는 호출 한도 초과가 2건, Bea는 계산 오류가 1건으로 가장 많았습니다"
    got = {k: [v.metrics[f"why.{k}"][1][m].text for m in ("k-exaone", "b")] for k in ("limit", "wrong", "tool")}
    assert got == {"limit": ["3건", "0건"], "wrong": ["0건", "1건"], "tool": ["0건", "0건"]}


def test_every_reason_to_fail_has_its_place(kit, monkeypatch):
    """한도, 모델의 답, 프로그램 가운데 어디에도 들지 않는 까닭이 있으면 합이 맞지 않는다."""
    monkeypatch.syspath_prepend(str(HOME.parents[1]))
    from demo.benchmark import hangul

    placed = [c for group in kit.duel.WHY.values() for c in group[1]]
    assert sorted(placed) == sorted({*hangul.CAUSES, hangul.OTHER} - {hangul.USER})


@pytest.mark.parametrize(
    "text,said",
    [
        ("2개 과제 가운데 1개, 0개", "두 개 과제 가운데 한 개, 영 개"),
        ("8군데, 70개, 20명, 12번", "여덟 군데, 칠십 개, 스무 명, 열두 번"),
        ("55분 53초와 10분", "오십오 분 오십삼 초와 십 분"),
        ("1,270줄과 150건, 10만 원", "천이백칠십 줄과 백오십 건, 십만 원"),
        ("약 0.6센트, 0달러", "약 영 점 육 센트, 영 달러"),
        ("3D 장면과 E2A", "3D 장면과 E2A"),
    ],
)
def test_numbers_are_read_out_in_korean(kit, text, said):
    assert kit.voice.numbers(text) == said


def test_every_tool_that_was_used_has_a_korean_name(kit):
    """화면에 도구의 영어 이름이 그대로 나오면 보는 사람이 모른다."""
    from app.agents.harness import ACTION_LABEL

    assert not {n for n in ACTION_LABEL if n.startswith("excel_")} - set(kit.duel.SAYS)
    assert kit.duel.called("desktop_launch_application") == "프로그램 열기"
    assert not [n for n in ACTION_LABEL if re.search("[a-z]", kit.duel.called(n))]


def test_every_formula_sent_is_kept_as_it_was(kit):
    """여러 줄에 채운 같은 식은 한 번만 적는다. 머리글은 식이 아니다."""
    cells = ["머리글", "=I2*J2", "=N2*K2", "=IF(P2=0,0,R2/P2)"]
    row = {"tool": "excel_write", "args": {"blocks": [{"at": "N1", "values": [cells[:1], cells[1:], cells[1:]]}]}}
    assert kit.duel.sent(row).split("\n") == cells[1:]


def test_a_long_formula_ends_with_an_ellipsis_where_the_room_ends(kit):
    """자리가 모자라면 들어가는 만큼만 보이고, 뒤가 더 있다는 것을 줄임표로 알린다."""
    f = types.SimpleNamespace(getlength=lambda s: 10 * len(s))
    assert kit.parts.laid("=A1+B12\n=C3", f, 60, 6) == ["=A1+B", "12", "=C3"]  # 숫자의 한가운데서는 나누지 않는다
    short = kit.parts.laid("=SUM(A,B,C,D,E,F)", f, 60, 2)
    assert short == ["=SUM(A", ",B,C,…"]
    assert all(f.getlength(line) <= 60 for line in short)


def test_the_click_mark_goes_away_after_the_picture_stops(kit):
    """먼저 끝난 칸은 마지막 화면에 멈춘다. 누른 표시까지 얼어붙으면 안 된다."""
    R = kit.record
    pen = types.SimpleNamespace(
        theme=types.SimpleNamespace(motion=types.SimpleNamespace(ripple=0.5)),
        c=types.SimpleNamespace(accent="#FFDD55"),
        disc=lambda *a, **k: "원",
        put=lambda im, lay, at, fade=1.0: drawn.append(round(fade, 2)),
    )
    hit = R.Click(10.0, 100, 100, "excel")
    rec = types.SimpleNamespace(clicked=lambda t, w: [hit], frozen=lambda t: False, targets={}, window=lambda t: None)
    drawn = []
    draw = lambda later: kit.parts.ClickRipple.draw(pen, None, rec, 10.0, 32, lambda x, y: (x, y), 1, later)  # noqa: E731
    draw(0.0), draw(0.25)
    assert drawn == [1.0, 0.5]
    draw(0.6)
    assert len(drawn) == 2


def test_the_last_formula_stays_while_the_model_reads_the_sheet_again(kit):
    """표를 읽는 일은 보낸 값이 없다. 그때 옆 칸이 비면 방금 보낸 식을 읽을 수 없다."""
    R = kit.record
    acts = [R.Action(1, 2, "excel_write", "TYPING", args="=B2"), R.Action(3, 5, "excel_read", "VERIFYING")]
    rec = R.Recording("가", (10, 10), 0, 0, 9, 9, [], acts, [], [])
    assert rec.last_sent(0.5) is None
    assert [rec.last_sent(t).args for t in (1.5, 2.5, 4)] == ["=B2"] * 3


def test_the_camera_stays_with_the_cell_not_the_end_of_a_long_formula(kit):
    """수식을 치는 동안 글자 커서는 오른쪽으로 멀리 간다. 그 끝을 쫓으면 화면이 칸마다 좌우로 오간다."""
    carets = [
        (0, (100, 400, 34)),
        (1, (700, 400, 34)),
        (2, (1500, 400, 34)),
        (3, (220, 400, 34)),
        (4, (900, 400, 34)),
        (5, (950, 440, 34)),
    ]
    assert [c[0] for _, c in kit.duel.cells(carets)] == [100, 100, 100, 220, 220, 950]


def test_a_cost_that_grows_keeps_one_size_that_always_fits(kit):
    """끝의 0 을 적지 않아 마지막 비용이 도중의 비용보다 짧을 때가 있다. 그 크기로 적으면 도중에 넘친다."""
    pen = types.SimpleNamespace(font=lambda z, _: types.SimpleNamespace(getlength=lambda s: 0.5 * z * len(s)))
    assert kit.parts.steady(pen, {"$0.00815"}, 128) == 32
    assert kit.parts.steady(pen, {"$0.006081", "$0.00815"}, 128) == 28


def test_the_words_of_a_thumbnail_never_cover_the_object(kit):
    """썸네일은 문구가 크다. 물체는 문구의 오른쪽이나 아래 가운데 넓은 쪽에 담는다."""
    wide, left = (90, 60, 1740, 210), (90, 300, 820, 480)
    for box in (wide, left):
        x0, y0, x1, y1 = kit.render.clear(box, (1920, 1080))
        assert x0 >= box[0] + box[2] or y0 >= box[1] + box[3]
        assert 0 < x0 < x1 < 1920 and 0 < y0 < y1 < 1080 and (x1 - x0) * (y1 - y0) > 0.4 * 1920 * 1080
    d = json.loads((HOME / "episodes/excel_ai_battle.json").read_text("utf-8"))
    for t in d["thumbs"]:  # 문구 자리가 너무 커서 물체가 작아지지 않는다
        x0, y0, x1, y1 = kit.render.clear(tuple(t["box"]), (1920, 1080))
        assert (x1 - x0) * (y1 - y0) > 0.4 * 1920 * 1080
