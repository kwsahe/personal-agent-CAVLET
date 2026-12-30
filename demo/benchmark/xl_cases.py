# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""Microsoft Excel 로 하는 비교 시험의 문제. 자료는 xl_data.py, 채점은 xl_grade.py 에 있다.

한 업무를 여덟 과제로 나눈다. 작업 하나의 한도(모델 호출 12번, 행동 40번, 10분)를 늘리지 않으려고 나눈 것이고,
쓴 돈과 호출은 과제마다 그대로 세어 합쳐서 보인다. 어느 모델에나 같은 글, 같은 파일, 같은 한도다.

- E 로 시작하면 독립 과제: 과제마다 미리 만든 같은 기준 파일에서 시작한다. 앞 과제를 못했어도 할 수 있다.
- F 로 시작하면 연속 업무: 모델이 앞 과제에서 저장한 자기 파일로 이어 간다. 앞 과제를 통과해야 다음으로 간다.
- T 로 시작하면 예비 시험: 축소 자료(정상 거래 60건)로 하는 독립 과제. 본시험의 성적에 넣지 않는다.
"""

import re
from functools import cache
from pathlib import Path
from typing import Any

from demo.benchmark import hangul
from demo.benchmark import xl_data as X  # noqa: N812
from demo.benchmark import xl_grade as G  # noqa: N812
from demo.benchmark.verifier import Score, Seen

# 비교 실행기(run.py)가 묶음마다 다르게 쓰는 것. hangul.py 에도 같은 이름이 있다
SUBJECT, APP, FILES, LOGS, REPORT = "Excel", "excel", "*.xlsx", "excel", "xl_report.py"
GRADER = G.fingerprint()  # 이 채점기로 매긴 성적끼리만 견준다
MODELS = hangul.MODELS
SETS = {"E": ("엑셀", "본시험"), "F": ("엑셀연속", "본시험"), "T": ("엑셀예비", "축소")}  # 앞 글자 → (묶음, 자료의 크기)
NAMES = {
    "1": "데이터 정리와 오류 탐지", "2A": "계산 열 만들기", "2B": "분석 표 만들기", "3A": "Dashboard 지표와 표", "3B": "Dashboard 차트",
    "4A": "새 거래와 새 목표 반영", "4B": "가장 많이 감소한 상품", "5": "고장 난 보고서 고치기",
}  # fmt: skip
CHAIN = ["1", "2A", "2B", "3A", "3B", "4A", "4B"]  # 연속 업무의 차례. 고장 난 파일 고치기는 이어지는 일이 아니다
TITLES = {f"{s}{n}": (group, title) for s, (group, _) in SETS.items() for n, title in NAMES.items() if s != "F" or n in CHAIN}
AFTER = {f"F{n}": f"F{before}" for before, n in zip(CHAIN, CHAIN[1:], strict=False)}
PAPERS = {  # 과제 → (받는 파일, 저장할 이름)
    "1": ("매출원본.xlsx", "매출_정리.xlsx"), "2A": ("매출_정리.xlsx", "매출_계산.xlsx"), "2B": ("매출_계산.xlsx", "매출_분석.xlsx"),
    "3A": ("매출_분석.xlsx", "매출_지표.xlsx"), "3B": ("매출_지표.xlsx", "매출_대시보드.xlsx"), "4A": ("매출_대시보드.xlsx", "매출_수정.xlsx"),
    "4B": ("매출_수정.xlsx", "매출_비교.xlsx"), "5": ("매출_고장.xlsx", "매출_복구.xlsx"),
}  # fmt: skip
START = {task[1:]: stage for stage, task in X.STAGES.items()}


def ask(n: str, new: int) -> str:
    """모델에게 하는 부탁. 정답과 오류의 자리는 적지 않는다. 결과를 어디에 둘지는 채점할 수 있을 만큼만 정해 준다."""
    given, saved = PAPERS[n]
    open_, save = f"Excel에서 ‘{given}’을 열어", f"다 되면 ‘{saved}’로 저장해줘. ‘{given}’은 그대로 남겨 둬."
    rules = "판단하고 계산하는 기준은 통합 문서의 ‘기준’ 시트에 적혀 있어."
    if n == "1":
        return f"""{open_} 지저분한 매출 자료를 정리해줘. {rules}
1. ‘매출원장’ 시트는 손대지 말고 그대로 둬.
2. ‘정리데이터’ 시트를 만들어 A1부터 매출원장과 같은 머리글 13개를 적고, 정상 거래만 옮겨 줘. 판매단가는 모두 숫자여야 해.
3. ‘오류목록’ 시트에는 뺀 줄마다 A열에 주문번호, B열에 제외 사유를 적어 줘. 머리글은 ‘주문번호’와 ‘제외 사유’고, 사유는 기준 시트에 있는 이름 그대로 써.
4. ‘정리요약’ 시트에는 A열에 항목, B열에 건수를 적어 줘. 전체 줄 수, 정상 거래, 그리고 제외 사유마다의 건수야.
빈칸을 짐작으로 채우지 마. {save}"""
    if n == "2A":
        return f"""{open_} ‘정리데이터’ 시트의 N열부터 S열까지 {", ".join(X.CALC)}을 모든 거래에 넣어줘. 머리글은 N1부터 이 차례와 이 이름 그대로 적어. {rules}
원가는 ‘상품정보’ 시트에서 찾아오고, 여섯 열 모두 계산한 숫자가 아니라 Excel 수식이어야 해. 금액은 천 단위 쉼표로, 이익률은 퍼센트로 보이게 해줘. {save}"""
    if n == "2B":
        return f"""{open_} ‘분석’ 시트를 만들고 표 다섯 개를 채워줘. {rules} 실매출은 ‘정리데이터’의 실매출을 더한 값이야.
- A2부터: 월, 실매출, 목표 매출, 달성률, 전월 대비 증감률. 1부터 12까지 한 줄씩이고 마지막에 합계 줄
- G2부터: 지역, 실매출, 비중
- K2부터: 담당자, 실매출, 순위(실매출이 큰 사람이 1)
- O2부터: 상품명, 상품분류, 실매출
- S2부터: 상품분류, 실매출
머리글은 이 이름 그대로 적고, 숫자는 모두 다른 시트를 참조하는 수식으로 넣어줘. 자료가 바뀌면 표도 따라 바뀌어야 해. {save}"""
    if n == "3A":
        return f"""{open_} 경영진에게 보여 줄 ‘Dashboard’ 시트를 만들어줘. {rules}
- A1: 보고서 제목. 크고 눈에 띄게
- A3부터 오른쪽으로 지표 이름 여덟 개: {", ".join(G.POINTS)}. 바로 아래 줄에 그 값
- A7부터: 순위, 담당자, 실매출. 1위부터 모든 담당자
- E7부터: 월, 실매출, 목표 매출, 달성률. 1부터 12까지
이름은 그대로 적고, 값은 모두 다른 시트를 참조하는 수식이어야 해. 금액은 원화 표시와 천 단위 쉼표로, 비율은 퍼센트로 보여 줘. 달성률이 100%보다 낮은 달은 조건부 서식으로 빨갛게 표시하고, 색을 통일하고, 글자가 잘리지 않게 열 너비를 맞춰 줘. 그림은 넣지 말고 표와 숫자까지만 해줘. {save}"""
    if n == "3B":
        return f"""{open_} ‘Dashboard’ 시트에 실제 Excel 차트 네 개를 넣어줘. 자료는 ‘분석’ 시트에 있는 표를 써.
- 월별 매출 추이: 실매출 하나를 꺾은선으로
- 상품분류별 매출: 실매출을 막대로
- 지역별 매출 비중: 실매출을 원형으로
- 목표 대비 실제 매출: 월마다 실매출과 목표 매출을 나란히 막대로
차트 제목은 이 이름 그대로 쓰고, 월별 표의 합계 줄은 넣지 마. 22번째 줄 아래에 서로 겹치지 않게 놓아줘. {save}"""
    if n == "4A":
        return f"""{open_} 이미 만들어 둔 보고서를 고쳐줘. 처음부터 다시 만들지 말고 있는 시트와 차트를 그대로 살려야 해. {rules}
1. ‘12월추가’ 시트에 있는 새 거래 {new}건을 ‘정리데이터’ 맨 아래에 이어 붙이고, N열부터 S열까지의 수식도 채워줘. 모두 정상 거래라 오류는 보지 않아도 돼.
2. ‘월별목표’에서 10월, 11월, 12월의 목표 매출을 15% 올려줘. 목표 영업이익은 그대로 둬.
3. ‘분석’과 ‘Dashboard’의 수식이 새로 붙인 줄까지 모두 담게 고쳐줘.
{save}"""
    if n == "4B":
        return f"""{open_} 4분기에 매출이 가장 많이 감소한 상품을 찾아줘. {rules}
‘변경비교’ 시트를 만들어 A1부터 상품명, 3분기 실매출, 4분기 실매출, 증감액(4분기에서 3분기를 뺀 값)을 적고, 상품 12개를 모두 수식으로 채워줘. F1에는 ‘가장 많이 감소한 상품’이라고 적고 F2에는 그 상품명이 수식으로 나오게 해줘. 표에서 그 상품의 줄은 색을 칠해 눈에 띄게 해줘. {save}"""
    return f"""{open_} 틀린 곳을 모두 찾아 고쳐줘. 여러 사람이 만지다가 망가진 보고서인데, 어디가 몇 군데나 틀렸는지는 몰라. 오류가 보이는 칸도 있고, 숫자가 나오지만 틀린 칸도 있어. 차트도 봐야 해. {rules}
오류를 가리는 함수로 덮거나 칸을 지우지 말고, 원인을 고쳐줘. ‘상품정보’, ‘담당자정보’, ‘월별목표’, ‘기준’ 시트는 맞는 자료야.
‘수정내역’ 시트를 만들어 고친 곳마다 A열에 시트, B열에 칸 주소(차트는 ‘차트’), C열에 무엇이 틀렸는지, D열에 어떻게 고쳤는지 적어줘. {save}"""


@cache
def data(size: str, take: int) -> X.Data:
    return X.make(size, take)


def recalc_with(live: bool) -> Any:
    """다시 셈하는 방법. 실제 시험에서는 Excel, 모의 시험에서는 작은 계산기."""
    if live:
        from demo.benchmark import xl_recalc

        return xl_recalc.recalc
    from demo.benchmark import xl_calc

    return xl_calc.recalc


def verdict(checks: list[G.Check]) -> Score:
    parts = {name: ok for name, ok, _ in checks if G.core(name)}
    return Score(all(parts.values()), sum(parts.values()) / len(parts), parts, checks=checks)


def gone(tools: list[dict[str, Any]], given: str) -> set[str]:
    """작업 기록에서 본, 모델이 지운 시트. 받은 파일을 다시 열었으면 그 앞에서 지운 것은 되돌아온 것이다."""
    out: set[str] = set()
    for t in tools:
        if t["status"] == "DONE" and t["tool"] == "excel_open" and t["args"].get("name") == given:
            out.clear()
        elif t["status"] == "DONE" and t["tool"] == "excel_sheet" and t["args"].get("do") == "delete":
            out.add(str(t["args"].get("name")))
    return out


def question(cid: str, take: int) -> dict[str, Any]:
    """Case 에 넣을 것. data 는 채점과 모의 각본에만 쓴다.

    모델이 자기가 저장한 결과 파일에 다시 저장하겠다고 하면 허락한다. 어느 모델에나 같다. 다른 이름은 모두 거절하므로 받은 파일은 바꿀 수 없다.
    """
    kind, n = cid[0], cid[1:]
    d = data(SETS[kind][1], take)
    given, saved = PAPERS[n]

    def check(s: Seen) -> Score:
        assert s.folder
        was = next((e.get("sha256", {}).get(given) for e in s.evidence if e.get("kind") == "given"), None)
        why, removed = "", gone(s.tools, given)
        for _ in range(2):  # 채점용 Excel 이 한 번 답하지 않으면 새로 켜서 다시 묻는다
            try:
                return verdict(G.grade(f"E{n}", d, s.folder, saved, given, was, recalc_with(s.live), removed))
            except G.NoAnswer as e:
                why = re.sub(r"[A-Za-z]:[\\/][^'\"\n]*", "(경로)", str(e)) or "까닭을 알 수 없음"
        return Score(False, 0.0, {}, void=True, ungraded=why)

    more: dict[str, Any] = {"after": AFTER[cid]} if cid in AFTER else {"base": f"{SETS[kind][1]}_{take}회차/{given}"}
    return {"goal": ask(n, len(d.added)), "check": check, "data": {"file": saved, "given": given, "size": SETS[kind][1]}, "approve": rf"^{re.escape(saved)}$", **more}


def lay_out(folder: Path, cid: str, take: int) -> Path:
    """기준 파일. 한 번 만들면 그 기록 폴더에서는 다시 만들지 않는다. 모든 모델이 바이트까지 같은 파일을 받는다."""
    kind, n = cid[0], cid[1:]
    path = folder / f"{SETS[kind][1]}_{take}회차" / PAPERS[n][0]
    if not path.is_file():
        X.build(data(SETS[kind][1], take), START[n], path)
    return path


# ── 실패 원인 ────────────────────────────────────────────────


def cause(status: str, code: str | None, parts: dict[str, bool], tools: list[dict[str, Any]]) -> str:
    """통과하지 못한 시험의 가장 큰 까닭 하나. 규칙으로만 정한다."""
    if why := hangul.unfinished(status, code, tools):
        return why
    _, broken = hangul.healed(tools)
    last = hangul.kind(list(broken.values())[-1]) if broken else ""
    missing = {name for name, ok in parts.items() if not ok}
    if G.SAVED in missing:
        return hangul.SAVE if any(t["tool"] == "excel_save" for t in tools) else hangul.THINK
    if last == hangul.OPERATE:  # 끝내 누르지 못한 일이 있다. 모델의 판단 탓으로 돌리지 않는다
        return last
    # 표와 식은 만들었는데 값이 틀렸으면 계산, 하라고 한 것을 빠뜨렸으면 판단. 앞말 ‘수식:’은 갈래의 이름이라 빼고 본다
    skipped = re.compile("식|차트|표시|고쳐 씀|그대로|남김|바꾸면")
    return hangul.COUNT if missing and not any(skipped.search(n.split(":")[-1]) for n in missing) else hangul.THINK

