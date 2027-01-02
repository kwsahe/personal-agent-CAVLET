"""영상 도구의 재사용: 바뀐 것만 다시 만들고, 낡은 것은 남기지 않는다. Blender 도, 모델도, 음성 도구도 쓰지 않는다."""

import copy
import dataclasses
import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from tests.test_filmkit3d import DATA, HOME, LOGO, kit, show  # noqa: F401 준비물

TABLE = {"component": "ModelTable", "rows": ["pass"], "title": "표"}
CHART = {"component": "ModelChart", "metrics": ["cost"], "title": "비용"}
CARDS = {"component": "ExecutionMetrics", "items": [{"label": "줄", "value": "많음"}]}


@pytest.fixture
def battle(kit, show):  # noqa: F811
    """두 모델을 견준 가상 결과가 든 에피소드."""

    def make(*scenes, change=lambda v: None, **more):
        s, R = show(*scenes, **more), kit.record  # noqa: N806
        rivals = [R.Rival("a", "가 모델", "#2F6BFF"), R.Rival("b", "나 모델", "#F2A33A")]
        score = lambda *n: {r.id: R.Score(f"{x}개", x, (x,), 8) for r, x in zip(rivals, n, strict=True)}  # noqa: E731
        s.material.versus = R.Versus(rivals, {"pass": ("통과", score(1, 3)), "cost": ("비용", score(2, 5))})
        change(s.material.versus)
        s.material.__post_init__()
        return s

    return make


def marks(kit, s, target="demo"):  # noqa: F811
    return kit.make.marks(s, kit.board.sheet(s, target))


def test_one_changed_number_remakes_only_the_scenes_that_show_it(kit, battle):  # noqa: F811
    """결과 숫자 하나가 바뀌면 그 숫자를 보이는 장면과, 그 장면에서 넘어오는 다음 장면만 다시 만든다."""
    scenes = (CARDS, TABLE, CARDS | {"title": "가"}, CARDS | {"title": "나"}, CHART)

    def better(v):
        title, scores = v.metrics["pass"]
        v.metrics["pass"] = title, scores | {"a": kit.record.Score("2개", 2, (2,), 8)}

    before, after = marks(kit, battle(*scenes)), marks(kit, battle(*scenes, change=better))
    assert [a == b for a, b in zip(before, after, strict=True)] == [True, False, False, True, True]


def test_a_scene_that_reads_more_than_its_mark_covers_is_stopped(kit, battle):  # noqa: F811
    """장면이 지문에 없는 자료를 읽으면 결과가 바뀌어도 낡은 그림이 남는다. 만들지 못하게 막는다."""
    s = battle(CARDS, TABLE)
    sheet = kit.board.sheet(s, "demo")
    with kit.make.watched(s, sheet.shots[1]):
        s.material.versus.metric("pass")
    with pytest.raises(kit.settings.Bad, match="지문에 없는 자료"), kit.make.watched(s, sheet.shots[1]):
        s.material.versus.metric("cost")
    with pytest.raises(kit.settings.Bad, match="지문에 없는 자료"), kit.make.watched(s, sheet.shots[0]):
        next(iter(s.material.takes.values()))
        s.material.takes[next(iter(s.material.takes))]


def test_another_recording_does_not_touch_scenes_that_do_not_use_it(kit, battle):  # noqa: F811
    """녹화가 늘거나 한 녹화의 결과가 바뀌어도, 그 녹화를 쓰지 않는 장면은 그대로다."""
    demo = {"component": "ScreenDemo", "take": "first", "pick": {"tool": "shape_table"}, "seconds": 12, "hold": 0.6}
    s = battle(CARDS, demo, CARDS | {"title": "끝"})
    base = marks(kit, s)
    first = next(iter(s.material.takes))
    s.material.takes["new"] = dataclasses.replace(s.material.takes[first], key="new", seal="다른 녹화")
    assert marks(kit, s) == base
    s.material.takes[first] = dataclasses.replace(s.material.takes[first], seal="다시 찍음")
    assert [a == b for a, b in zip(base, marks(kit, s), strict=True)] == [True, False, False]


def test_changing_only_what_is_said_makes_no_picture_again(kit, battle):  # noqa: F811
    a, b = battle(CARDS, LOGO), battle(CARDS | {"say": ["새 해설입니다."]}, LOGO)
    assert marks(kit, a) == marks(kit, b)
    jobs = [kit.render.jobs(s, [kit.board.sheet(s, "demo")])[0].folder.name for s in (a, b)]
    assert jobs[0] == jobs[1]


def test_versions_share_one_store(kit, show, tmp_path):  # noqa: F811
    """새 판을 만들어도 앞 판에서 그린 3D 와 만든 음성을 다시 쓴다."""
    jobs = []
    for v in ("v1", "v2"):
        s = show(LOGO, version=v, out=f"out/{v}", store="out/store")
        jobs.append(kit.render.jobs(s, [kit.board.sheet(s, "demo")])[0].folder)
    assert jobs[0] == jobs[1] and (tmp_path / "out/store") in jobs[0].parents


def test_a_longer_drawing_is_cut_to_fit_what_is_said(kit, show):  # noqa: F811
    """3D 를 넉넉히 그려 두면 해설에 맞춰 장면 길이를 바꿔도 다시 그리지 않는다."""
    jobs = []
    for sec in (2.0, 3.5):
        s = show(LOGO | {"seconds": sec, "drawn": 4.0}, DATA | {"seconds": sec, "drawn": 4.0})
        sheet = kit.board.sheet(s, "demo")
        jobs.append([j.folder for j in kit.render.jobs(s, [sheet])])
        assert [j.body["seconds"] for j in kit.render.jobs(s, [sheet])] == [4.0, 4.0]
    assert jobs[0] == jobs[1]
    with pytest.raises(kit.settings.Bad, match="그려 두는 길이"):
        show(LOGO | {"seconds": 5.0, "drawn": 4.0})


# ── 자막 ──


def test_two_films_sharing_a_drawing_get_the_longer_one(kit, show):  # noqa: F811
    """같은 그림을 한쪽은 2초, 다른 쪽은 3초 쓰면 3초만큼 준비한다."""
    s = show(LOGO | {"drawn": 4.0}, LOGO | {"drawn": 4.0, "seconds": 3.0})
    (j,) = kit.render.jobs(s, [kit.board.sheet(s, "demo")])
    assert j.shot.frames == 90


def test_a_sentence_may_run_into_the_next_scene_only_when_told(kit, show):  # noqa: F811
    """짧은 장면 둘에 한 문장을 잇는다. 다음 장면의 해설은 앞의 말이 끝난 뒤에 시작한다."""
    long = {"say": ["직접 만든 컴퓨터 유스로 엑셀을 조작합니다"]}
    with pytest.raises(kit.settings.Bad, match="해설이 장면보다"):
        kit.board.sheet(show(LOGO | {"seconds": 1.5} | long), "demo")
    s = show(
        LOGO | {"id": "a", "seconds": 1.5, "spill": 2.5} | long,
        LOGO | {"id": "b", "seconds": 5.0, "say": ["다음 말입니다"]},
    )
    sheet = kit.board.sheet(s, "demo")
    (_, end, _), (start, _, _) = sheet.shots[0].lines[0], sheet.shots[1].lines[0]
    assert end > sheet.shots[1].start / 30 and start > end
    rows = kit.voice.place(sheet, [3.0, 1.0], 1.1)
    assert rows[0][1] == 3.15 and rows[1][0] > rows[0][1]


def test_a_long_sentence_becomes_short_captions(kit):  # noqa: F811
    """한 번에 두 줄을 넘지 않는다. 말이 쉬는 곳이 있으면 거기에서 나누고, 글자는 하나도 빠지지 않는다."""
    said = "과제 8개 가운데 엑사원은 1개, Claude Haiku는 3개를 통과했습니다. Claude Sonnet은 3개만 시험해서 합계에서 뺐습니다"
    rows = kit.board.captions(10.0, 20.0, said, 22)
    assert len(rows) >= 2 and rows[0][0] == 10.0 and rows[-1][1] == 20.0
    assert all(b == c for (_, b, _), (c, _, _) in zip(rows, rows[1:], strict=False))
    assert all(len(t.split("\n")) <= 2 and max(map(len, t.split("\n"))) <= 22 + 6 for _, _, t in rows)
    assert " ".join(" ".join(t.split()) for _, _, t in rows) == said
    assert rows[0][2].replace("\n", " ").endswith(("1개,", "통과했습니다."))
    near = rows[0][1]
    assert kit.board.captions(10.0, 20.0, said, 22, [near + 0.3])[0][1] == near + 0.3  # 쉬는 곳에 맞춘다
    assert kit.board.captions(0, 2, "짧은 문장입니다.", 22) == [(0, 2, "짧은 문장입니다.")]
    said = "Claude Haiku는 3개, Claude Sonnet은 3개만 시험했습니다."
    assert [t for _, _, t in kit.board.captions(0, 6, said, 15)] == [
        "Claude Haiku는\n3개,",
        "Claude Sonnet은\n3개만 시험했습니다.",
    ]
    spoken = lambda t: t.replace("56분", "오십육 분").replace("13분", "십삼 분")  # noqa: E731
    said = "걸린 시간은 엑사원이 약 56분, Claude Haiku가 약 13분입니다."
    early, right = (kit.board.captions(0, 6, said, 15, (), f)[0][1] for f in (str, spoken))
    assert right > early  # 숫자는 눈으로 보는 것보다 길게 읽는다


# ── 가림 검사 ──


def test_only_new_recordings_are_looked_at_for_masks(kit, show):  # noqa: F811
    s, asked = show(LOGO), []

    def look(names):
        asked.append(list(names))
        return [f"{n}: 확인" for n in names]

    s.material.check = look
    s.material.veils = {"a": "1", "b": "1"}
    kit.make.covered(s)
    kit.make.covered(s)
    s.material.veils |= {"b": "2", "c": "1"}
    kit.make.covered(s)
    assert asked == [["a", "b"], ["b", "c"]]


def test_a_mask_check_that_stops_is_not_written_down_as_done(kit, show):  # noqa: F811
    s = show(LOGO)
    s.material.veils = {"a": "1"}

    def broken(_):
        raise SystemExit("가려지지 않은 프레임이 있습니다")

    s.material.check = broken
    with pytest.raises(SystemExit):
        kit.make.covered(s)
    s.material.check = lambda names: [f"{n}: 확인" for n in names]
    assert kit.make.uncovered(s) == ["a"]


# ── 3D 의 사이 프레임 ──


def drawn(n):
    """천천히 움직이다 30번째부터 크게 뛰는 그림."""
    im = Image.new("RGB", (64, 36), (20, 24, 40))
    x = n * 0.2 if n < 30 else (n - 30) * 9 % 50
    ImageDraw.Draw(im).rectangle((x, 8, x + 12, 24), fill=(60 + n % 2, 70, 90) if n < 30 else (250, 220, 40))
    return im


@pytest.fixture
def fake_blender(kit, monkeypatch):  # noqa: F811
    asked = []

    class Fake:
        def __init__(self, cmd, **_):
            body = json.loads(Path(cmd[-1]).read_text("utf-8"))
            asked.append(body["frames"])
            for n in body["frames"]:
                drawn(n).save(Path(body["out"]) / f"{n:05}.png")
            self.stdout = iter(f"FRAME {n} 0.1\n" for n in body["frames"])

        def wait(self):
            return 0

    monkeypatch.setattr(kit.render, "blender", lambda: "blender")
    monkeypatch.setattr(kit.render.subprocess, "Popen", Fake)
    return asked


def test_slow_movement_is_drawn_every_other_frame(kit, show, fake_blender):  # noqa: F811
    """느린 구간의 사이 프레임은 앞뒤의 평균으로 채운다. 크게 움직이는 곳은 모두 그린다."""
    s = show(LOGO)
    (j,) = kit.render.jobs(s, [kit.board.sheet(s, "demo")])
    every = list(range(j.shot.frames))
    kit.render.draw(j, every)
    done = sorted(n for f in fake_blender for n in f)
    assert all(j.have(n) for n in every) and len(set(done)) == len(done)
    assert {n for n in every if n > 30} <= set(done) and len(done) < len(every) - 10
    filled = next(n for n in every if n not in done)
    with Image.open(j.path(filled)) as im, Image.open(j.path(filled - 1)) as a, Image.open(j.path(filled + 1)) as b:
        assert im.tobytes() == Image.blend(a.convert("RGB"), b.convert("RGB"), 0.5).tobytes()


def test_a_scene_with_a_playing_screen_is_drawn_whole(kit, show, fake_blender, monkeypatch):  # noqa: F811
    """녹화가 도는 화면을 평균 내면 마우스가 둘로 보인다."""
    s = show({"component": "Scene3D", "scene": "laptop", "take": "first", "pick": {"tool": "shape_table"}})
    (j,) = kit.render.jobs(s, [kit.board.sheet(s, "demo")])
    monkeypatch.setattr(j, "screens", lambda _: ["x.jpg"])
    kit.render.draw(j, list(range(j.shot.frames)))
    assert fake_blender == [list(range(j.shot.frames))]


def test_which_scenes_play_a_recording_is_read_from_the_code(kit):  # noqa: F811
    text = (HOME / "filmkit3d/blender/scenes.py").read_text("utf-8")
    plays = {n for n, body in re.findall(r"\ndef (\w+)\(k: Kit\) -> Frame:(.*?)(?=\ndef |\nSCENES)", text, re.S) if "k.play(" in body}  # fmt: skip
    assert not plays & kit.render.CALM and kit.render.CALM <= set(re.findall(r"\ndef (\w+)\(k: Kit\)", text))


# ── 해설 ──


def spoken(*lines, **more):
    voices = {"가상": {"notice": "가상 음성입니다."}}
    return {"scenes": [CARDS | {"say": [x], "seconds": 4.0} for x in lines], "more": {"voices": voices} | more}


def test_only_new_sentences_are_asked_for(kit, show):  # noqa: F811
    """문장을 끼워 넣어도 뒤의 음성을 다시 만들지 않는다. 음성의 이름은 차례가 아니라 내용이다."""
    a = spoken("첫 문장입니다.", "둘째 문장입니다.")
    s = show(*a["scenes"], **a["more"])
    script = kit.voice.write(s, [kit.board.sheet(s, "demo")], "가상")
    first = [x["id"] for x in json.loads(script.read_text("utf-8"))["lines"]]
    (script.parent / "audio").mkdir()
    for n in first:
        (script.parent / f"audio/{n}.flac").write_bytes(b"x")
    b = spoken("첫 문장입니다.", "끼워 넣은 문장입니다.", "둘째 문장입니다.")
    s = show(*b["scenes"], **b["more"])
    sheet = kit.board.sheet(s, "demo")
    assert kit.voice.missing(s, sheet, "가상") == ["끼워 넣은 문장입니다."]
    rows = json.loads(kit.voice.write(s, [sheet], "가상").read_text("utf-8"))["lines"]
    assert [x["caption"] for x in rows] == ["끼워 넣은 문장입니다."]


def test_two_films_ask_for_a_shared_sentence_once(kit, show):  # noqa: F811
    a = spoken("같은 문장입니다.")
    s = show(*a["scenes"], **a["more"])
    p = kit.voice.write(s, [kit.board.sheet(s, t) for t in ("demo", "portfolio")], "가상")
    assert len(json.loads(p.read_text("utf-8"))["lines"]) == 1


def test_a_sentence_read_differently_is_a_new_sentence(kit, show):  # noqa: F811
    """자막이 같아도 읽는 말이나 목소리 설정이 바뀌면 옛 음성을 쓰지 않는다."""
    a = spoken("CAVLET입니다.")
    ids = []
    for more in ({}, {"aloud": {"CAVLET": "캐블릿"}}, {"voices": {"가상": {"notice": "가", "tool": {"voice": "b"}}}}):
        s = show(*a["scenes"], **(a["more"] | more))
        ids.append(json.loads(kit.voice.write(s, [kit.board.sheet(s, "demo")], "가상").read_text("utf-8"))["lines"][-1]["id"])  # fmt: skip
    assert len(set(ids)) == 3


# ── 검사 ──


def test_words_on_the_screen_are_read_only_in_new_pieces(kit, show, monkeypatch, tmp_path):  # noqa: F811
    import importlib

    check = importlib.import_module("filmkit.check")
    s = show(CARDS, CARDS | {"title": "둘"})
    sheet = kit.board.sheet(s, "demo")
    files = kit.make.pieces(s, sheet)
    for p in files:
        p.write_bytes(b"x")
    film, read = kit.make.names(s, sheet), []
    film.write_bytes(b"film")
    monkeypatch.setattr(check.O, "private", lambda p, look: (read.append(p.name), (3, [{"video": p.name, "at": 0.5, "what": "이메일"}] if p == files[1] else []))[1])  # fmt: skip
    look = {"이메일": re.compile("@")}
    kit.make.signed(film, files)
    n, hits = check.eyes(s, sheet, look)
    assert sorted(read) == sorted(p.name for p in files) and n == 6
    assert [(h["video"], h["at"]) for h in hits] == [(film.name, 2.5)]  # 완성 영상의 시각으로 옮겨 적는다
    assert check.eyes(s, sheet, look) == (n, hits) and len(read) == 2
    check.eyes(s, sheet, look | {"전화": re.compile("010")})  # 찾는 말이 늘면 다시 읽는다
    assert len(read) == 4
    film.write_bytes(b"other")  # 그 조각들로 만든 영상이 아니면 영상 전체를 읽는다
    check.eyes(s, sheet, look)
    assert read[-1] == film.name


def test_an_old_film_is_not_passed_off_as_the_new_one(kit, battle, monkeypatch):  # noqa: F811
    """그래프의 숫자만 바뀌면 자막과 편집표는 그대로다. 그래도 옛 영상과 옛 완성본은 통과하지 못한다."""
    import importlib

    check = importlib.import_module("filmkit.check")
    scene = CHART | {"say": ["비용을 봅니다."]}
    s = battle(scene)
    object.__setattr__(s.episode.films["demo"], "final", "완성")  # 설정은 얼려 둔다
    sheet, film = kit.board.sheet(s, "demo"), kit.make.names(s, kit.board.sheet(s, "demo"))
    files = kit.make.pieces(s, sheet)
    film.write_bytes(b"film")
    kit.make.signed(film, files)
    assert check.fresh(s, sheet)[0] == "통과"
    assert check.upload(s, sheet)[0][0] == "미확인"  # 아직 내보내지 않은 것을 통과로 적지 않는다

    monkeypatch.setattr(check, "picture", lambda p: p.read_bytes())
    final = s.out / "final/완성.mp4"
    final.parent.mkdir()
    final.write_bytes(b"film")
    final.with_suffix(".srt").write_text("1\n00:00:00,000 --> 00:00:01,000\n비용을\n봅니다.\n", "utf-8")
    assert [r[0] for r in check.upload(s, sheet)] == ["통과", "통과"]
    final.with_suffix(".srt").write_text("1\n00:00:00,000 --> 00:00:01,000\n시간을 봅니다.\n", "utf-8")
    final.write_bytes(b"old")
    assert [r[0] for r in check.upload(s, sheet)] == ["확인 필요", "확인 필요"]

    def dearer(v):
        v.metrics["cost"][1]["b"] = dataclasses.replace(v.metrics["cost"][1]["b"], text="9개", value=9)

    new = battle(scene, change=dearer)
    again = kit.board.sheet(new, "demo")
    assert kit.board.srt(again) == kit.board.srt(sheet)
    row = check.fresh(new, again)
    assert row[0] == "확인 필요" and "낡은 장면" in row[2]
    film.write_bytes(b"touched")
    assert "뒤에 바뀌었습니다" in check.fresh(s, sheet)[2]


# ── 만들기 전에 알리기 ──


def test_the_amount_of_work_is_told_before_it_starts(kit, show, fake_blender):  # noqa: F811
    s = show(CARDS, LOGO)
    sheets = [kit.board.sheet(s, "demo")]
    rows = {r.what: r for r in kit.make.plan(s, sheets)}
    assert (rows["3D 프레임"].left, rows["3D 프레임"].all) == (60, 60) and rows["3D 프레임"].seconds is None
    kit.make.learned(s, "3d", 120.0, 60)
    rows = {r.what: r for r in kit.make.plan(s, sheets)}
    assert rows["3D 프레임"].seconds == 120
    kit.render.ready(s, sheets)
    assert {r.what: r for r in kit.make.plan(s, sheets)}["3D 프레임"].left == 0


# ── 다음 편 ──


def test_an_episode_borrows_scenes_from_a_shared_template(kit, show, tmp_path):  # noqa: F811
    """에피소드에는 바뀌는 것만 적는다. 문구의 {app} 은 에피소드의 words 에서 온다."""
    shared = {"scenes": {"rules": CARDS | {"title": "{app}로 하는 일", "seconds": 3.0}}, "notices": ["공통 안내"]}
    (tmp_path / "shared.json").write_text(json.dumps(shared, ensure_ascii=False), "utf-8")
    s = show({"use": "rules", "seconds": 5.0}, LOGO, template="shared.json", words={"app": "파워포인트"}, notices=["이 편의 안내"])  # fmt: skip
    first = s.film("demo").scenes[0]
    assert (first.title, first.seconds, first.component) == ("파워포인트로 하는 일", 5.0, "ExecutionMetrics")
    assert s.episode.notices == ["이 편의 안내"]
    with pytest.raises(kit.settings.Bad, match="공통 템플릿에 없는 장면입니다: rulez"):
        show({"use": "rulez"}, template="shared.json", words={"app": "가"})


def test_what_is_kept_of_a_recording_covers_everything_it_says(kit, battle):  # noqa: F811
    """행동의 이름, 채점 결과, 비용처럼 화면에 나오는 것이 바뀌면 지문도 바뀐다."""
    rec = copy.copy(next(iter(battle(CARDS).material.takes.values())))
    for change in ({"verdict": "실패"}, {"passed": False}, {"end": 31}, {"request": ["다른 요청"]}, {"actions": []}):
        assert dataclasses.replace(rec, **change).looks() != rec.looks()


def test_the_shared_template_names_no_program(kit, show):  # noqa: F811
    """공통 템플릿에 프로그램의 이름이 박혀 있으면 다음 편에서 틀린 말이 나온다. 프로그램은 에피소드의 words 로만 들어온다."""
    shared = json.loads((HOME / "templates/battle.json").read_text("utf-8"))
    text = json.dumps({k: v for k, v in shared.items() if k != "aloud"}, ensure_ascii=False)  # 발음표에는 있어도 된다
    assert not re.search("엑셀|Excel|파워포인트|한글 문서|매출", text)
    d = json.loads((HOME / "episodes/excel_ai_battle_v2.json").read_text("utf-8"))
    used = {s["use"] for f in d["films"].values() for s in f["scenes"] if "use" in s}
    assert used <= set(shared["scenes"]) and len(used) >= 10
    words = d["words"] | {"app": "PowerPoint", "app.ko": "파워포인트"}
    rules = kit.settings.fill(shared["scenes"]["flow"], words)
    assert "PowerPoint" in json.dumps(rules, ensure_ascii=False)


# ── 결과에서 나온 숫자 ──


def test_a_changed_result_changes_every_place_that_says_it(kit, battle):  # noqa: F811
    """결과 파일의 값 하나를 바꾸면 제목, 해설, 자막, 표가 함께 바뀌고 옛 값은 어디에도 남지 않는다."""
    from tests.test_filmkit3d import result, run

    table = {"component": "ModelTable", "rows": ["time", "cost"], "title": "[[{a.time}]]", "note": "{b.cost}"}
    scene = table | {"seconds": 12.0, "say": ["{say.time}.", "{say.cost}."]}

    def told(seconds):
        d = result([run("a", "E1", felt_s=seconds), run("b", "E1", felt_s=50.0, cost_micro=41000)], ["E1"])
        v = kit.duel.versus(d, 1)
        s = battle(scene)
        s.material.versus, s.material.fields = v, s.material.fields | kit.duel.fields(d, v, 1)
        sheet = kit.board.sheet(s, "demo")
        shot = sheet.shots[0]
        seen = (shot.spec.title, v.metrics["time"][1]["a"].text, kit.board.srt(sheet), kit.board.script(sheet, "편"))
        return seen, marks(kit, s)

    (old, was), (new, now) = told(100.0), told(222.0)
    assert all("1분 40초" in x for x in old) and all("3분 42초" in x for x in new)
    assert not any("1분 40초" in x for x in new) and was != now


# ── 썸네일 ──


def test_a_thumbnail_is_made_from_the_covered_recording(kit, show, tmp_path):  # noqa: F811
    import importlib

    cover = importlib.import_module("filmkit.cover")
    s = show(LOGO)
    take = next(iter(s.material.takes))
    w, h = s.material.takes[take].size
    pane = {"take": take, "at": 1.0, "box": [0, 0, w // 2, h // 2]}
    Cover = kit.settings.Cover  # noqa: N806
    for place, panes in (("top", [pane, pane]), ("left", [pane])):
        c = Cover.model_validate({"file": "T", "words": ["큰 글자", "[[강조]]"], "place": place, "panes": panes})
        assert cover.cover(s, c).size == (1280, 720)
    with pytest.raises(kit.settings.Bad, match="벗어납니다"):
        cover.cover(
            s, c.model_copy(update={"panes": [kit.settings.CoverPane(**pane | {"box": (w - 50, 0, 200, 100)})]})
        )
    with pytest.raises(kit.settings.Bad, match="줄여 주세요"):
        cover.cover(
            s, c.model_copy(update={"words": ["아주 길어서 작은 화면에서는 도저히 읽을 수 없는 문구입니다 정말로"]})
        )


# ── 녹화 읽기 ────────────────────────────────────────────────


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg 가 없습니다")
def test_a_fast_scene_reads_only_its_frames_and_sees_the_same(kit, tmp_path, monkeypatch):  # noqa: F811
    """배속 장면은 쓸 프레임만 받는다. 그림은 모두 받았을 때와 한 점도 다르지 않아야 한다."""
    duel = kit.duel
    cut = "select=not(mod(n\\,3))+not(mod(n\\,7)),scale=64:36"  # 실제 녹화처럼 프레임 사이가 고르지 않다
    make = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=120", "-vf", cut]
    subprocess.run([*make, "-fps_mode", "passthrough", "-c:v", "ffv1", str(tmp_path / "film_desktop.mkv")], check=True)
    monkeypatch.setattr(duel.E, "RAW", tmp_path)
    monkeypatch.setattr(duel.E, "SRC", (64, 36))
    monkeypatch.setattr(duel.T, "EDGE", 64)
    log = {"covers": [[100.0, []]], "track": []}
    take = SimpleNamespace(stem="film", start=100.0, last_live=219.0, log=log)
    times = [103.3 + i * 8 / 30 for i in range(420)] + [218.7, 230.0]  # 마지막은 녹화가 끝난 뒤의 시각

    def seen(some):
        d = duel.Desktop(take, times[0])
        if some:
            d.only(times)
        try:
            return [d.at(t).tobytes() for t in times]
        finally:
            d.close() if some else d.p.kill()

    whole = seen(False)
    assert len(set(whole)) > 300 and seen(True) == whole
    d = duel.Desktop(take, times[0])
    d.only(times)
    with pytest.raises(LookupError, match="미리 적지 않은"):
        d.at(times[0] + 0.1)
    d.close()
    d = duel.Desktop(take, times[0])
    d.p.args[d.p.args.index("-i") + 1] = str(tmp_path / "gone.mkv")
    d.only(times)
    with pytest.raises(LookupError, match="읽지 못했습니다"):  # 빈 화면으로 조용히 넘어가지 않는다
        d.at(times[0])
