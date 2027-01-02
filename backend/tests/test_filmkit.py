"""영상 템플릿(demo/youtube/filmkit). 모델도, 마우스도, 실제 녹화도 쓰지 않는다. 화면은 도형으로 그린 가상 기록이다."""

import base64
import json
import math
import os
import shutil
import subprocess
import sys
import types
from array import array
from pathlib import Path

import pytest
from PIL import Image

HOME = Path(__file__).resolve().parents[2] / "demo/youtube"
NAMES = ["record", "settings", "board", "pen", "parts", "versus", "make", "check", "sample", "voice"]
MINE = ["filmkit", *(f"filmkit.{n}" for n in NAMES), "validate", "verify", "timeline", "captions", "run", "cut", "edit"]


@pytest.fixture(scope="module")
def kit():
    """폴더에서 바로 불러 쓰고, 이름이 같은 다른 도구를 쓰는 시험을 위해 끝나면 되돌린다."""
    path, before = list(sys.path), {n: sys.modules.pop(n, None) for n in MINE}
    sys.path[:0] = [str(HOME), str(HOME / "hancom")]
    import importlib

    yield type("Kit", (), {n: importlib.import_module(f"filmkit.{n}") for n in NAMES})
    sys.path[:] = path
    for n, m in before.items():
        sys.modules.pop(n, None)
        if m:
            sys.modules[n] = m


@pytest.fixture
def episode(tmp_path):
    """가상 에피소드를 고쳐 쓴다. change 가 설정을 바꾸고, 바꾼 파일의 경로를 돌려준다."""
    shutil.copy(HOME / "filmkit/sample.py", tmp_path / "sample.py")

    def make(change=lambda d: None, name="test"):
        d = json.loads((HOME / "episodes/layout_test.json").read_text("utf-8"))
        d |= {"adapter": "sample.py", "out": "out"}
        change(d)
        p = tmp_path / f"{name}.json"
        p.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
        return str(p)

    return make


def scene(d, target, name):
    return next(s for s in d["films"][target]["scenes"] if s["id"] == name)


def only(target, *names, **more):
    """그 영상에서 이 장면들만 남긴다."""

    def change(d):
        d["films"] = {target: d["films"][target]}
        d["films"][target]["scenes"] = [scene(d, target, n) | more for n in names]

    return change


# ── 설정 오류 ────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("change", "told"),
    [
        (lambda d: d.pop("project"), "project: 꼭 있어야 하는 항목이 없습니다"),
        (lambda d: scene(d, "shorts", "table").update(component="Screen"), "없는 구성 요소입니다"),
        (lambda d: scene(d, "shorts", "table").update(secnds=3), "모르는 항목입니다"),
        (lambda d: scene(d, "shorts", "table").update(id="save"), "id 가 겹칩니다: save"),
        (lambda d: scene(d, "demo", "table").update(step="없는 단계"), "steps 에 없는 단계입니다: 없는 단계"),
        (lambda d: scene(d, "demo", "table").update(tech=["없는기술"]), "tech 에 없는 기술입니다: 없는기술"),
        (lambda d: d.update(out="C:/Users/someone/video"), "절대 경로는 적지 않습니다"),
        (lambda d: d.update(adapter="nowhere.py"), "어댑터 파일이 없습니다"),
        (lambda d: d.update(theme="nowhere"), "설정 파일이 없습니다: nowhere.json"),
        (lambda d: scene(d, "shorts", "table").update(note="합계 690,000원"), "측정값을 직접 적지 말고"),
    ],
)
def test_a_wrong_setting_is_explained(kit, episode, change, told):
    with pytest.raises(kit.settings.Bad) as e:
        kit.settings.Show(episode(change))
    assert told in str(e.value)


@pytest.mark.parametrize(
    ("change", "told"),
    [
        (lambda s: s.update(take="third"), "없는 촬영입니다: third"),
        (lambda s: s.update(pick={"tool": "shape_print"}), "shape_print 이(가) 0번 있습니다"),
        (lambda s: s.update(note="{first.price}"), "기록에 없는 값을 문구가 찾습니다: {first.price}"),
        (lambda s: s.update(seconds=1.2), "초에 다 담기지 않습니다"),
        (lambda s: s.update(seconds=9, speed=4), "초 뒤에 다음 일이 시작됩니다"),
        (lambda s: s.update(pick={"event": "end", "from": 0, "to": 60}), "초를 담고 있지 않습니다"),
        (lambda s: s.update(say=["긴 해설 " * 20]), "해설이 장면보다"),
    ],
)
def test_a_scene_cannot_show_what_was_not_recorded(kit, episode, change, told):
    """기록에 없는 값, 없는 행동, 찍지 않은 시간은 만들기 전에 막힌다."""
    show = kit.settings.Show(episode(lambda d: change(scene(d, "shorts", "table"))))
    with pytest.raises(kit.settings.Bad) as e:
        kit.board.sheet(show, "shorts")
    assert told in str(e.value)


def test_an_item_written_twice_is_not_dropped_silently(kit, episode):
    """JSON 은 같은 항목이 두 번 있으면 말없이 뒤의 것만 쓴다. 챕터를 그렇게 잃은 적이 있다."""
    path = Path(episode())
    path.write_text(path.read_text("utf-8").replace('"id": "table",', '"id": "table", "note": "앞의 것",', 1), "utf-8")
    with pytest.raises(kit.settings.Bad, match=r"test.json: 같은 항목을 두 번 적었습니다: note \(‘table’ 근처\)"):
        kit.settings.Show(str(path))


def test_chapters_youtube_would_refuse_are_reported(kit, episode):
    """유튜브가 받지 않는 챕터는 말없이 빼지 않고 만들기 전에 알려 준다."""

    def chapters(*names):
        def change(d):
            for s, name in zip(d["films"]["shorts"]["scenes"], names, strict=False):
                s["chapter"] = name

        return kit.board.sheet(kit.settings.Show(episode(change)), "shorts")

    with pytest.raises(kit.settings.Bad, match="첫 장면에도 chapter"):
        chapters("", "표")
    with pytest.raises(kit.settings.Bad, match="셋 이상"):
        chapters("처음", "표")
    with pytest.raises(kit.settings.Bad, match="10초가 안 되는 챕터가 있습니다: 처음, 표"):
        chapters("처음", "표", "저장", "비교", "끝")


def test_scenes_follow_the_order_they_happened(kit, episode):
    """저장한 뒤에 표를 채운 것처럼 편집하지 않는다. 미리 보기라고 적은 장면만 앞당길 수 있다."""

    def swap(d):
        s = d["films"]["shorts"]["scenes"]
        s[1], s[2] = s[2], s[1]

    with pytest.raises(kit.settings.Bad, match="앞 장면보다 먼저 일어난 일입니다"):
        kit.board.sheet(kit.settings.Show(episode(swap)), "shorts")


# ── 글 ───────────────────────────────────────────────────────


def test_korean_lines_break_between_words_by_real_width(kit, episode):
    show = kit.settings.Show(episode())
    pen = kit.pen.Pen(show.theme, show.layouts["shorts"])
    said, f = "저장된 문서를 다시 열어 [[바뀐 칸]]만 고칩니다", pen.font(80, 800)
    rows = ["".join(t for t, _ in row) for row in pen.rows(said, 80, 800, 760, 3)]
    assert len(rows) == 3 and all(f.getlength(r) <= 760 for r in rows)
    assert " ".join(rows).replace("\u00a0", " ") == said.replace("[[", "").replace("]]", "")  # 낱말이 쪼개지지 않았다
    assert any("바뀐\u00a0칸" in r for r in rows)  # 강조한 말은 한 줄에 있다
    with pytest.raises(kit.settings.Bad, match="줄을 넘습니다. 줄여 주세요"):
        pen.rows(said * 3, 80, 800, 760, 2)


def test_every_scene_is_checked_for_overflow_before_filming(kit, episode):
    show = kit.settings.Show(episode(lambda d: scene(d, "shorts", "save").update(title="아주 긴 제목을 " * 9)))
    with pytest.raises(kit.settings.Bad) as e:
        kit.make.rehearse(show, [kit.board.sheet(show, "shorts")])
    assert "shorts.save" in str(e.value) and "줄여 주세요" in str(e.value)


# ── 시간 ─────────────────────────────────────────────────────


def test_captions_and_source_time_stay_in_step_with_the_speed(kit, episode):
    """배속을 바꿔도 자막은 영상 시간에, 원본 시각은 배속만큼 흐른다."""

    def change(d):
        scene(d, "demo", "table").update(speed=2, seconds=8.3, say=["앞말", [6.0, "결과를 읽습니다"]])

    show = kit.settings.Show(episode(change))
    sheet = kit.board.sheet(show, "demo")
    shot = next(s for s in sheet.shots if s.id == "table")
    act, hold = shot.runs
    assert (act.speed, hold.speed) == (2, 1) and act.frames + hold.frames == shot.frames
    assert act.at(30) - act.at(0) == pytest.approx(2) and hold.at(30) - hold.at(0) == pytest.approx(1)
    assert shot.lines[1][0] == pytest.approx(shot.start / 30 + 6.0)
    lines = [x for s in sheet.shots for x in s.lines]
    assert all(s.start / 30 <= a < b <= s.end / 30 + 0.05 for s in sheet.shots for a, b, _ in s.lines)
    assert all(x[1] <= y[0] for x, y in zip(lines, lines[1:], strict=False))
    srt, saved = kit.board.srt(sheet), json.loads(kit.board.save(sheet, {"first": 0, "second": 0}))
    assert srt.count("-->") == len(lines) and kit.board.clock(shot.lines[1][0]) in srt
    row = next(s for s in saved if s["id"] == "table")
    assert [r["speed"] for r in row["runs"]] == [2, 1]


def test_skipped_time_is_counted_and_shown(kit, episode):
    show = kit.settings.Show(episode())
    shots = {s.id: s for s in kit.board.sheet(show, "shorts").shots}
    assert shots["save"].skipped == pytest.approx(shots["save"].runs[0].a - shots["table"].runs[-1].b)
    assert shots["save"].skipped > 2


# ── 화면 ─────────────────────────────────────────────────────


def test_the_zoom_shows_the_place_it_was_told_to(kit, episode):
    """확대한 자리는 원본을 벗어나지 않고, 비율이 카드와 같으며, 누른 곳을 담는다."""
    show = kit.settings.Show(episode())
    sheet = kit.board.sheet(show, "shorts")
    n = [s.id for s in sheet.shots].index("save")
    one = kit.parts.stage(kit.pen.Pen(show.theme, show.layouts["shorts"]), show, sheet, sheet.shots[n])
    w, h = one.area[2:]
    (sw, sh), click = kit.sample.SIZE, show.material.takes["first"].clicks[1]
    for x0, y0, x1, y1 in one.focus.rects:
        assert 0 <= x0 < x1 <= sw + 0.01 and 0 <= y0 < y1 <= sh + 0.01
        assert (x1 - x0) / (y1 - y0) == pytest.approx(w / h, rel=0.01)
    i = next(i for i in range(sheet.shots[n].frames) if one.run_at(i)[1] >= click.at + 0.1)
    x0, y0, x1, y1 = one.focus.rects[i]
    assert x0 < click.x < x1 and y0 < click.y < y1
    # 파동은 기록된 클릭에만 나온다. 기록을 지우면 그 자리의 그림이 달라진다
    k, with_click = w / (x1 - x0), one.picture(i)
    at = (round((click.x - x0) * k), round((click.y - y0) * k))
    show.material.takes["first"].clicks.clear()
    near = tuple(v + d for d in (-60, 60) for v in at)
    assert with_click.crop(near).tobytes() != one.picture(i).crop(near).tobytes()
    one.close()


def test_what_is_being_worked_on_stays_clear_of_the_shorts_buttons(kit, episode):
    """세로 영상은 오른쪽을 유튜브 단추가 덮는다. 표가 그 밑에 들어가면 금액을 읽지 못한다."""
    show = kit.settings.Show(episode())
    sheet, layout = kit.board.sheet(show, "shorts"), show.layouts["shorts"]
    shot = next(s for s in sheet.shots if s.id == "table")
    one = kit.parts.stage(kit.pen.Pen(show.theme, layout), show, sheet, shot)
    x0, _, x1, _ = one.focus.rects[-1]
    left, _, wide, _ = one.area
    first, last = (left + (x - x0) * wide / (x1 - x0) for x in (kit.sample.XS[0], kit.sample.XS[-1]))
    assert layout.screen[0] <= first and last <= layout.safe[2]
    one.close()


def test_the_words_on_a_short_stay_clear_of_the_youtube_captions(kit, episode):
    """유튜브 자막은 맨 위에 두 줄이면 125까지 온다(2026-12-29 실제 재생 화면에서 잼). 글은 그 아래, 단추의 왼쪽에 둔다."""
    layout = kit.settings.Show(episode()).layouts["shorts"]
    left, top, right, low = layout.safe
    assert top >= 125 + 50
    for box in (layout.progress.box, layout.title.box, layout.status.box, layout.note.box, layout.body):
        assert left <= box[0] and top <= box[1] and box[0] + box[2] <= right and box[1] + box[3] <= low
    assert layout.brand.at[1] >= top


def test_a_place_is_marked_only_while_its_window_is_in_front(kit, episode):
    """저장 창이 닫힌 뒤에도 파일 이름에 표시가 남으면 없는 화면을 가리키게 된다."""

    def marked(app):
        spot = {"at": 0, "until": 9, "app": app, "box": [900, 500, 120, 60]}
        show = kit.settings.Show(episode(lambda d: scene(d, "shorts", "save").update(spots=[spot])))
        sheet = kit.board.sheet(show, "shorts")
        shot = next(s for s in sheet.shots if s.id == "save")
        one = kit.parts.stage(kit.pen.Pen(show.theme, show.layouts["shorts"]), show, sheet, shot)
        im = one.picture(10).tobytes()
        front = show.material.takes["first"].window(one.run_at(10)[1])[0]
        one.close()
        return im, front

    plain, front = marked("다른 창")
    assert marked(front)[0] != plain


def test_the_table_and_the_cell_being_typed_come_from_the_record(kit, episode):
    show = kit.settings.Show(episode())
    rec = show.material.takes["first"]
    act = rec.actions[1]
    places, into = kit.board.tables(rec, act.at, act.end)
    assert places[0][1] == kit.record.Grid(kit.sample.XS, kit.sample.YS)
    assert [x[1:] for x in into] == [(r, c) for r in range(4) for c in range(3)]


def test_a_cell_seen_for_a_single_frame_is_not_marked(kit, episode):
    """줄이 늘며 문서가 밀리는 순간, 커서와 표가 한 프레임 어긋나 엉뚱한 칸이 번쩍였다."""
    show = kit.settings.Show(episode())
    rec = show.material.takes["first"]
    was, bad = rec.caret, rec.actions[1].at + 0.5
    rec.caret = lambda t: (kit.sample.XS[2] + 60, 540, 28) if abs(t - bad) < 0.6 / 30 else was(t)
    _, into = kit.board.tables(rec, rec.actions[1].at, rec.actions[1].at + 0.8)
    assert {x[1:] for x in into} == {(0, 0)}


def test_an_unknown_state_or_a_missing_window_is_left_blank(kit, episode):
    """모르는 것은 적지 않는다."""
    rec = kit.settings.Show(episode()).material.takes["first"]
    assert rec.state(1) == "" and rec.window(3) is None
    assert [rec.state(t) for t in (3, 5, 12, 26, 29, 31)] == [
        "PLANNING", "EXECUTING", "TYPING", "EXECUTING", "VERIFYING", "COMPLETED",
    ]  # fmt: skip


# ── 한글 녹화의 어댑터 ───────────────────────────────────────


@pytest.fixture
def filmed(kit, monkeypatch):
    """가짜 녹화. 원본은 온통 빨갛고, 110초부터 한글이 켜지며, 저장 창의 폴더 목록이 150초부터 뜬다."""
    import importlib.util

    where = HOME / "hancom/adapter.py"
    spec = importlib.util.spec_from_file_location("adapter_under_test", where)
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    T = adapter.T  # noqa: N806
    base, dead = T.C.Desktop.__base__, type("P", (), {"kill": lambda self: None, "stdout": None})
    monkeypatch.setattr(base, "__init__", lambda self, take, size: vars(self).update(take=take, size=size, p=dead()))
    color = lambda t: "white" if t < 110 else "red"  # noqa: E731
    monkeypatch.setattr(base, "at", lambda self, t: Image.new("RGB", self.size, color(t)))
    monkeypatch.setattr(T.subprocess, "Popen", lambda *a, **k: dead())
    hwp, small = [60, 40, 1800, 1360], [740, 449, 1080, 630]
    front = lambda t, app, box: [t, [900, 700], False, app and [app, box], None]  # noqa: E731
    track = [front(0, "calculator", [600, 260, 720, 850]), front(110, "hancom", small), front(110.5, "hancom", hwp)]
    covers = [[0.0, []], [150.0, [[[60, 40, 1278, 801], []]]], [160.0, []]]
    log = {"covers": covers, "track": track, "tools": [], "status": "COMPLETED", "calls": [], "goal": "해 줘"}
    take = type("Take", (), {})()
    vars(take).update(
        log=log, track=track, calls=[], events=[], goal="해 줘", key="K1", stem="film_K1_take1", start=0.0, asked=1.0,
        end=190.0, last_live=200.0, typing=lambda t: None,
        seen=lambda t: next(r for r in reversed(track) if r[0] <= t)[1:],
    )  # fmt: skip
    return adapter, adapter.record(take)


def test_what_was_masked_stays_masked_when_zoomed(kit, episode, filmed):
    """저장 창을 크게 확대해도 원본이 비치지 않는다. 가린 뒤의 화면만 잘라 쓰기 때문이다."""
    _, rec = filmed
    show = kit.settings.Show(episode())
    show.material.takes["first"] = rec
    pick = {"event": "start", "from": 152, "to": 154}
    views = [kit.settings.View(aim=(200, 200, 600, 400))]
    spec = kit.settings.ScreenDemo(id="x", component="ScreenDemo", seconds=2, take="first", pick=pick, views=views)
    shot = kit.board.Shot("x", "ScreenDemo", spec, 0, 60, [kit.board.Run("first", 152.0, 1, 60, "act")])
    sheet = kit.board.Sheet("shorts", show.film("shorts"), [shot])
    one = kit.parts.stage(kit.pen.Pen(show.theme, show.layouts["shorts"]), show, sheet, shot)
    for i in (0, 30, 59):
        red = [c for _, c in one.picture(i).getcolors(1 << 20) if c[0] > 200 and c[1] < 60]
        assert not red
    one.close()


@pytest.mark.parametrize("aim", ["caret", "window"])
def test_the_camera_does_not_chase_a_dialog_that_flashes_by(kit, episode, aim):
    """Excel 은 칸으로 갈 때마다 작은 창을 잠깐 띄운다. 그때마다 카메라가 튀면 볼 수가 없다. 오래 떠 있는 창은 따라간다."""
    show = kit.settings.Show(episode())
    spec = kit.settings.ScreenDemo(
        id="x",
        component="ScreenDemo",
        seconds=6,
        take="t",
        pick={"event": "start", "from": 0, "to": 6},
        views=[{"aim": aim}],
    )
    shot = kit.board.Shot(
        "x", "ScreenDemo", spec, 0, 180, [kit.board.Run("t", 0.0, 1, 90, "act"), kit.board.Run("t", 3.0, 1, 90, "act")]
    )

    def path(a: float, b: float) -> list:
        big, small = ("excel", (0, 0, 2560, 1550)), ("excel", (1053, 493, 453, 508))
        show.material.takes["t"] = types.SimpleNamespace(
            size=(2560, 1600), page=None, frozen=lambda t: False, typing=lambda t: (300, 400, 34), window=lambda t: small if a <= t < b else big
        )  # fmt: skip
        return kit.parts.FocusZoom(show, shot, (1000, 500)).rects

    calm = path(9, 9)
    assert path(0, 0.3) == path(1, 1.3) == path(2.9, 3.2) == path(5.8, 9) == calm  # 처음, 가운데, 두 구간에 걸쳐, 끝
    assert path(1, 4) != calm


def test_a_scene_that_starts_while_the_picture_waits_shows_the_last_picture(filmed):
    """한글이 켜지는 동안에서 시작하면 빈 판이 나왔다. 멈추기 직전의 화면과 그때의 창을 보여야 한다."""
    adapter, rec = filmed
    assert rec.frozen(110.6)
    assert rec.open(110.6).at(110.6).getpixel((300, 700)) == (255, 255, 255)
    assert rec.window(110.6)[0] == "calculator"
    assert rec.window(120)[0] == "hancom"


def test_a_cost_that_was_not_written_down_is_not_made_up(filmed):
    adapter, _ = filmed
    paid = {"status": "SETTLED", "actual_micro": 0}
    assert adapter.cost([]) == "미확인"
    assert adapter.cost([paid, {"status": "SETTLED", "actual_micro": None}]) == "미확인"
    assert adapter.cost([paid, {"status": "FAILED", "actual_micro": None}]) == "0원"
    assert adapter.cost([paid, {"status": "SETTLED", "actual_micro": 64_817}]) == "$0.064817"


# ── 다시 만들기 ──────────────────────────────────────────────


def test_only_changed_scenes_are_made_again(kit, episode):
    """그림이 달라지는 것은 모두 지문에 들어간다. 해설은 그림이 아니다."""

    def marks(change=lambda d: None, style=None):
        show = kit.settings.Show(episode(change), style)
        return kit.make.marks(show, kit.board.sheet(show, "shorts"))

    base = marks()
    assert marks() == base
    assert marks(lambda d: scene(d, "shorts", "table").update(say=["다른 해설"])) == base
    title = marks(lambda d: scene(d, "shorts", "save").update(title="다른 제목"))
    assert [a == b for a, b in zip(base, title, strict=True)] == [
        True,
        True,
        False,
        False,
        True,
    ]  # 다음 장면은 앞 장면에서 넘어온다
    for change in (
        lambda d: d.update(project="OTHER"),
        lambda d: d["source"]["takes"]["first"][0].__setitem__(2, "11"),
    ):
        assert not set(marks(change)) & set(base)


def test_a_half_made_piece_is_never_used(kit, episode, monkeypatch, tmp_path):
    """만들다 끊긴 조각은 다음에 다시 만든다. 다 만든 조각은 그대로 쓴다."""
    M, made = kit.make, []  # noqa: N806

    class Encoder:
        def __init__(self, out, size):
            self.out, self.size, self.n, self.stdin = out, size, 0, self

        def write(self, b):
            assert len(b) == self.size[0] * self.size[1] * 3
            self.n += 1
            if stop and self.n == 3:
                raise KeyboardInterrupt

        def close(self): ...

        def wait(self):
            self.out.write_text(str(self.n))
            made.append(self.out.name)
            return 0

        def kill(self):
            self.out.write_text(str(self.n))

    monkeypatch.setattr(M.E, "encoder", Encoder)
    monkeypatch.setattr(M, "count", lambda p: int(p.read_text()) if p.exists() else 0)
    path = episode(only("shorts", "outro", seconds=0.2))
    show = kit.settings.Show(path)
    sheet = kit.board.sheet(show, "shorts")
    (piece,) = M.pieces(show, sheet)
    stop = True
    with pytest.raises(KeyboardInterrupt):
        M.build(show, [(sheet, 0, piece)], 1, True, None)
    assert not piece.exists() and [p.name for p in piece.parent.iterdir()] == [piece.stem + ".part.mp4"]
    stop = False
    for _ in range(2):
        M.build(show, [(sheet, 0, piece)], 1, True, None)
    assert M.count(piece) == 6 and len(made) == 1
    piece.write_text("5")  # 길이가 모자란 조각
    M.build(show, [(sheet, 0, piece)], 1, True, None)
    assert M.count(piece) == 6 and len(made) == 2


def test_an_earlier_film_is_moved_aside_not_lost(kit, tmp_path):
    p = tmp_path / "film.mp4"
    p.write_text("앞서 만든 것", "utf-8")
    kit.make.keep(p)
    assert not p.exists()
    assert [q.read_text("utf-8") for q in (tmp_path / "archive").iterdir()] == ["앞서 만든 것"]


# ── 검사 ─────────────────────────────────────────────────────


def test_private_words_are_found_but_never_repeated(kit):
    look = {"이메일": __import__("re").compile(r"[\w.]+@[\w.]+")}
    texts = {".srt": "깨끗한 자막", "_설명란.txt": "문의: someone@example.com, C:\\Users\\someone, github.com/x"}
    told = kit.check.leaks(texts, look)
    assert told == ["_설명란.txt: 이메일", "_설명란.txt: 이 PC의 경로", "_설명란.txt: 비공개 저장소"]
    assert "someone" not in str(told)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg 가 없습니다")
def test_empty_and_frozen_stretches_are_pointed_out(kit, episode, tmp_path):
    """앞 2초는 빈 화면, 뒤 4초는 움직이지 않는 무늬."""
    film = tmp_path / "film.mp4"
    src = [
        "-f",
        "lavfi",
        "-i",
        "color=0x202020:s=1080x1920:r=30:d=2",
        "-f",
        "lavfi",
        "-i",
        "smptebars=s=1080x1920:r=30:d=4",
    ]
    subprocess.run(["ffmpeg", "-v", "error", *src, "-filter_complex", "[0][1]concat", "-c:v", "libx264", "-preset", "ultrafast", str(film)], check=True)  # fmt: skip
    show = kit.settings.Show(episode())
    shot = kit.board.Shot("x", "ScreenDemo", None, 0, 180, [kit.board.Run("first", 0, 1, 180, "act")])
    blank, still, read = kit.check.quiet(film, show, shot, "shorts")
    assert blank == ["x 0.0초부터 2.0초"] and not read
    assert len(still) == 1 and still[0].startswith("x 2.0초부터 3.")
    shot.runs = [kit.board.Run("first", 0, 1, 60, "act"), kit.board.Run("first", 2, 1, 120, "hold")]
    _, still, read = kit.check.quiet(film, show, shot, "shorts")  # 결과를 읽으라고 둔 시간은 따로 적는다
    assert not still and read[0].startswith("x 2.0초부터 3.")


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg 가 없습니다")
def test_a_small_film_is_made_and_checked_to_the_end(kit, episode, capsys):
    """영상, 자막, 대본, 검수표가 한 번에 나오고, 설정을 바꾸면 옛 영상이라고 알려 준다."""
    path = episode(only("shorts", "outro", seconds=2, say=["끝입니다."]))
    kit.make.main([path])
    show = kit.settings.Show(path)
    names = sorted(p.name for p in show.out.iterdir() if p.is_file())
    assert [n.removeprefix("LAYOUT_TEST_Shorts_v1") for n in names] == [
        ".mp4", ".srt", "_내레이션.md", "_설명란.txt", "_조각.json", "_타임라인.md", "_편집표.json", "가림_확인.json", "속도.json",
    ]  # fmt: skip
    rows = {
        name: (good, seen) for good, name, seen in kit.check.film(show, kit.board.sheet(show, "shorts"), {}, ocr=False)
    }
    assert {k: v for k, v in rows.items() if v[0] == "확인 필요"} == {}
    assert rows["규격"][1] == "h264 1080 1920 30/1 yuv420p mp4"
    assert rows["길이"][0] == "해당 없음" and rows["화면 글자의 개인정보(OCR)"][0] == "미확인"
    kit.make.main([path, "--resume"])
    assert not (show.out / "archive").exists()  # 똑같은 영상은 보관본을 늘리지 않는다
    show = kit.settings.Show(episode(only("shorts", "outro", seconds=2, say=["다른 말입니다."])))
    rows = {name: good for good, name, _ in kit.check.film(show, kit.board.sheet(show, "shorts"), {}, ocr=False)}
    assert rows["지금 설정의 편집표로 만든 것"] == "확인 필요"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg 가 없습니다")
def test_a_film_with_no_words_is_checked_without_a_subtitle_file(kit, episode, capsys):
    """미리 보기처럼 해설이 없는 영상은 자막 파일이 없다. 해설이 있는데 자막이 없으면 그대로 알린다."""
    path = episode(only("shorts", "outro", seconds=2, say=[]))
    kit.make.main([path])
    show = kit.settings.Show(path)
    sheet = kit.board.sheet(show, "shorts")
    assert not list(show.out.glob("*.srt"))
    rows = kit.check.film(show, sheet, {}, ocr=False)
    assert [r for r in rows if r[0] == "확인 필요"] == [] and not any(r[1].startswith("자막") for r in rows)
    spoken = kit.board.sheet(kit.settings.Show(episode(only("shorts", "outro", seconds=2, say=["말"]))), "shorts")
    with pytest.raises(kit.settings.Bad, match="srt"):
        kit.check.film(show, spoken, {}, ocr=False)


def test_what_nobody_looked_at_is_not_called_passed(kit, episode):
    show = kit.settings.Show(episode())
    assert kit.check.masks(show)[0] == "미확인"
    sheet = kit.board.sheet(show, "shorts")
    told = kit.check.report(show, sheet, [("통과", "규격", "h264 | mp4")])
    footage = [s for s in sheet.shots if s.runs]
    assert told.count("| 미확인 |") >= len(footage) and "h264 \\| mp4" in told


def voiced(d):
    d["voices"] = {"가상": {"notice": "가상 음성입니다.", "fastest": 1.1}}
    d["aloud"] = {"합계 30": "합계 삼십"}


def test_the_voice_is_placed_inside_its_scene_or_refused(kit, episode):
    sheet = kit.board.sheet(kit.settings.Show(episode(voiced)), "shorts")
    talk = [s for s in sheet.shots if s.lines]
    room = [(s.end - s.start) / 30 for s in talk]
    rows = kit.voice.place(sheet, [r - 0.2 for r in room], 1.1)
    assert [r[3] for r in rows] == [t for s in talk for _, _, t in s.lines] and {r[2] for r in rows} <= {1.0, 1.02}
    fast = kit.voice.place(sheet, [r * 1.05 for r in room], 1.1)  # 조금 넘치면 빠르게 읽어 맞춘다
    for (a, b, tempo, _), s in zip(fast, talk, strict=True):
        assert 1 < tempo <= 1.1 and s.start / 30 <= a and b <= s.end / 30 + 0.11
    with pytest.raises(kit.settings.Bad, match="초 깁니다"):  # 더 넘치면 잘라 내지 않고 알린다
        kit.voice.place(sheet, [r * 1.5 for r in room], 1.1)


def test_only_what_is_read_aloud_is_changed(kit, episode):
    show = kit.settings.Show(episode(voiced))
    sheet = kit.board.sheet(show, "shorts")
    rows = json.loads(kit.voice.write(show, [sheet], "가상").read_text("utf-8"))["lines"]
    assert [r["caption"] for r in rows] == [t for s in sheet.shots for _, _, t in s.lines]
    assert kit.voice.aloud(show, "합계 30") == "합계 삼십"
    with pytest.raises(kit.settings.Bad, match="없는 목소리"):
        kit.voice.write(show, [sheet], "모르는 목소리")


def test_a_breath_or_a_click_in_a_pause_is_silenced_and_words_are_kept(kit):
    def tone(ms, size):
        return [round(size * math.sin(n * 0.2)) for n in range(48 * ms)]

    word, breath, click, rest = tone(300, 9000), tone(120, 80), tone(10, 400), [0] * 48 * 100
    long = array("h", word + rest + breath + rest + click + rest + word)
    assert kit.voice.hush(long, 48000) == [pytest.approx((0.35, 0.67), abs=0.02)]
    end = len(word) + 48 * 430
    assert not any(long[len(word) + 48 * 60 : end - 48 * 70])  # 쉼에는 아무 소리도 없다
    assert list(long[: len(word)]) == word and list(long[end:]) == word
    short = array("h", word + [0] * 48 * 60 + click + [0] * 48 * 60 + word)  # ㅌ 앞의 짧은 막힘일 수 있다
    before = list(short)
    assert kit.voice.hush(short, 48000) == [] and list(short) == before


def test_a_long_gap_without_any_words_is_pointed_out(kit):
    rows = [(0.2, 3.0, 1.0, "가"), (4.0, 6.0, 1.0, "나"), (14.0, 15.0, 1.0, "다")]
    assert kit.voice.lulls(rows, 20) == [(6.0, 8.0)]
    assert kit.voice.lulls(rows, 23) == [(6.0, 8.0), (15.0, 8.0)]  # 말이 끝나고 영상만 오래 남은 것도 본다


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg 가 없습니다")
def test_the_voice_is_added_without_touching_the_picture(kit, episode):
    show = kit.settings.Show(episode(voiced))
    sheet = kit.board.sheet(show, "shorts")
    film, where = kit.make.names(show, sheet), kit.voice.write(show, [sheet], "가상").parent
    film.parent.mkdir(parents=True, exist_ok=True)
    run = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, a)], check=True)  # noqa: E731
    run("-f", "lavfi", "-i", f"color=navy:s=108x192:r=30:d={sheet.seconds}", "-pix_fmt", "yuv420p", film)
    lines = [x for s in sheet.shots for x in s.lines]
    (where / "audio").mkdir()
    for _, _, t in lines:  # 앞뒤 0.5초는 조용하다. 잘라 내고 재야 한다
        name = kit.voice.called(show, t, "가상")
        run("-f", "lavfi", "-i", "sine=f=300:d=1", "-af", "adelay=500,apad=pad_dur=0.5", where / f"audio/{name}.wav")
    out, rows = kit.voice.build(show, sheet, "가상")
    assert [r[1] for r in rows if r[0] != "통과"] == ["7초 넘게 말이 비는 곳"], rows  # 가상 자료는 해설이 두 문장뿐이다
    assert out.name.endswith("_가상.mp4") and film.exists()
    said = out.with_suffix(".srt").read_text("utf-8")
    assert said.count("-->") == len(lines) and "가상 음성입니다." in out.with_name(out.stem + "_설명란.txt").read_text(
        "utf-8"
    )
    first = said.splitlines()[1]
    a, b = (
        sum(float(x) * m for x, m in zip(t.replace(",", ".").split(":"), (3600, 60, 1), strict=True))
        for t in first.split(" --> ")
    )
    assert b - a == pytest.approx(1.05, abs=0.12)
    kit.voice.sound(show, lines[0][2], "가상").unlink()
    with pytest.raises(kit.settings.Bad, match="음성이 없는 문장이 1개"):
        kit.voice.build(show, sheet, "가상")


def test_what_a_person_wrote_is_not_lost_when_checked_again(kit, episode, tmp_path):
    show = kit.settings.Show(episode())
    sheet, p = kit.board.sheet(show, "shorts"), tmp_path / "x_검수.md"
    for seen in ("처음", "두 번째"):  # 도구가 본 것만 달라지면 보관하지 않는다
        kit.check.put(p, kit.check.report(show, sheet, [("통과", "규격", seen)]))
    assert "두 번째" in p.read_text("utf-8") and not (tmp_path / "archive").exists()
    p.write_text(p.read_text("utf-8").replace("미확인 |", "알림 없음 |", 1), "utf-8")
    kit.check.put(p, kit.check.report(show, sheet, []))
    assert "알림 없음" in next((tmp_path / "archive").iterdir()).read_text("utf-8")


# ── 다시 쓰기 ────────────────────────────────────────────────


def test_a_second_episode_needs_only_its_own_files(kit):
    """가상 에피소드는 한글 도구도, 앱도, 모델도 부르지 않고 만들어진다."""
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); from filmkit import board, make, parts\n"
        "from filmkit.settings import Show\n"
        "s = Show('layout_test'); make.rehearse(s, [board.sheet(s, t) for t in s.episode.films])\n"
        "print([m for m in ('timeline', 'cut', 'app', 'anthropic', 'httpx') if m in sys.modules], s.out.name, s.out.parent.name)"
    )
    env = os.environ | {"PYTHONUTF8": "1"}
    out = subprocess.run(
        [sys.executable, "-c", code, str(HOME)], capture_output=True, text=True, encoding="utf-8", env=env
    )
    assert out.stdout.split() == ["[]", "v1", "layout-test"], out.stderr[-800:]


def test_made_up_material_says_so_on_every_frame(kit, episode):
    show = kit.settings.Show(episode())
    assert show.material.mark == "레이아웃 테스트"
    for target in show.episode.films:
        sheet = kit.board.sheet(show, target)
        for n in range(len(sheet.shots)):
            marked = kit.parts.still(show, sheet, n, 0)
            show.material.mark = ""
            plain = kit.parts.still(show, sheet, n, 0)
            show.material.mark = "레이아웃 테스트"
            assert marked.tobytes() != plain.tobytes()


def test_the_real_episode_keeps_to_the_rules():
    """실제 에피소드의 설정. 녹화가 없는 PC 에서도 볼 수 있는 것만 본다."""
    d = (HOME / "episodes/exaone_hwp.json").read_text("utf-8")
    for never in ("세계 최초", "국내 최초", "화면 인식", "C:\\", "C:/", "github", "가이드", "BGM"):
        assert never not in d
    episode = json.loads(d)
    assert episode["films"].keys() == {"shorts", "demo", "portfolio"}
    said = " ".join(episode["notices"])
    for told in (
        "이 모델에 컴퓨터 조작 기능이 들어 있는 것은 아닙니다",
        "화면 그림을 보내지 않습니다",
        "한글의 공식 자동화 기능",
        "따로 찍은 것",
        "공식 영상이 아닙니다",
        "가렸고",
    ):
        assert told in said


def test_the_scenes_of_the_first_episode_still_look_the_same(kit):
    """1편을 만든 코드(main 94179fe)로 그린 대표 그림의 작은 무늬와 견준다. 모양을 일부러 바꿨으면 film_look.json 을 새로 만든다."""
    was = json.loads((Path(__file__).parent / "film_look.json").read_text("utf-8"))
    show, now = kit.settings.Show("layout_test"), {}
    for target in show.episode.films:
        sheet = kit.board.sheet(show, target)
        for n, s in enumerate(sheet.shots):
            im = kit.parts.still(show, sheet, n, kit.make.best(s)).convert("L")
            now[f"{target}.{s.id}"] = im.resize((32, 18), Image.Resampling.BOX).tobytes()
    assert set(now) == set(was)
    off = {k: max(abs(a - b) for a, b in zip(now[k], base64.b64decode(was[k]), strict=True)) for k in was}
    assert max(off.values()) <= 4, off
