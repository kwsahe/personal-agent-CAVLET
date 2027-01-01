"""한글 시연을 채점하고 편집하는 도구(demo/youtube/hancom). 모델도, 마우스도, 실제 영상도 쓰지 않는다."""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.agents import prompts
from app.host.apps import APPS
from app.tools import registry
from tests.test_hwp import NS, tc, write_hwpx

TOOLS = Path(__file__).resolve().parents[2] / "demo/youtube/hancom"
MINE = ["timeline", "captions", "drive", "grade", "shoot", "trial", "film", "run", "cut", "edit", "render"]


@pytest.fixture(scope="module")
def kit():
    """이 도구들은 폴더에서 바로 불러 쓴다. 다른 시험이 같은 이름을 쓸 수 있어 끝나면 되돌린다."""
    path, before = list(sys.path), {n: sys.modules.pop(n, None) for n in MINE}
    sys.path.insert(0, str(TOOLS))
    import captions
    import drive
    import grade
    import render
    import shoot
    import timeline

    # 이름이 같은 다른 시연 도구를 부르면 그쪽 비서가 켜진다
    for m in (captions, drive, grade, render, shoot, timeline):
        assert Path(m.__file__).parent == TOOLS
    yield type(
        "Kit", (), dict(grade=grade, timeline=timeline, captions=captions, shoot=shoot, drive=drive, render=render)
    )
    sys.path[:] = path
    for n, m in before.items():
        sys.modules.pop(n, None)
        if m:
            sys.modules[n] = m


def test_loading_the_tools_leaves_the_environment_alone(kit):
    """불러오기만 해도 접속 번호가 시연용으로 바뀌어, 뒤에 도는 API 시험들이 접속을 거절당했다."""
    assert os.environ.get("APP_PORT") != str(kit.drive.W.PORT)


def test_the_curtain_starts_on_its_own(tmp_path):
    """배경막은 film.py 를 따로 띄운 프로세스다. 제 폴더만 아는 채로도 불러와져야 하는데 실제 촬영에서 죽었다."""
    alone = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    code = f"import sys; sys.path[0] = {str(TOOLS.parents[1] / 'windows')!r}; import film"
    out = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=alone, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr[-500:]


# ── 채점 ─────────────────────────────────────────────────────


def paper(rows, *texts):
    ps = [f'<hp:p paraPrIDRef="0"><hp:run charPrIDRef="0"><hp:t>{t}</hp:t></hp:run></hp:p>' for t in texts]
    trs = "".join(f"<hp:tr>{''.join(tc(r, c, t) for c, t in enumerate(row))}</hp:tr>" for r, row in enumerate(rows))
    table = f'<hp:tbl rowCnt="{len(rows)}" colCnt="{len(rows[0])}">{trs}</hp:tbl>'
    ps.append(f'<hp:p paraPrIDRef="0"><hp:run charPrIDRef="0">{table}</hp:run></hp:p>')
    return f"<hs:sec {NS}>{''.join(ps)}</hs:sec>"


def marks(kit, path, *want, **more):
    return {name: ok for name, ok, _ in kit.grade.grade(path, kit.grade.Want(*want), **more)}


GOOD = [["항목", "근거", "금액"], ["교재", "4명", "8,000원"], ["장소", "1회", "5,000원"], ["합계", "", "13,000원"]]


def test_grading_reads_the_saved_file(kit, tmp_path):
    texts = "행사 안내", "행사 목적은 배우는 것", "교육 대상 4명", "주요 교육 내용", "운영 예산", "기대 효과"
    write_hwpx(tmp_path / "a.hwpx", paper(GOOD, *texts))
    good = marks(kit, tmp_path / "a.hwpx", 4, {"교재": 2_000}, {"장소": 5_000})
    assert all(ok for name, ok in good.items() if name.startswith(("파일", "내용", "표: 실제", "표: 교재", "표: 합계")))
    assert not good["표: 3열 6행"]
    wrong = [*GOOD[:3], ["합계", "", "14,000원"]]
    write_hwpx(tmp_path / "b.hwpx", paper(wrong, *texts))
    assert not marks(kit, tmp_path / "b.hwpx", 4, {"교재": 2_000}, {"장소": 5_000})["표: 합계"]
    (tmp_path / "c.hwpx").write_text("글로만 된 파일", "utf-8")
    assert marks(kit, tmp_path / "c.hwpx", 4, {}, {}) == {"파일": False}


def test_grading_finds_values_left_behind(kit, tmp_path):
    """인원을 3명에서 4명으로 고친 문서에 예전 인원이나 금액이 남았는지."""
    write_hwpx(tmp_path / "a.hwpx", paper(GOOD, "안내", "대상 4명"))
    write_hwpx(tmp_path / "b.hwpx", paper(GOOD, "안내", "대상 4명", "예전 합계 11,000원"))
    write_hwpx(tmp_path / "c.hwpx", paper(GOOD, "안내", "대상 4명", "3명에게 나눠 준다"))
    args = 4, {"교재": 2_000}, {"장소": 5_000}, 3
    left = [marks(kit, tmp_path / f"{n}.hwpx", *args)["내용: 예전 값이 남지 않음"] for n in "abc"]
    assert left == [True, False, False]


def test_other_numbers_beside_the_total_are_not_a_wrong_total(kit, tmp_path):
    """총예산을 말한 줄에 인원이나 1인당 금액만 있어도 틀린 총액이라고 떨어뜨리고 있었다."""
    fine = "총예산은 4명 기준이며 1인당 2,000원의 교재비를 더해 표에 적었다.", "총예산은 13,000원이다."
    for i, text in enumerate((*fine, "총예산은 14,000원이다.")):
        write_hwpx(tmp_path / f"{i}.hwpx", paper(GOOD, "안내", "대상 4명", text))
    args = 4, {"교재": 2_000}, {"장소": 5_000}
    got = [marks(kit, tmp_path / f"{i}.hwpx", *args)["내용: 본문의 총예산"] for i in range(3)]
    assert got == [True, True, False]


def test_a_survey_already_in_the_original_is_not_an_addition(kit, tmp_path):
    """원본에 만족도라는 말이 이미 있으면, 계획을 더하지 않은 수정본도 통과하고 있었다."""
    said, plan = "끝난 뒤 만족도와 의견을 듣는다.", "만족도 조사 계획: 마친 직후 설문으로 다섯 가지를 묻는다."
    write_hwpx(tmp_path / "a.hwpx", paper(GOOD, said))
    write_hwpx(tmp_path / "b.hwpx", paper(GOOD, said, plan))
    got = [marks(kit, tmp_path / f"{n}.hwpx", 4, {}, {}, survey=tmp_path / "a.hwpx") for n in "ab"]
    assert [g["내용: 만족도 조사"] for g in got] == [False, True]


def test_a_table_drawn_with_spaces_is_not_a_table(kit, tmp_path):
    ps = "".join(f"<hp:p><hp:run><hp:t>{' | '.join(r)}</hp:t></hp:run></hp:p>" for r in GOOD)
    write_hwpx(tmp_path / "a.hwpx", f"<hs:sec {NS}>{ps}</hs:sec>")
    assert not marks(kit, tmp_path / "a.hwpx", 4, {"교재": 2_000}, {"장소": 5_000})["표: 실제 표 개체"]


def test_the_model_is_never_told_the_answers(kit):
    """안내문과 도구 설명에 시연 과제의 정답이나 문서 내용이 들어 있지 않다."""
    tools = registry.for_task("task", ["gui"], "accessibility", "windows")
    assert "hancom" not in APPS or "hancom_table" in tools
    told = json.dumps(registry.definitions(tools), ensure_ascii=False)
    told += Path(prompts.__file__).read_text("utf-8")
    want = kit.grade.order(30), kit.grade.order(50)
    numbers = {n for w in want for n in [*w.rows().values(), w.total()]}
    for n in numbers:
        assert f"{n:,}" not in told and str(n) not in told
    for word in ("AI교육", "기획안", "강사비", "대관료", "다과비", "만족도"):
        assert word not in told


# ── 편집 계획 ────────────────────────────────────────────────

T0 = 1_800_000_000.0


def at(s):
    return datetime.fromtimestamp(T0 + s, UTC).isoformat()


def filmed(folder, key="K1", tools=(), end=100.0, **more):
    """실행 기록. 도구는 (이름, 시작, 끝, 상태)."""
    shots = folder / f"film_{key}_take1_assistant"
    shots.mkdir(parents=True)
    calls = [{"created_at": at(1), "updated_at": at(5), "status": "OK", "actual_micro": 0, "provider": "exaone"}]
    events = [
        {"type": "action", "created_at": at(a), "payload": {"tool": n, "text": f"{n} 하기"}} for n, a, _, _ in tools
    ]
    out = {
        "scenario": key, "goal": "해 줘", "status": "COMPLETED", "asked_at": T0, "finished_at": at(end), "trouble": None,
        "desktop_start": T0 - 6, "assistant_frames": [[T0 - 5, "0.png"]], "events": events, "calls": calls,
        "user_clicks": [], "covers": [], "strangers": [], "track": [],
        "tools": [{"tool": n, "args": "{}", "status": s, "created_at": at(a), "updated_at": at(b)} for n, a, b, s in tools],
    } | more  # fmt: skip
    (folder / f"film_{key}_take1.json").write_text(json.dumps(out), "utf-8")
    return f"film_{key}_take1"


WORK = [
    ("hancom_write", 10, 40, "DONE"), ("hancom_write", 40.4, 41, "DENIED"),
    ("hancom_table", 60, 84, "DONE"), ("hancom_save", 95, 97, "FAILED"),
]  # fmt: skip


def test_every_second_of_the_recording_is_accounted_for(kit, tmp_path):
    """빠르게 돌리거나 건너뛴 시간이 하나도 빠지지 않고 계획에 남는다. 그래야 영상에 적을 수 있다."""
    t = kit.timeline
    t.use(tmp_path)
    take = t.Take(filmed(tmp_path, tools=WORK))
    cuts = t.plan(take, {"ask": 3, "write": 5, "table": 2, "save": 5, "done": 2}, cap=8, think=1.0)
    assert [c.scene for c in cuts] == ["ask", "wait", "write", "wait", "table", "wait", "save", "wait", "done"]
    for a, b in zip(cuts, cuts[1:], strict=False):
        assert b.a == pytest.approx(a.b + a.skipped)  # 이어지지 않은 곳은 건너뛴 만큼 적혀 있다
    assert all(c.speed <= 8 for c in cuts if c.scene != "wait")
    write, table, save = (next(c for c in cuts if c.scene == s) for s in ("write", "table", "save"))
    assert write.speed == 6 and write.skipped == 0
    assert table.speed == 8 and table.seconds == pytest.approx(2) and table.skipped == pytest.approx(8)
    assert save.text.endswith("(실패)")  # 실패한 일을 성공처럼 보이지 않는다
    assert not any("DENIED" in c.text for c in cuts)


def test_pressing_a_file_is_not_called_calculating(kit, tmp_path):
    """단추 누르기는 계산기에서도 탐색기에서도 쓴다. 앞에 있던 창을 보고 장면을 나눈다."""
    kit.timeline.use(tmp_path)
    track = [[T0 + t, [0, 0], False, [app, [0, 0, 9, 9]], None] for t, app in ((9, "files"), (29, "calculator"))]
    tools = [("desktop_invoke_element", 10, 12, "DONE"), ("desktop_invoke_element", 30, 32, "DONE")]
    take = kit.timeline.Take(filmed(tmp_path, tools=tools, track=track))
    assert [scene for _, _, scene, _ in take.acts()] == ["open", "calc"]


def test_a_failed_take_is_not_used(kit, tmp_path):
    filmed(tmp_path, "K1", WORK)
    filmed(tmp_path, "K2", WORK, status="WAITING_USER")
    assert kit.timeline.stems(tmp_path) == ["film_K1_take1"]


def test_a_take_with_an_unknown_window_is_refused(kit, tmp_path):
    kit.timeline.use(tmp_path)
    stem = filmed(tmp_path, strangers=[{"at": 1, "class": "x", "exe": "y.exe", "box": None}])
    with pytest.raises(SystemExit, match="비서의 것이 아닌 창"):
        kit.timeline.Take(stem)


# ── 대본 ─────────────────────────────────────────────────────


def test_a_scene_that_was_not_filmed_leaves_no_line_to_read(kit):
    """찍지 않은 장면의 문장이 '시간이 모자라 뺀 문장'에 남으면, 하지 않은 일을 읽게 된다."""
    parts = [{"key": "K1.save", "start": 0.0, "end": 1.0}]
    lines, out = kit.captions.fit(
        parts, {"K1.save": ["길어서 이 장면에 들어가지 않는 문장입니다."], "K4.open": ["다시 열어 봅니다."]}
    )
    assert not lines and out == ["길어서 이 장면에 들어가지 않는 문장입니다."]


def test_captions_stay_inside_their_scene(kit):
    parts = [{"key": "a", "start": 0, "end": 4}, {"key": "b", "start": 4, "end": 5}, {"key": "a", "start": 5, "end": 9}]
    say = {"a": ["하나둘셋넷다섯여섯일곱여덟", "아홉열하나둘셋넷다섯여섯"], "b": ["들어가지 않는 아주 긴 문장입니다"]}
    lines, out = kit.captions.fit(parts, say)
    assert [x["start"] >= p and x["end"] <= q for x, (p, q) in zip(lines, [(0, 4.1), (5, 9.1)], strict=True)] == [
        True,
        True,
    ]
    assert out == say["b"]
    assert kit.captions.clock(3725.4) == "01:02:05,400"


def test_results_are_only_said_when_they_are_true(kit):
    none = dict.fromkeys(("free", "total", "changed", "kept", "survey", "edited"), False)
    for kind in ("Demo", "Shorts"):
        said = json.dumps(kit.captions.script(kind, none), ensure_ascii=False)
        assert not any(w in said for w in ("0원", "69만", "85만", "그대로 남았", "만족도 조사 계획을 덧붙"))
    every = json.dumps(kit.captions.script("Demo", dict.fromkeys(none, True)), ensure_ascii=False)
    assert "비용은 0원" in every


# ── 촬영 ─────────────────────────────────────────────────────


def test_nothing_is_filmed_without_consent(kit):
    with pytest.raises(SystemExit, match="허락"):
        kit.shoot.main(["K1"])


def test_the_save_window_is_covered_except_the_file_name(kit, monkeypatch):
    """저장 창에서는 이름 칸과 단추만 보인다. 아직 다 그려지지 않은 창과 시작 화면은 통째로 가린다."""
    r = kit.shoot
    parts = {11: ("SysTreeView32", 0), 12: ("Edit", 1001), 13: ("Button", 1), 14: ("Button", 2), 15: ("Edit", 7)}
    monkeypatch.setattr(r.win32, "children", lambda h: list(parts) if h == 1 else [])
    monkeypatch.setattr(r.win32, "class_name", lambda h: parts.get(h, ("", 0))[0])
    monkeypatch.setattr(r.win32, "box", lambda h: (h, h, 10, 10))
    monkeypatch.setattr(r.win32, "owner", lambda h: 0)
    monkeypatch.setattr(r.win32, "title", lambda h: {3: "한글", 4: "새 문서 - 한글"}.get(h, ""))
    monkeypatch.setattr(r, "user32", type("U", (), {"GetDlgCtrlID": staticmethod(lambda h: parts[h.value][1])}))
    cam, box = r.Camera(0, set()), (0, 0, 900, 700)
    assert cam.hide(1, "#32770", "hancom", box, []) == [[box, [(12, 12, 10, 10), (13, 13, 10, 10)]]]
    assert cam.hide(2, "#32770", "hancom", box, []) == [[box, []]]
    assert cam.hide(3, "HwndWrapper[Hwp.exe;;1]", "hancom", box, []) == [[box, []]]
    assert cam.hide(4, "HwndWrapper[Hwp.exe;;1]", "hancom", box, []) == []


# ── 드라이버 시험 ────────────────────────────────────────────


class NoHost:
    """창 하나가 열려 있는 가짜 제어 프로세스. 무엇을 시켰는지만 적는다."""

    did: list[str] = []

    def begin(self, **_):
        pass

    async def state(self, _turn):
        self.did.append("보기")
        return {"windows": [{"id": "w1"}]}

    async def hancom(self, _turn, what, **_):
        self.did.append(what)
        return {}

    async def act(self, _turn, verb, target):
        self.did.append(f"{verb} {target}")

    async def ready(self):
        pass

    async def close(self):
        pass


async def test_an_emergency_stop_ends_the_driver_test(kit, monkeypatch):
    """사람이 비상 정지를 누르면 남은 시험을 하지 않고, 그 정지를 시험 도구가 풀지도 않는다."""
    drive, did = kit.drive, []
    monkeypatch.setattr(NoHost, "did", did)

    async def stopped(_):
        """멈춤"""
        raise drive.UiError("EMERGENCY_STOP", "비상 정지")

    async def next_one(_):
        """다음 시험"""
        did.append("h18")
        return "했다"

    monkeypatch.setattr(drive, "HostClient", NoHost)
    monkeypatch.setattr(drive.Session, "h17", stopped)
    monkeypatch.setattr(drive.Session, "h18", next_one)
    rows = await drive.play(["h17", "h18"])
    assert [r["id"] for r in rows] == ["H17"] and not did
    assert not drive.pressed_by_us(rows)
    # H18 은 스스로 누른 정지를 확인했을 때만 성공한다
    assert drive.pressed_by_us(await drive.play(["h18"]))
    # 끝까지 마쳤으면 쓰던 글을 저장하고 창을 닫는다. 남은 한글이 있으면 다음 시험이 시작하지 못한다
    assert did == ["h18", "보기", "save", "보기", "close w1"]


def test_a_trial_stops_when_the_user_stops_it(kit, monkeypatch, tmp_path):
    """사람이 멈췄으면 다음 시험도 창 정리도 하지 않는다. 그 밖의 실패면 남은 한글을 닫고 다음 시험을 한다."""
    import trial

    for code, ran, closed in (("USER_INPUT", ["K1"], 0), ("EMERGENCY_STOP", ["K1"], 0), ("LIMIT", ["K1", "K2"], 2)):
        asked, left = [], []
        monkeypatch.setattr(trial.W, "main", lambda a, c=code, asked=asked: asked.append(a) or [{"code": c}])
        monkeypatch.setattr(trial.W, "opened", lambda since: {(7, "hancom"), (8, "calculator")})
        monkeypatch.setattr(trial.W, "LOGS", tmp_path)
        monkeypatch.setattr(trial, "FOLDER", tmp_path)
        monkeypatch.setattr(trial.time, "sleep", lambda s: None)
        monkeypatch.setattr(kit.drive, "discard", left.append)
        trial.main(["K1", "K2", "--fresh"])
        assert [a[0] for a in asked] == ran and "--fresh" not in asked[-1][1:] * (len(asked) > 1)
        assert left == [{"7": "hancom"}] * closed


class _Veil:
    """배경막 위에 있는 창을 차례대로 내준다. 올릴 때마다 센다."""

    curtain = 7

    def __init__(self, *seen):
        self.seen, self.last = list(seen), []

    def above(self):
        self.last = self.seen.pop(0) if self.seen else self.last
        return [(1, "창", exe, (0, 0, 9, 9)) for exe in self.last]


def test_only_windows_that_were_really_there_are_strangers(kit, monkeypatch):
    """전체 화면을 찍으면 비서의 상태창도 찍힌다. 보는 사이 사라진 창은 종류나 프로그램을 읽지 못한다."""
    F = kit.shoot.F
    monkeypatch.setattr(F, "OURS", set(F.OURS))
    monkeypatch.setattr(F, "AREA", F.AREA)
    kit.shoot.frame("excel")
    cam = F.Camera(7, set())
    seen = [
        (1, "TkTopLevel", "python.exe", (0, 0, 9, 9)),
        (2, "", "", (0, 0, 9, 9)),
        (3, "Chrome_WidgetWin_1", "claude.exe", (0, 0, 9, 9)),
        (4, "MSO_KEYTIP_WINDOW_CLASS", "", (0, 0, 9, 9)),  # 종류까지 읽고 나서 사라진 Excel 의 단축키 글자
        (5, "Secret", "", (0, 0, 9, 9)),  # 아직 있는데 프로그램을 읽을 수 없으면 모르는 창이다
    ]
    monkeypatch.setattr(cam, "above", lambda: seen)
    monkeypatch.setattr(cam, "follow", lambda _a: None)
    monkeypatch.setattr(cam, "hide", lambda *_a: [])
    monkeypatch.setattr(F, "program_of", lambda _h: (None, 0))
    monkeypatch.setattr(F.win32, "owner", lambda _h: 0)
    monkeypatch.setattr(F.win32, "alive", lambda h: h != 4)
    cam.look()
    assert [s["class"] for s in cam.strangers] == ["Chrome_WidgetWin_1", "Secret"]


def test_filming_waits_until_nothing_is_over_the_curtain(kit, monkeypatch):
    F, lifted, front = kit.shoot.F, [], []  # noqa: N806
    monkeypatch.setattr(F, "lift", lifted.append)
    monkeypatch.setattr(F.win32, "bring_front", front.append)
    monkeypatch.setattr(F.time, "sleep", lambda s: None)
    # 한글이 닫힌 뒤 늦게 올라온 창도 다시 덮는다. LG 화면 관리 창은 찍히지 않으므로 그대로 둔다
    F.settle(_Veil(["hwp.exe"], [], ["claude.exe"], ["lgdisplayservice.exe"]))
    assert lifted == [7, 7]
    # 비서의 상태창은 뜰 때 바로 앞에 있던 창을 도로 올린다. 그것이 사용자의 창이면 찍힌다
    assert front == [7]
    with pytest.raises(SystemExit):
        F.settle(_Veil(["claude.exe"]))


def test_the_second_request_can_be_filmed_again(kit, tmp_path, monkeypatch):
    """두 번째 요청만 다시 찍으면 첫 요청과 같은 폴더에 모인다. 앞서 만든 것은 지우지 않는다."""
    s = kit.shoot
    shot, work = tmp_path / "out/raw/2026-12-28_1", tmp_path / "work"
    (shot / "results").mkdir(parents=True)
    work.mkdir()
    monkeypatch.setattr(s, "OUT", tmp_path / "out")
    monkeypatch.setattr(s.T, "FOLDER", work)
    monkeypatch.setattr(s.F, "STUDIO", tmp_path / "studio")
    (shot / "results" / f"film_K1_take1_{s.G.FIRST}").write_bytes(b"one")
    (shot / "grade.json").write_text("{}", "utf-8")
    (work / s.G.FIRST).write_bytes(b"one")
    (work / s.G.SECOND).write_bytes(b"two")
    assert s.again() == shot
    assert [p.name for p in work.iterdir()] == [s.G.FIRST]
    assert [p.read_bytes() for p in (tmp_path / "studio").rglob(s.G.SECOND)] == [b"two"]
    assert len(list(shot.glob("grade_*.json"))) == 1
    (work / s.G.FIRST).write_bytes(b"changed")
    with pytest.raises(SystemExit):
        s.again()


@pytest.fixture
def screen(kit, monkeypatch):
    """녹화 대신 한 가지 색의 화면을 내주는 편집용 화면. (만드는 함수, 화면 색을 바꾸는 곳)"""
    from PIL import Image

    C, now = kit.timeline.C, {"color": "white"}  # noqa: N806
    base = C.Desktop.__base__
    monkeypatch.setattr(base, "__init__", lambda self, take, size: vars(self).update(take=take, size=size))
    monkeypatch.setattr(base, "at", lambda self, t: Image.new("RGB", self.size, now["color"]))

    def make(covers, track=(), kind=C.Desktop):
        log = {"covers": covers, "track": list(track)}
        d = kind.__new__(kind)
        d.setup(type("T", (), {"log": log, "last_live": 200.0}), (1920, 1440))
        return d

    return make, now


SIDE, SAVE, HWP = [254, 404, 231, 786], [60, 40, 1278, 801], [60, 40, 1800, 1360]


def test_a_folder_list_is_never_seen_while_its_window_arrives(kit, screen):
    """탐색기는 다른 자리에 떴다가 옮겨진다. 옮긴 자리만 가리면 그사이 폴더 이름이 드러났다."""
    make, now = screen
    d, seen = make([[0.0, []], [5.0, [[SIDE, []]]], [9.0, [[SAVE, []], [SIDE, []]]]]), {}
    for t, color in ((4.8, "white"), (4.95, "red"), (5.3, "red"), (5.55, "red"), (5.7, "blue"), (9.1, "blue")):
        now["color"] = color
        seen[t] = d.at(t).getpixel((900, 700))
    assert seen[4.95] == seen[5.3] == seen[5.55] == (255, 255, 255)  # 직전 화면에 멈춰 있다
    assert seen[5.7] == (0, 0, 255)
    assert seen[9.1] == kit.timeline.C.VEIL  # 대화상자는 제자리에 뜨므로 멈추지 않고 가리기만 한다


def test_a_window_behind_never_opens_a_hole_in_the_one_in_front(kit, screen):
    """탐색기의 목록 위에 저장 창이 떴다. 목록이 저장 창을 '겹친 창'으로 다시 보여 줘 저장 창의 목록이 비쳤다."""
    make, now = screen
    name = [262, 598, 1028, 27]
    d, now["color"] = make([[0.0, [[SAVE, [name]], [SIDE, [SAVE, HWP]]]]]), "red"
    out, veil = d.at(50.0), kit.timeline.C.VEIL
    assert [out.getpixel(p) for p in ((300, 700), (450, 450), (100, 500))] == [veil] * 3
    assert out.getpixel((400, 610)) == (255, 0, 0)  # 파일 이름 칸은 보인다
    assert out.getpixel((300, 1000)) == (255, 0, 0)  # 저장 창 아래의 한글 문서도 보인다


def test_the_film_says_which_take_it_shows(kit, tmp_path):
    """여러 번 찍어 고른 것을 한 번에 된 것처럼 보이지 않는다. 몇 번째 촬영인지 기록에서 센다."""

    def shot(day, key, take, status="COMPLETED", strangers=()):
        (tmp_path / day).mkdir(exist_ok=True)
        log = {"scenario": key, "status": status, "strangers": list(strangers)}
        (tmp_path / day / f"film_{key}_take{take}.json").write_text(json.dumps(log), "utf-8")

    said = lambda: kit.timeline.retakes(tmp_path / "b", {"K1": "film_K1_take1", "K2": "film_K2_take2"})  # noqa: E731
    shot("b", "K1", 1)
    shot("b", "K2", 1, strangers=[{}])
    shot("b", "K2", 2)
    assert said() == {"K1": (1, 0), "K2": (2, 0)}
    shot("a", "K1", 1, strangers=[{}])
    shot("a", "K2", 1, status="FAILED")
    assert said() == {"K1": (2, 0), "K2": (3, 1)}  # (쓴 것이 몇 번째인지, 그 앞에 끝내지 못한 횟수)


def test_a_closing_dialog_is_covered_whole(kit, screen):
    """저장 창이 닫힌 뒤 가림이 남는 동안, 파일 이름 칸 자리로 뒤의 문서가 띠처럼 비쳤다."""
    make, now = screen
    d, now["color"] = make([[0.0, [[SAVE, [[262, 598, 1028, 27]]]]], [60.0, []]]), "red"
    assert d.at(59.0).getpixel((400, 610)) == (255, 0, 0)
    assert d.at(60.3).getpixel((400, 610)) == kit.timeline.C.VEIL
    assert d.at(60.8).getpixel((400, 610)) == (255, 0, 0)


def test_the_screen_waits_while_hangul_starts(kit, screen):
    """한글 창은 그려지기 전부터 떠 있다고 기록된다. 그 창을 믿고 가림을 걷어 뒤의 폴더 목록이 비쳤다."""
    make, now = screen
    front = lambda t, app, box: [t, [0, 0], False, app and [app, box], None]  # noqa: E731
    track = [
        front(0, None, None),
        front(100, "files", [254, 206, 1417, 1029]),
        front(110, "hancom", [740, 449, 1080, 630]),
        front(110.8, "hancom", HWP),
        front(150, "hancom", [630, 484, 660, 472]),
    ]
    covers = [[0.0, []], [111.0, [[HWP, []]]], [114.0, []]]
    d, seen = make(covers, track, kit.timeline.Desktop), {}
    for t, color in ((109.8, "white"), (110.1, "red"), (112, "red"), (114.5, "red"), (114.7, "blue"), (150.1, "blue")):
        now["color"] = color
        seen[t] = d.at(t).getpixel((300, 700))
    assert seen[110.1] == seen[112] == seen[114.5] == (255, 255, 255)
    assert seen[114.7] == seen[150.1] == (0, 0, 255)
    assert d.at(150.2).getpixel((1900, 1300)) == kit.timeline.CURTAIN  # 걸쳐 뜬 알림이 있던 오른쪽 끝


def test_the_start_picture_is_not_taken_for_the_hangul_window(kit, screen):
    """한글의 시작 그림은 본 창과 같은 자리를 차지하지만 뒤가 비친다. 그 뒤에 뜬 본 창이 그려질 때까지 기다린다."""
    make, now = screen
    front = lambda t, app, box: [t, [0, 0], False, app and [app, box], None]  # noqa: E731
    track = [front(0, None, None), front(110, "hancom", [740, 449, 1080, 630]), front(110.1, "hancom", HWP)]
    track += [front(110.8, None, None), front(110.9, "hancom", HWP), front(180, None, None), front(181, "hancom", HWP)]
    d, now["color"] = make([[0.0, []]], track, kit.timeline.Desktop), "white"
    d.at(109.0)
    now["color"] = "red"
    assert [d.at(t).getpixel((300, 700)) for t in (110.75, 111.4)] == [(255, 255, 255)] * 2
    assert [d.at(t).getpixel((300, 700)) for t in (111.6, 181.2)] == [(255, 0, 0)] * 2


HANGUL = ["hancom", [60, 40, 1800, 1360]]


def test_the_view_stays_on_the_document_while_buttons_are_pressed(kit, tmp_path):
    """칸을 고르거나 글자 모양 단추를 누르는 동안에는 글자 커서가 잡히지 않는다. 마우스를 따라가면 표가 화면 밖으로 나간다."""
    track = [
        [T0 + 10, [900, 900], False, HANGUL, [640, 1250, 16]],
        [T0 + 11, [1500, 284], False, HANGUL, None],
        [T0 + 12, [1500, 284], True, HANGUL, None],
        [T0 + 12.1, [1100, 284], True, HANGUL, [1100, 284, 23]],  # 글자 크기 칸
        [T0 + 13, [1500, 284], False, HANGUL, [640, 1250, 16]],
    ]
    kit.timeline.use(tmp_path)
    take = kit.timeline.Take(filmed(tmp_path, track=track))
    for t in (10, 11, 12, 12.1, 13):
        assert kit.timeline.aim(take, T0 + t, (1920, 912), 1500) == (960, 1250, 1500)
    assert kit.timeline.aim(take, T0 + 12, (1080, 1060), 880)[0] == 960  # 세로 영상도 본문의 가운데


def test_the_view_shows_the_field_being_filled_in_a_wide_dialog(kit, tmp_path):
    """표 만들기 창은 본문과 같은 크기로 뜬다. 칸 수를 적는 왼쪽 위가 보여야 한다."""
    kit.timeline.use(tmp_path)
    take = kit.timeline.Take(filmed(tmp_path, track=[[T0 + 10, [900, 900], False, HANGUL, [208, 163, 23]]]))
    assert kit.timeline.aim(take, T0 + 10, (1080, 1060), 880)[:2] == (208, 163)


def test_the_opening_shows_cells_being_typed(kit, tmp_path):
    """맨 앞 장면은 글자를 가장 오래 이어 친 때부터 보인다. 칸을 고르고 단추를 누르는 때가 아니다."""
    kit.timeline.use(tmp_path)
    tools = [("hancom_table", 20, 40, "DONE")]
    typing = lambda a, b: [[T0 + a + i / 10, [0, 0], False, HANGUL, [640, 1250, 16]] for i in range(int((b - a) * 10))]  # noqa: E731
    still = lambda a, b: [[T0 + a + i / 10, [0, 0], False, HANGUL, None] for i in range(int((b - a) * 10))]  # noqa: E731
    track = [*typing(19, 21), *still(21, 24), *typing(24, 28), *still(28, 40)]
    (c,) = kit.render.hook(kit.timeline.Take(filmed(tmp_path, tools=tools, track=track)), 7, "글")
    assert abs(c.a - (T0 + 24)) < 0.2 and abs(c.b - c.a - 7) < 0.01


def test_a_tall_film_shows_the_whole_width_of_the_table(kit, tmp_path):
    """세로 영상은 좁다. 앞 장면이 옆을 보고 있었어도 본문의 가운데로 와야 금액 칸이 잘리지 않는다."""
    kit.timeline.use(tmp_path)
    calc = ["calculator", [600, 300, 480, 760]]
    track = [[T0 + 10, [0, 0], False, calc, None], [T0 + 20, [0, 0], False, HANGUL, [1300, 1250, 16]]]
    take = kit.timeline.Take(filmed(tmp_path, track=track))
    cuts = [kit.timeline.Cut(take.stem, T0 + 18, T0 + 24, 1, "table")]
    left, _, right, _ = kit.timeline.path(take, cuts, (1080, 1060), 880)[-1]
    assert left < 635 and right > 1306  # 녹화에서 표가 차지한 자리


def test_the_two_tables_are_only_shown_when_the_totals_can_be_read(kit, tmp_path, monkeypatch):
    """표 비교 그림은 정해 둔 자리를 잘라 온다. 다시 찍어 표가 옮겨 가면 엉뚱한 곳을 보이지 않고 멈춘다."""
    R = kit.render  # noqa: N806
    kit.timeline.use(tmp_path)
    takes = [kit.timeline.Take(filmed(tmp_path, k, [("hancom_edit", 10, 20, "DONE")])) for k in ("K1", "K2")]
    rows = lambda n: [["표: 합계", True, f"합계 4개 항목 {n}"]]  # noqa: E731
    (tmp_path / "grade.json").write_text(json.dumps({"원본": rows("690,000"), "수정본": rows("850,000")}), "utf-8")

    class Still:
        def __init__(self, take, t):
            self.p = type("P", (), {"kill": lambda self: None})()

        def at(self, t):
            return R.Image.new("RGB", (1920, 1440), "white")

    monkeypatch.setattr(kit.timeline, "Desktop", Still)
    monkeypatch.setattr(kit.timeline, "read_text", lambda _: {"0.jpg": "합계 690,000", "1.jpg": "6. 기대 효과"})
    with pytest.raises(SystemExit, match="합계를 읽지 못했습니다"):
        R.compare(R.WIDE, takes)
    monkeypatch.setattr(kit.timeline, "read_text", lambda _: {"0.jpg": "합계 690,000", "1.jpg": "합 계 850, 000"})
    assert R.compare(R.TALL, takes).size == (1080, 1920)


def test_the_view_does_not_move_while_the_picture_waits(kit, tmp_path):
    """한글이 켜지는 동안 화면은 직전 장면에 멈춰 있다. 카메라만 먼저 가면 계산기가 잘려 보인다."""
    kit.timeline.use(tmp_path)
    calc = ["calculator", [1200, 700, 480, 700]]
    track = [[T0 + 10, [0, 0], False, calc, None], [T0 + 19.6, [0, 0], False, None, None]]
    track += [[T0 + 20, [9, 9], True, HANGUL, [640, 364, 16]]]
    take = kit.timeline.Take(filmed(tmp_path, track=track))
    cuts = [kit.timeline.Cut(take.stem, T0 + 19, T0 + 26, 1, "open")]
    spots = kit.timeline.path(take, cuts, (1920, 912), 1500, lambda t: T0 + 19.8 <= t < T0 + 23)
    assert len(set(spots[:119])) == 1  # 멈추기 조금 전부터, 앞에 창이 없는 때에도 그대로
    assert spots[121] == spots[-1] != spots[100]  # 화면이 바뀔 때 함께 바뀐다


def test_programs_are_called_by_their_korean_names(kit, tmp_path):
    kit.timeline.use(tmp_path)
    stem = filmed(tmp_path, tools=[("desktop_launch_application", 10, 12, "DONE")])
    take = kit.timeline.Take(stem)
    take.events = [(at_, ty, {"text": "프로그램 열기: hancom"}) for at_, ty, _ in take.events]
    assert take.acts()[0][3] == "프로그램 열기: 한컴오피스 한글"
