"""한글 시연을 채점하고 편집하는 도구(demo/youtube/hancom). 모델도, 마우스도, 실제 영상도 쓰지 않는다."""

import json
import os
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
    import shoot
    import timeline

    for m in (captions, drive, grade, shoot, timeline):  # 이름이 같은 다른 시연 도구를 부르면 그쪽 비서가 켜진다
        assert Path(m.__file__).parent == TOOLS
    yield type("Kit", (), dict(grade=grade, timeline=timeline, captions=captions, shoot=shoot, drive=drive))
    sys.path[:] = path
    for n, m in before.items():
        sys.modules.pop(n, None)
        if m:
            sys.modules[n] = m


def test_loading_the_tools_leaves_the_environment_alone(kit):
    """불러오기만 해도 접속 번호가 시연용으로 바뀌어, 뒤에 도는 API 시험들이 접속을 거절당했다."""
    assert os.environ.get("APP_PORT") != str(kit.drive.W.PORT)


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
