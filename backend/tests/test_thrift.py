"""모델에게 보내는 글과 헛도는 호출 줄이기(Phase 5.4 최적화). 정보는 그대로 두고 되풀이만 뺐는지 본다. 모델도 Excel 도 가짜다."""

import json
import re
from types import SimpleNamespace

import openpyxl
import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.agents import prompts, timing
from app.core.config import get_config
from app.db import session
from app.db.models import ModelCall
from app.host.apps import APPS
from app.providers.fake import use
from app.tools import desktop, excel, registry
from tests.test_claude import THOUGHT, make_task, reply
from tests.test_claude import play as answer
from tests.test_exaone import exaone, setenv  # noqa: F401 준비물
from tests.test_excel import args, pc, play  # noqa: F401 준비물
from tests.test_windows import on_windows, results

pytestmark = pytest.mark.skipif("excel" not in APPS, reason="이 PC 에 Microsoft Excel 이 없다")
SHEET = "엑셀 매출.xlsx 를 열어 합계를 내 줘"


def given(goal):
    return registry.for_task("work", ["gui"], "accessibility", "windows", goal)


async def asked(*uses):
    """시험 폴더에 통합 문서 하나를 두고 도구를 부탁한 결과."""
    wb = openpyxl.Workbook()
    for r in range(1, 121):
        wb.active.append([f"{r}줄", *range(r, r + 9)])
    wb.save(excel.KIND.place("") / "매출.xlsx")
    on_windows(SHEET)
    return results((await play([list(uses), "끝났습니다."])).requests[-1])


# ── 도구 정의 ────────────────────────────────────────────────


def test_definitions_do_not_spell_out_that_a_field_may_be_null():
    """비워도 되는 칸은 required 에 없는 것으로 안다. 모든 칸에 null 을 적으면 도구 정의가 1할쯤 길어진다."""
    for d in registry.definitions(given(SHEET)):
        assert '"null"' not in json.dumps(d) and '"default": null' not in json.dumps(d), d["name"]
    part = excel.TOOLS[0].input_schema["properties"]["parts"]["items"]
    assert part["properties"]["sheet"] == {"type": "string", "description": "시트 이름. 비우면 지금 시트"}
    assert part["required"] == ["range"] and part["properties"]["show"]["default"] == "values"


def test_a_field_sent_as_null_is_still_accepted():
    assert args("excel_read", parts=[{"sheet": None, "range": "A1"}]).parts[0].sheet is None
    assert args("excel_chart", chart="차트 1", source=None, title="월별").source is None


def test_a_workbook_task_is_not_given_tools_for_other_programs():
    few, every = given(SHEET), given("메모장에 회의 내용을 적고 엑셀 매출.xlsx 도 고쳐 줘")
    assert set(few) < set(every) and "desktop_enter_keys" in every
    # 대화상자에 답하고 창을 바꾸는 손은 남는다
    assert {"desktop_refresh_state", "desktop_invoke_element", "desktop_set_text", "desktop_press_key",
            "desktop_select_item", "desktop_launch_application", "desktop_close_window"} <= set(few)  # fmt: skip
    assert {t.name for t in excel.TOOLS} <= set(few)


@pytest.mark.parametrize(
    "goal", [SHEET, "계산기로 12*3 을 셈해 줘", "한글 문서로 회의록을 써 줘", "계산기 값을 엑셀에 적어 줘"]
)
def test_instructions_name_only_tools_the_model_has(goal):
    tools = given(goal)
    told = prompts.work("accessibility", "windows", 12, tools=tools)
    told += "".join(t.description for t in tools.values())
    named = set(re.findall(r"\b(?:desktop|excel|hancom)_[a-z_]+[a-z]\b", told))
    assert named <= set(tools), named - set(tools)


def test_rules_that_keep_the_user_safe_stay_in_every_task():
    told = prompts.work("accessibility", "windows", 12, tools=given(SHEET))
    for rule in ("비밀번호, 인증번호, 카드번호는", "이미 있는 파일은 덮어쓸 수 없으니", "사이트 주소를 짐작해서 열지 않는다",
                 "바로 멈춘다", "하지 않은 일을 했다고 말하지 않는다"):  # fmt: skip
        assert rule in told


# ── 결과 ────────────────────────────────────────────────────


STATE = {
    "snapshot_id": "s4",
    "active_window": {"application": "Microsoft Excel", "title": "매출.xlsx - Excel", "sheets": ["주문", "분석"]},
    "windows": [
        {"id": "s4-w1", "application": "Microsoft Excel", "title": "매출.xlsx - Excel", "sheets": ["주문", "분석"],
         "active": True, "blocks_others": True},
        {"id": "s4-w2", "application": "파일 탐색기", "title": "excel"},
    ],
    "elements": [],
    "signature": "ab",
}  # fmt: skip


def test_the_front_window_is_described_once():
    shown = desktop._public(STATE)
    assert shown["active_window"] == STATE["active_window"]
    assert shown["windows"] == [{"id": "s4-w1", "active": True, "blocks_others": True}, STATE["windows"][1]]
    assert len(STATE["windows"][0]) == 6 and "signature" not in shown  # 판정에 쓰는 원본은 그대로다


async def test_a_success_does_not_carry_an_empty_error(pc):  # noqa: F811
    seen = await asked(use("excel_open", name="매출.xlsx"), use("excel_open", name="없음.xlsx"))
    assert seen[1]["error_code"] == "NOT_FOUND" and seen[0]["ok"] is True and "error_code" not in seen[0]


async def test_listing_programs_names_the_documents_and_does_not_repeat_the_guide(pc):  # noqa: F811
    """프로그램의 쓰임새는 도구 설명에 이미 있다. 대신 무슨 문서가 있는지 알려 탐색기를 열어 보지 않게 한다."""
    seen = await asked(use("desktop_list_applications"))
    row = next(a for a in seen[0]["applications"] if a["application"] == "excel")
    assert row == {"application": "excel", "open": False, "documents": ["매출.xlsx"]}


# ── 읽기 ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("parts", "now", "rest"),
    [
        ([("A1:J60", "values")], ["A1:J60"], []),
        ([("A1:J100", "values")], ["A1:J60"], ["A61:J100"]),
        ([("A1:J10", "values"), ("A1:N1271", "values")], ["A1:J10", "A1:N35"], ["A36:N1271"]),
        ([("A1:J60", "values"), ("A1:B2", "values")], ["A1:J60"], ["A1:B2"]),
        ([("A1:J40", "shown"), ("L1:M3", "values")], ["A1:J20", "L1:M3"], ["A21:J40"]),
    ],
)
def test_a_reading_that_is_too_long_gives_the_first_rows(parts, now, rest):
    """통째로 거절하면 부른 값을 다 쓰고도 아무것도 모른다. 앞부분을 주고 어디부터 남았는지 적는다."""
    first, left = excel.fit([{"sheet": None, "range": r, "show": s} for r, s in parts])
    assert [p["range"] for p in first] == now and sorted(p["range"] for p in left) == sorted(rest)


def test_a_single_row_wider_than_the_limit_is_still_turned_back():
    with pytest.raises(ValidationError, match="600칸"):
        args("excel_read", parts=[{"range": "A1:ZZ3"}])


async def test_the_model_is_told_what_was_not_read(pc):  # noqa: F811
    seen = await asked(
        use("excel_open", name="매출.xlsx"),
        use("excel_read", parts=[{"range": "A1:J100"}, {"sheet": "Sheet", "range": "A1:B2"}]),
    )
    assert seen[1]["ok"] and [c["range"] for c in seen[1]["cells"]] == ["A1:J60"]
    assert len(seen[1]["cells"][0]["rows"]) == 61  # 열 글자 줄까지
    assert seen[1]["not_read"] == ["A61:J100", "'Sheet'!A1:B2"] and "600칸" in seen[1]["hint"]


# ── 호출 ────────────────────────────────────────────────────


async def test_output_room_stays_wide_once_an_answer_was_cut():
    """한 번 잘린 일에서 한도를 도로 줄이면 또 잘린다. 본시험에서 Haiku 의 잘린 답 14번 가운데 6번이 그랬다."""
    cap = get_config().max_output_tokens
    look = {"type": "tool_use", "name": "memory_search", "input": {"query": "이름"}}
    t, p = await answer(
        [reply(THOUGHT, stop="max_tokens"), reply({**look, "id": "t1"}, stop="tool_use"), "끝"],
        make_task(kind="chat", caps=()),
    )
    assert [r.max_tokens for r in p.requests] == [cap, cap * 2, cap * 2]


async def test_output_room_never_passes_the_ceiling():
    cfg = get_config()
    t, p = await answer([reply(THOUGHT, stop="max_tokens")] * 4 + ["끝"], make_task(kind="chat", caps=()))
    assert [r.max_tokens for r in p.requests][-1] == cfg.max_output_tokens_retry


# ── 기다리기 ─────────────────────────────────────────────────


@pytest.fixture
def paper(monkeypatch):
    """창의 상태를 시각에 따라 바꿔 볼 수 있는 문서 프로그램."""
    from app.host import paper as module
    from tests.xlsim import Clock

    clock = Clock()
    screen = {"front": lambda: 1, "focus": lambda: 1}
    win = SimpleNamespace(
        foreground=lambda: screen["front"](), focused=lambda _h: screen["focus"](), title=lambda _h: "이동",
        root=lambda h: h // 10 or h,
    )  # fmt: skip
    monkeypatch.setattr(module, "win32", win)
    monkeypatch.setattr(module, "time", clock)
    hand = SimpleNamespace(guard=SimpleNamespace(gate=lambda: None), press=lambda _k: None)
    p = module.Paper(SimpleNamespace(hand=hand, windows=lambda: [(2, "excel"), (1, "excel")], mine={1: "excel"}))
    return p, clock, screen


def test_a_dialog_that_is_ready_is_used_at_once(paper):
    p, clock, screen = paper
    screen |= {"front": lambda: 2, "focus": lambda: 21}
    assert p._dialog(1, "이동") == 2
    assert clock.now < 0.1  # 전에는 늘 0.3초를 쉬었다


def test_a_dialog_still_being_drawn_is_waited_for(paper):
    """창은 떴지만 아직 키보드를 받지 못하면 친 글이 사라진다. 받을 때까지, 길어야 전처럼 0.3초쯤 기다린다."""
    p, clock, screen = paper
    screen |= {"front": lambda: 2, "focus": lambda: 21 if clock.now > 0.2 else 1}  # 1 은 아직 문서 창
    p._dialog(1, "이동")
    assert 0.2 < clock.now < 0.35
    clock.now, screen["focus"] = 0.0, lambda: 0  # 알려 주지 않는 창이면 전과 같이 쉬고 간다
    assert p._dialog(1, "이동") == 2 and 0.3 < clock.now < 0.5


def test_closing_a_dialog_does_not_wait_longer_than_it_takes(paper):
    p, clock, screen = paper
    screen["front"] = lambda: 2 if clock.now < 0.05 else 1
    p._keys_to(2, "escape")
    assert 0.05 <= clock.now < 0.15


# ── 시간 기록 ────────────────────────────────────────────────

FIELDS = {
    "task", "models", "started_at", "finished_at", "total_s", "model_s", "model_slowest_s", "tool_s", "screen_s",
    "tokens_in", "tokens_cached", "tokens_out", "calls", "retries", "cut", "errors", "cost_micro", "ok", "status", "error_code",
}  # fmt: skip


async def test_every_finished_task_leaves_one_line_of_where_the_time_went(pc):  # noqa: F811
    pc.looking = 0
    was = pc.excel

    async def slow_look(turn, do, **a):
        pc.looking += 120  # 제어 프로세스가 화면을 읽는 데 쓴 시간(1000분의 1초)
        return await was(turn, do, **a)

    pc.excel = slow_look
    await asked(use("excel_open", name="매출.xlsx"), use("excel_open", name="없음.xlsx"))
    text = (get_config().data_dir / "logs" / "timing.jsonl").read_text("utf-8")
    (line,) = text.splitlines()
    r = json.loads(line)
    assert r.keys() == FIELDS
    assert r["calls"] == 2 and r["retries"] == 0 and r["errors"] == {"NOT_FOUND": 1} and r["screen_s"] == 0.12
    assert r["ok"] is (r["status"] == "COMPLETED") and r["total_s"] >= r["tool_s"] >= 0
    assert r["models"] == ["k-exaone"] and r["cost_micro"] == 0
    for secret in (
        "매출",
        "없음",
        "합계",
        str(get_config().workspace_dir),
    ):  # 무엇을 부탁했고 무슨 파일인지는 남기지 않는다
        assert secret not in text


async def test_tokens_cost_and_lost_answers_are_added_up(pc):  # noqa: F811
    await asked(use("excel_open", name="매출.xlsx"))
    with session.write() as s:
        calls = list(s.scalars(select(ModelCall).order_by(ModelCall.created_at)))
        calls[0].usage = {"input_tokens": 100, "cache_read_input_tokens": 900, "output_tokens": 40}
        calls[0].latency_ms, calls[0].actual_micro, calls[0].stop_reason = 2500, 1200, "max_tokens"
        calls[1].usage, calls[1].latency_ms = {"input_tokens": 50, "cache_creation_input_tokens": 10}, 61_000
        calls[1].status, task = "FAILED", calls[0].task_id
    r = timing.measure(task)
    assert (r["tokens_in"], r["tokens_cached"], r["tokens_out"], r["cost_micro"]) == (1060, 900, 40, 1200)
    assert (r["model_s"], r["model_slowest_s"], r["retries"], r["cut"]) == (63.5, 61.0, 1, 1)


async def test_a_record_that_cannot_be_written_does_not_harm_the_task(pc, monkeypatch):  # noqa: F811
    def full(*_a):
        raise OSError("디스크가 가득 찼습니다")

    monkeypatch.setattr("app.agents.timing.measure", full)
    seen = await asked(use("excel_open", name="매출.xlsx"))
    assert seen[0]["ok"]


def test_time_spent_reading_the_screen_is_counted():
    from app.host.uia import Uia

    ui = Uia.__new__(Uia)
    ui.spent, ui._observe = 0.0, lambda: "화면"
    assert ui.observe() == "화면" and ui.spent > 0
    assert ui.looked() >= 0 and ui.spent == 0.0
