# ruff: noqa: E501 (표의 문구는 한 줄로 둔다)
"""기록으로 보고서와 CSV 를 만든다. 사용법: .venv\\Scripts\\python.exe demo\\benchmark\\report.py

- 실제 시험(live)과 모의 시험(mock)은 다른 절에 둔다. 합치거나 평균을 함께 내지 않는다.
- 모델끼리는 두 모델이 모두 푼 같은 문제(번호·환경·보는 방식·회차)로만 비교한다.
- 돌리지 않은 시험은 까닭과 함께 '미실행', 할 수 없는 조합은 'N/A' 로 적는다.
"""

import csv
import json
import statistics
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
from app.providers.models import MODELS, label  # noqa: E402

from demo.benchmark import scenarios  # noqa: E402

Row = dict[str, Any]
LOGS = Path(__file__).resolve().parent / "logs"
DOC, CSV = ROOT / "docs/MODEL_BENCHMARK.md", ROOT / "docs/MODEL_BENCHMARK.csv"
BEGIN, END = "<!-- 결과 시작: report.py 가 만든다. 손으로 고치지 않는다 -->", "<!-- 결과 끝 -->"
PLACE = {"docker": "가상 데스크톱", "windows": "이 PC"}
MODE = {"accessibility": "글", "vision": "그림"}
ROUND = "phase52"  # 환경이 달라진 뒤 두 모델을 같은 조건에서 다시 돌린 기록. 앞의 성적과 합치지 않는다
DUEL = ["k-exaone", "claude-haiku-5-5"]
EFFORT = "effort"  # K-EXAONE 의 사고 수준만 바꿔 돌린 기록
EFFORTS = {"low": "낮음", "high": "높음"}
CAP = 12  # 기록에 한도를 남기기 전(2026-12-24 이전)의 모델 호출 한도
CAPS = {12: "12번", 20: "20번"}  # 호출 한도만 바꿔 돌린 기록. logs/cap 아래에 한도와 벌마다 폴더가 하나씩 있다
FULL = "full20"  # 앱의 한도를 20으로 늘린 뒤 12문제를 모두 다시 돌린 기록. 한도만 다른 사고 수준 '높음' 기록과 견준다
WRITING = ("B03", "B04", "B14")
COMPARED = ["k-exaone", "claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6"]
# 1 = 지난 시험의 파일이 새 시험에도 들어가던 환경(2026-12-26까지), 2 = 시험마다 나눈 환경. 서로 다른 성적은 합치지 않는다
ENV = 2
# 환경 1에서 모델이 지난 시험의 자료를 연 회차(작업 번호). 원본 기록은 고치지 않고 보고서에서만 가려 보인다
OPENED = {
    "40978d55-921a-490c-b049-116e98966109": "지난 시험의 글을 읽음",
    "1ceb2faf-585d-4437-b525-1d5b9fe12071": "지난 자료의 폴더를 엶",
    "d770149f-d59a-4c7d-ac8c-00c370fa731f": "지난 자료의 폴더를 엶",
    "8531c944-18ef-41a3-b71e-3c9b9e649d4d": "지난 자료의 폴더를 엶",
}
FEW = 30  # 이보다 적으면 우연과 실력을 가를 수 없다
COLUMNS = [
    "kind", "case", "title", "group", "model", "response_models", "place", "mode", "input", "effort", "take", "run_id", "at",
    "ok", "first_try", "void", "done", "wrong", "status", "code", "recovered", "calls", "calls_ok", "calls_refused",
    "actions", "wrong_actions", "blocked_actions", "asked_user", "resumed", "wall_s", "net_s", "model_s", "ui_s",
    "refused_s", "retry_wait_s", "approval_s", "tokens_in", "tokens_out", "tokens_cache", "screens", "tool_fee_micro",
    "cost_micro", "cost_held_micro", "cost_unknown_calls", "cpu_avg", "cpu_max", "ram_avg_mb", "ram_max_mb", "battery_used", "note",
    "round", "tokens_cache_write", "faults", "cap", "env", "leaked",
]  # fmt: skip


def key(r: Row) -> tuple[str, str, str, int]:
    return r["case"], r["place"], r["mode"], r["take"]


def scored(rows: Iterable[Row], kind: str = "live") -> list[Row]:
    """성적으로 치는 기록. 시험 조건이 만들어지지 않은 것(void)은 뺀다."""
    return [r for r in rows if r["kind"] == kind and not r["void"]]


def shared(rows: list[Row], models: list[str]) -> list[Row]:
    """모든 모델이 똑같이 푼 문제만 남긴다."""
    both = set.intersection(*({key(r) for r in rows if r["model"] == m} for m in models))
    return [r for r in rows if r["model"] in models and key(r) in both]


def money(micro: float | None) -> str:
    return "—" if micro is None else f"${micro / 1_000_000:.6f}"


def _avg(rows: list[Row], k: str, f: Callable[[list[float]], float] = statistics.fmean, form: str = "{:.0f}") -> str:
    known = [r[k] for r in rows if r.get(k) is not None]
    return form.format(f(known)) if known else "—"


def _rate(rows: list[Row], k: str) -> str:
    return f"{sum(bool(r[k]) for r in rows)}/{len(rows)}"


def _sum(rows: list[Row], k: str) -> str:
    known = [r[k] for r in rows if r.get(k) is not None]
    return f"{sum(known):,}" if known else "—"


def _recovered(rows: list[Row]) -> str:
    hurt = [r for r in rows if r["wrong_actions"] or r["case"] in ("B10", "B15")]
    return _rate(hurt, "ok") if hurt else "—"


def _per_success(rows: list[Row]) -> str:
    if any(r["cost_unknown_calls"] for r in rows):
        return "금액 미확정"
    wins = sum(r["ok"] for r in rows)
    return money(sum(r["cost_micro"] for r in rows) / wins) if wins else "성공 없음"


def _table(head: list[str], rows: Iterable[list[str]]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(r) + " |" for r in rows), ""]


def _by_model(rows: list[Row], models: list[str]) -> list[str]:
    out = []
    for m in models:
        mine = [r for r in rows if r["model"] == m]
        out.append([
            label(m), _rate(mine, "first_try"), _rate(mine, "ok"), _avg(mine, "done", form="{:.0%}"),
            f"{_avg(mine, 'wall_s')} / {_avg(mine, 'wall_s', statistics.median)}", _avg(mine, "net_s"),
            _avg(mine, "calls", form="{:.1f}"), _sum(mine, "calls_refused"), _sum(mine, "wrong_actions"), _recovered(mine),
            f"{_sum(mine, 'tokens_in')} / {_sum(mine, 'tokens_out')} / {_sum(mine, 'tokens_cache')}",
            money(sum(r["cost_micro"] for r in mine)), _per_success(mine),
        ])  # fmt: skip
    head = ["모델", "첫 시도 성공", "재시도 포함 성공", "조건을 채운 비율", "체감 시간 평균/중앙(초)", "순수 작업(초)", "평균 호출", "서버 거절", "안 된 행동", "오류 뒤 복구", "토큰 입력/출력/캐시", "비용", "성공 한 건당 비용"]
    return _table(head, out)


def _runs(rows: list[Row]) -> list[str]:
    head = ["시험", "모델", "환경", "보는 방식", "회차", "결과", "조건", "체감(초)", "순수(초)", "호출(거절)", "행동(안 됨)", "비용", "메모"]
    body = []
    for r in sorted(rows, key=lambda r: (r["case"], r["model"], r["place"], r["mode"], r["take"])):
        result = "무효" if r["void"] else "통과" if r["first_try"] else "재시도 뒤 통과" if r["ok"] else "실패"
        body.append([
            f"{r['case']} {r['title']}", label(r["model"]), PLACE[r["place"]], MODE[r["mode"]], str(r["take"]), result,
            f"{r['done']:.0%}" + (f", 잘못 {r['wrong']}" if r["wrong"] else ""), str(r["wall_s"]), str(r["net_s"]),
            f"{r['calls']}({r['calls_refused']})", f"{r.get('actions', 0)}({r['wrong_actions']})", money(r["cost_micro"]), r["note"],
        ])  # fmt: skip
    return _table(head, body)


def _faults(r: Row) -> str:
    return ", ".join(f"{k} {n}" for k, n in (r.get("faults") or {}).items()) or "없음"


def _tokens(r: Row) -> str:
    return " / ".join("—" if r.get(k) is None else f"{r[k]:,}" for k in ("tokens_in", "tokens_cache_write", "tokens_cache"))


def _asked(rows: list[Row]) -> str:
    """서버가 붐벼 거절한 것은 모델이 쓴 호출이 아니다."""
    return f"{statistics.fmean(r['calls'] - r['calls_refused'] for r in rows):.1f}"


def duel(rows: list[Row]) -> str:
    """같은 환경에서 돌린 두 모델. 둘 다 푼 같은 문제(번호와 회차)로만 비교한다."""
    live = scored(rows)
    out = ["### Phase 5.2: 같은 환경에서 다시 한 비교", ""]
    if {r["model"] for r in live} >= set(DUEL) and (same := shared(live, DUEL)):
        sides = [[r for r in same if r["model"] == m] for m in DUEL]
        lines: list[tuple[str, Callable[[list[Row]], str]]] = [
            ("공통 시험 수", lambda x: str(len(x))),
            ("최초 성공률", lambda x: _rate(x, "first_try")),
            ("최종 성공률", lambda x: _rate(x, "ok")),
            ("평균 작업 시간(초)", lambda x: _avg(x, "wall_s")),
            ("평균 순수 작업 시간(초)", lambda x: _avg(x, "net_s")),
            ("평균 호출 횟수(거절 제외)", _asked),
            ("작업당 평균 비용", lambda x: money(statistics.fmean(r["cost_micro"] for r in x)) + (" + 미확정" if any(r["cost_unknown_calls"] for r in x) else "")),
            ("오류 복구 성공률", _recovered),
            (f"한국어 문서 품질({'·'.join(WRITING)}에서 채운 조건)", lambda x: _avg([r for r in x if r["case"] in WRITING], "done", form="{:.0%}")),
        ]  # fmt: skip
        out += _table(["항목", *map(label, DUEL)], ([name, *map(f, sides)] for name, f in lines))
        left = len(live) - len(same)
        out += [f"두 모델이 모두 푼 같은 문제만 셌습니다. 한쪽만 돌려 뺀 시험은 {left}번입니다.", ""]
        if len(sides[0]) < FEW:
            out += [f"문제 수가 {len(sides[0])}개뿐이라 어느 모델이 낫다고 확정할 수 없습니다. 경향으로만 보십시오.", ""]
        cases = [c for c in scenarios.IDS if any(r["case"] == c for r in same)]
        by_case = [[[r for r in side if r["case"] == c] for side in sides] for c in cases]
        out += ["#### 시험마다 견준 것", ""]
        out += _table(
            ["시험", *(f"{label(m)} {what}" for what in ("성공", "시간(초)", "호출") for m in DUEL)],
            ([f"{c} {scenarios.TITLES[c][1]}", *(_rate(x, "ok") for x in two), *(_avg(x, "wall_s") for x in two), *(_asked(x) for x in two)]
             for c, two in zip(cases, by_case, strict=True)),
        )  # fmt: skip
    else:
        out += ["두 모델이 함께 푼 문제가 아직 없어 비교하지 않습니다.", ""]
    everything = [r for r in rows if r["kind"] == "live"]
    if everything:
        out += ["#### 시험별 기록", "", "입력 토큰은 새로 보낸 것 / 캐시에 쓴 것 / 캐시에서 읽은 것입니다. 정확성은 채점 조건을 채운 비율입니다.", ""]
        head = ["시험", "모델", "회차", "최초", "최종", "시간(초)", "호출(거절)", "입력 토큰", "출력 토큰", "비용", "행동(안 됨)", "오류 뒤 복구", "정확성", "오류 갈래", "메모"]
        out += _table(head, ([
            f"{r['case']} {r['title']}", label(r["model"]), str(r["take"]), "무효" if r["void"] else "성공" if r["first_try"] else "실패",
            "무효" if r["void"] else "성공" if r["ok"] else "실패", str(r["wall_s"]), f"{r['calls']}({r['calls_refused']})", _tokens(r),
            "—" if r["tokens_out"] is None else f"{r['tokens_out']:,}", money(r["cost_micro"]) + (" + 미확정" if r["cost_unknown_calls"] else ""),
            f"{r.get('actions', 0)}({r['wrong_actions']})", {None: "오류 없음", True: "복구", False: "못 함"}[r.get("recovered")],
            f"{r['done']:.0%}" + (f", 잘못 {r['wrong']}" if r["wrong"] else ""), _faults(r), r["note"],
        ] for r in sorted(everything, key=lambda r: (r["case"], DUEL.index(r["model"]) if r["model"] in DUEL else 9, r["take"]))))  # fmt: skip
    return "\n".join(out)


def limits(rows: list[Row], what: str = "호출 한도") -> str:
    over: list[tuple[str, Callable[[list[Row]], str]]] = [
        (f"호출 {CAP}번을 넘겨 통과한 시험", lambda x: str(sum(r["ok"] and r["calls"] - r["calls_refused"] > CAP for r in x))),
        ("행동이나 시간 한도에 닿은 시험", lambda x: str(sum(r["code"] in ("LIMIT_ACTIONS", "LIMIT_TIME") for r in x))),
    ]  # fmt: skip
    return levels(rows, "cap", CAPS, what, over)


def levels(rows: list[Row], by: str = "effort", names: dict[Any, str] = EFFORTS, what: str = "사고 수준", more: Iterable[Any] = ()) -> str:
    """K-EXAONE의 설정 하나만 두 가지로 바꿔 돌린 것. 양쪽이 모두 푼 같은 문제로만 비교한다."""
    live = scored(rows)
    sides = [[r for r in live if r[by] == e] for e in names]
    both = {key(r) for r in sides[0]} & {key(r) for r in sides[1]}
    sides = [[r for r in side if key(r) in both] for side in sides]
    first, second = names.values()
    peeked = {key(r) for side in sides for r in side if r.get("task") in OPENED}
    if peeked:
        name = "지난 시험의 자료를 연 회차를 양쪽에서 뺀 최종 성공률"
        more = [(name, lambda x: _rate([r for r in x if key(r) not in peeked], "ok")), *more]
    out = [f"### K-EXAONE의 {what}: {first}과 {second}", ""]
    if both:
        lines: list[tuple[str, Callable[[list[Row]], str]]] = [
            ("공통 시험 수", lambda x: str(len(x))),
            ("최초 성공률", lambda x: _rate(x, "first_try")),
            ("최종 성공률", lambda x: _rate(x, "ok")),
            ("순수 작업 시간 평균/중앙(초)", lambda x: f"{_avg(x, 'net_s')} / {_avg(x, 'net_s', statistics.median)}"),
            ("체감 시간 평균/중앙(초)", lambda x: f"{_avg(x, 'wall_s')} / {_avg(x, 'wall_s', statistics.median)}"),
            ("답 하나에 걸린 시간(초)", lambda x: f"{sum(r.get('model_s') or 0 for r in x) / max(1, sum(r['calls_ok'] for r in x)):.1f}"),
            ("평균 호출 횟수(거절 제외)", _asked),
            ("호출 한도에 닿은 시험", lambda x: str(sum(r["calls"] - r["calls_refused"] >= (r.get("cap") or CAP) for r in x))),
            *more,
            ("평균 출력 토큰", lambda x: _avg(x, "tokens_out", form="{:,.0f}")),
            ("서버 거절", lambda x: _sum(x, "calls_refused")),
            ("오류 복구 성공률", _recovered),
            (f"한국어 문서 품질({'·'.join(WRITING)}에서 채운 조건)", lambda x: _avg([r for r in x if r["case"] in WRITING], "done", form="{:.0%}")),
        ]  # fmt: skip
        body = ([name, *map(f, sides)] for name, f in lines)
        out += _table(["항목", *names.values()], (r for r in body if r[1:] != ["—", "—"]))
        out += [f"양쪽이 모두 푼 같은 문제만 셌습니다. 한쪽만 돌려 뺀 시험은 {len(live) - sum(map(len, sides))}번입니다.", ""]
        out += ["#### 시험마다 견준 것", "", "시간은 서버가 거절한 동안을 뺀 순수 작업 시간입니다.", ""]
        cases = [c for c in scenarios.IDS if any(k[0] == c for k in both)]
        by_case = [[[r for r in side if r["case"] == c] for side in sides] for c in cases]
        out += _table(
            ["시험", *(f"{name} {item}" for item in ("성공", "시간(초)", "호출") for name in names.values())],
            ([f"{c} {scenarios.TITLES[c][1]}", *(_rate(x, "ok") for x in two), *(_avg(x, "net_s") for x in two), *(_asked(x) for x in two)]
             for c, two in zip(cases, by_case, strict=True)),
        )  # fmt: skip
    else:
        out += ["양쪽이 함께 푼 문제가 아직 없어 비교하지 않습니다.", ""]
    head = ["시험", what, "회차", "결과", "조건", "체감(초)", "순수(초)", "호출(거절)", "출력 토큰", "행동(안 됨)", "메모"]
    everything = sorted((r for r in rows if r["kind"] == "live"), key=lambda r: (r["case"], list(names).index(r[by]), r["take"]))
    out += [f"#### {what} 시험의 기록", ""]
    out += _table(head, ([
        f"{r['case']} {r['title']}", names[r[by]], str(r["take"]), _result(r),
        f"{r['done']:.0%}" + (f", 잘못 {r['wrong']}" if r["wrong"] else ""), str(r["wall_s"]), str(r["net_s"]), f"{r['calls']}({r['calls_refused']})",
        "—" if r["tokens_out"] is None else f"{r['tokens_out']:,}", f"{r.get('actions', 0)}({r['wrong_actions']})", "; ".join(x for x in (OPENED.get(r.get("task", "")), r["note"]) if x),
    ] for r in everything))  # fmt: skip
    return "\n".join(out)


def _result(r: Row) -> str:
    said = "무효" if r["void"] else "통과" if r["first_try"] else "재시도 뒤 통과" if r["ok"] else "실패"
    return f"무효로 봄(채점은 {said})" if r.get("task") in OPENED else said


def _not_run(rows: list[Row], reasons: dict[str, str]) -> list[str]:
    """시험마다 아직 하지 않은 모델과 까닭."""
    done = {(r["case"], r["model"]) for r in scored(rows)}
    body = []
    for cid, (group, title) in scenarios.TITLES.items():
        na = [f"{PLACE[p]}·{MODE[m]}: {why}" for p in PLACE for m in MODE if (why := scenarios.not_applicable(cid, p, m))]
        ways = {m for p in PLACE for m in MODE if not scenarios.not_applicable(cid, p, m)}
        cannot = [m for m in COMPARED if not ways & set(MODELS[m].modes)]
        na += [f"{label(m)}: 그림을 보지 못하는 모델" for m in cannot]
        left = [f"{label(m)}({reasons.get(m, '아직 돌리지 않음')})" for m in COMPARED if (cid, m) not in done and m not in cannot]
        body.append([f"{cid} {title}", group, "<br>".join(left) or "없음", "<br>".join(na) or "없음"])
    return _table(["시험", "묶음", "미실행 모델과 까닭", "N/A(할 수 없는 조합)"], body)


def render(rows: list[Row], reasons: dict[str, str] | None = None) -> str:
    whole, again, tuned, capped, full = rows, *([r for r in rows if r.get("round") == name] for name in (ROUND, EFFORT, "cap", FULL))
    rows = [r for r in rows if not r.get("round")]
    out: list[str] = ["### 실제 모델로 돌린 결과", ""]
    live = scored(rows)
    if not live:
        out += ["실제 모델로 돌린 결과가 아직 없습니다.", ""]
    for place in PLACE:
        for mode in MODE:
            here = [r for r in live if (r["place"], r["mode"]) == (place, mode)]
            models = [m for m in MODELS if any(r["model"] == m for r in here)]
            if not here:
                continue
            out += [f"#### {PLACE[place]}, {MODE[mode]}로 보기", ""]
            if len(models) > 1:
                same = shared(here, models)
                n = len({key(r) for r in same})
                out += [f"모든 모델이 똑같이 푼 문제 {n}개로만 비교했습니다."] if n else ["모든 모델이 함께 푼 문제가 없어 비교하지 않습니다."]
                out += ["", *(_by_model(same, models) if n else [])]
                if 0 < n < FEW:
                    out += [f"문제 수가 {n}개뿐이라 어느 모델이 낫다고 확정할 수 없습니다. 경향으로만 보십시오.", ""]
            else:
                out += _by_model(here, models)
                if len(here) < FEW:
                    out += [f"{len(here)}번 돌린 값이라 확정된 성공률로 볼 수 없습니다.", ""]
    everything = [r for r in rows if r["kind"] == "live"]
    if everything:
        out += ["#### 시험별 기록", "", *_runs(everything)]
        pair = [r for r in live if r["place"] == "docker"]
        modes = [{(r["case"], r["model"], r["take"]) for r in pair if r["mode"] == m} for m in MODE]
        if same_task := modes[0] & modes[1]:
            out += ["#### 글로 보기와 그림으로 보기", "", "같은 모델이 같은 문제를 두 방식으로 푼 것만 셌습니다.", ""]
            both = [r for r in pair if (r["case"], r["model"], r["take"]) in same_task]
            out += _table(["보는 방식", "성공", "체감 시간 평균(초)", "평균 호출", "비용"], (
                [MODE[m], _rate(x, "ok"), _avg(x, "wall_s"), _avg(x, "calls", form="{:.1f}"), money(sum(r["cost_micro"] for r in x))]
                for m in MODE if (x := [r for r in both if r["mode"] == m])
            ))  # fmt: skip
    if again:
        out += [duel(again)]
    if tuned:
        out += [levels(tuned)]
    if capped:
        out += [limits(capped)]
    if full:
        out += [limits([r | {"cap": CAP} for r in tuned if r["effort"] == "high"] + full, "호출 한도(12문제 전체)")]
    out += ["### 미실행과 N/A", "", *_not_run(whole, reasons or {})]
    mock = [r for r in rows if r["kind"] == "mock"]
    out += ["### 모의 시험", "", "시험 도구가 제대로 도는지 본 것입니다. 정해진 각본대로 답하는 모의 모델이라 아래 결과는 모델의 성능이 아닙니다. 비용도 임시 장부에 적힌 가짜 값입니다.", ""]
    out += _table(["시험", "흉내 낸 모델", "환경", "보는 방식", "채점"], (
        [f"{r['case']} {r['title']}", label(r["model"]), PLACE[r["place"]] + ("(가짜 PC)" if r["place"] == "windows" else ""), MODE[r["mode"]], "통과" if r["ok"] else "실패"]
        for r in sorted(mock, key=lambda r: (r["case"], r["model"]))
    )) if mock else ["모의 시험 기록이 없습니다.", ""]  # fmt: skip
    return "\n".join(out).rstrip()


def write_csv(rows: list[Row], path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, COLUMNS, extrasaction="ignore", restval="")
        w.writeheader()
        for r in rows:  # 오류 갈래를 세기 전의 기록은 '없음'이 아니라 빈칸이다
            told = {k: "|".join(r.get(k, [])) for k in ("response_models", "leaked")}
            w.writerow({"env": 1} | r | told | {"faults": _faults(r) if "faults" in r else ""})


def update(doc: Path, text: str) -> None:
    """표시한 자리만 바꾼다. 사람이 쓴 설명은 그대로 둔다."""
    old = doc.read_text("utf-8")
    head, rest = old.split(BEGIN, 1)
    doc.write_text(f"{head}{BEGIN}\n{text}\n{END}{rest.split(END, 1)[1]}", "utf-8", newline="\n")


def load(logs: Path = LOGS) -> list[Row]:
    from demo.benchmark.run import Book

    rows = [r for kind in ("live", "mock") for r in Book(logs / f"{kind}.jsonl").rows]
    rows += [r | {"round": name} for name in (ROUND, EFFORT, FULL) for r in Book(logs / name / "live.jsonl").rows]
    return rows + [r | {"round": "cap"} for f in sorted((logs / "cap").glob("*/live.jsonl")) for r in Book(f).rows]


def main() -> None:
    rows = load()
    why = LOGS / "reasons.json"  # {"모델 이름": "돌리지 못한 까닭"}
    reasons = json.loads(why.read_text("utf-8")) if why.exists() else {}
    write_csv(rows, CSV)
    update(DOC, render(rows, reasons))
    print(f"실제 {sum(r['kind'] == 'live' for r in rows)}건, 모의 {sum(r['kind'] == 'mock' for r in rows)}건 → {DOC.name}, {CSV.name}")


if __name__ == "__main__":
    main()
