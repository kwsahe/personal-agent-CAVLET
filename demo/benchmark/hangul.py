# ruff: noqa: E501, S311 (문구는 한 줄로 둔다. 무작위 값은 시험 문제일 뿐이다)
"""한컴오피스 한글로 하는 비교 시험 K1·K2·K2B·K3 의 문제와 채점, 실패 원인 분류.

- 요청문은 demo/youtube/hancom/asks.py, 문서 채점은 같은 폴더의 grade.py 를 그대로 쓴다. 여기서는 그것을 비교 도구에 잇기만 한다.
- 문제는 (번호, 회차)로만 정해진다. 어느 모델이 풀지는 알지 못한다.
- 핵심 항목이 모두 맞아야 통과다. 서식에서 모자란 것은 따로 세고 통과 여부에 넣지 않는다.
"""

import hashlib
import random
import re
from collections import Counter
from pathlib import Path
from typing import Any

from app.core.config import ROOT
from app.tools import hwpx

from demo.benchmark.verifier import Score, Seen
from demo.youtube.hancom import asks
from demo.youtube.hancom import grade as G  # noqa: N812

GROUP = "한글"
# 비교 실행기(run.py)가 묶음마다 다르게 쓰는 것. xl_cases.py 에도 같은 이름이 있다
SUBJECT, APP, FILES, LOGS, REPORT = "한글", "hancom", "*.hwpx", "hangul", "hangul_report.py"
AFTER = {"K2": "K1"}  # 앞 시험에서 저장한 문서로 이어 가는 것
TITLES = {
    "K1": (GROUP, "신규 기획안 작성"),
    "K2": (GROUP, "자기 문서를 이어서 수정"),
    "K2B": (GROUP, "같은 기준 문서를 수정"),
    "K3": (GROUP, "매번 바뀌는 조건"),
}
MODELS = ("k-exaone", "claude-haiku-5-5", "claude-sonnet-5-6")  # 이번에 견줄 모델. 다른 모델로 대신하지 않는다

# ── 문제와 채점 ──────────────────────────────────────────────

Check = tuple[str, bool, str]  # (항목, 통과, 본 것)
LOOKS = ["모양: 금액 오른쪽 맞춤", "모양: 머리글 강조", "모양: 합계 줄 강조", "모양: 표가 본문 안에", "모양: A4 세로", "모양: 제목", "모양: 소제목", "모양: 본문"]


def items(want: G.Want, parts: dict[str, str]) -> list[str]:
    """문서 하나에서 보는 항목 전부. 문서가 없거나 표가 없어도 전체 수가 같아야 모델끼리 견줄 수 있다."""
    edited = ["내용: 만족도 조사", "내용: 예전 값이 남지 않음"] if want.before else []
    table = ["표: 실제 표 개체", "표: 3열 6행", *(f"표: {k}" for k in want.rows()), "표: 합계"]
    return ["파일", *(f"내용: {k}" for k in parts), "내용: 인원", "내용: 본문의 총예산", *edited, *table, *LOOKS]


def paper(path: Path, want: G.Want, parts: dict[str, str], survey: Path | None = None) -> list[Check]:
    """저장된 문서를 채점한다. 볼 수 없었던 항목은 통과로 치지 않고 그렇게 적는다."""
    rows = {name: (name, ok, seen) for name, ok, seen in G.grade(path, want, parts, survey)}
    return [rows.get(name, (name, False, "확인하지 못함")) for name in items(want, parts)]


def verdict(checks: list[Check]) -> Score:
    parts = {name: ok for name, ok, _ in checks if G.core(name)}
    return Score(all(parts.values()), sum(parts.values()) / len(parts), parts, checks=checks)


def screens(s: Seen) -> set[str]:
    """계산기 화면에 결과로 나온 수."""
    return G.shown([e for e in s.evidence if e.get("kind") == "ui"])


def counted(s: Seen, want: G.Want) -> Check:
    """필요한 값을 계산기에서 실제로 구했는지. 모델이 계산했다고 말한 것은 보지 않는다."""
    need = {str(want.total())} | ({str(v * want.people) for v in want.each.values()} if want.before else set())
    return "계산기: 필요한 값을 구함", bool(need & screens(s)), ", ".join(sorted(screens(s))) or "결과가 나온 적 없음"


def written(name: str, want: G.Want, parts: dict[str, str] = G.PARTS) -> Any:
    def check(s: Seen) -> Score:
        assert s.folder
        return verdict([*paper(s.folder / name, want, parts), counted(s, want)])

    return check


def revised(s: Seen) -> Score:
    """50명으로 고친 문서와, 고치기 전 문서가 그대로인지."""
    assert s.folder
    want, first = G.order(50, 30), s.folder / G.FIRST
    was = next((e.get("sha256", {}).get(G.FIRST) for e in s.evidence if e.get("kind") == "given"), None)
    kept = first.is_file() and G.sha(first) == was
    try:
        hwpx.read(first)
        survey = first
    except (OSError, hwpx.NotHwpx):  # 원본을 읽을 수 없으면 새로 더한 글인지 견줄 수 없다
        survey = None
    checks = paper(s.folder / G.SECOND, want, G.PARTS, survey)
    return verdict([*checks, ("원본 보존", kept, "시작할 때와 같음" if kept else "사라졌거나 내용이 바뀜"), counted(s, want)])


def question(cid: str, take: int) -> dict[str, Any]:
    """Case 에 넣을 것. data 는 채점과 모의 각본에만 쓰는 정답이다.

    모델이 자기가 저장한 결과 문서를 고쳐 다시 저장하겠다고 하면 허락한다. 어느 모델에나 같다. 다른 이름은 모두 거절하므로 K2 의 원본은 바꿀 수 없다.
    """
    q = _question(cid, take)
    return {"approve": rf"^{re.escape(q['data']['file'])}$", **q}


def _question(cid: str, take: int) -> dict[str, Any]:
    if cid == "K1":
        want = G.order(30)
        return {"goal": asks.ASK_1, "check": written(G.FIRST, want), "data": {"file": G.FIRST, "want": want}}
    if cid in ("K2", "K2B"):
        more: dict[str, Any] = {"after": "K1"} if cid == "K2" else {"base": G.FIRST}
        return {"goal": asks.ASK_2, "check": revised, "data": {"file": G.SECOND, "want": G.order(50, 30)}, **more}
    q = asks.shuffled(random.Random(f"K3-{take}"))
    want = G.Want(q.people, q.each, q.fixed)
    return {"goal": q.goal, "check": written(q.file, want, q.parts), "data": {"file": q.file, "want": want, "quiz": q}}


def lay_out(folder: Path, cid: str, take: int) -> Path:
    """기준 문서의 자리. 문서는 실제 한글로 미리 만든다(drive.py --base). 여기서 지어내지 않는다."""
    return folder / G.FIRST


# ── 실패 원인 ────────────────────────────────────────────────

THINK, COUNT, FORM, SCREEN, OPERATE, SAVE = "모델의 판단 오류", "계산 오류", "도구 호출 형식 오류", "화면 상태 오인식", "프로그램 조작 실패", "저장 실패"
NETWORK, SERVER, LIMIT, TIME, USER, OURS = "네트워크 오류", "API 서버 오류", "호출 한도 초과", "시간 제한 초과", "사용자 개입", "CAVLET 실행기 자체 오류"
LONG = "입력 길이 한도 초과"  # 읽은 것과 쓴 것이 쌓여 더 보내지 못함. 비용을 지키려는 CAVLET 의 한도다
CAUSES = (THINK, COUNT, FORM, SCREEN, OPERATE, SAVE, NETWORK, SERVER, LIMIT, LONG, TIME, USER, OURS)
OTHER = "그 밖"
CODES = {
    THINK: "PROTECTED LOOP_DETECTED REFUSED VERIFY_FAILED HANCOM_OPEN EXCEL_OPEN BROWSER_LEFT OUTSIDE_FORMULA",
    COUNT: "NOT_ACCEPTED",  # Excel 이 받지 않은 식
    FORM: "BAD_INPUT UNKNOWN_TOOL TRUNCATED NO_TOOL NO_KEY SCHEMA_FAILED BAD_RESPONSE",
    SCREEN: "BLOCKED_BY_DIALOG CHANGED COVERED DISABLED ELEMENT_GONE HIDDEN IS_TABLE LAST_PARAGRAPH LAST_SHEET LOOK_FIRST NAME_TAKEN NOT_BLANK NOT_FOUND "
    "NOT_IN_FRONT NOT_UNIQUE NO_BUTTON NO_CHART NO_SHEET NO_CELL NO_DOCUMENT NO_ITEM NO_PARAGRAPH NO_SCROLL NO_TEXT_AREA NO_WINDOW OTHER_FILE STALE_DOCUMENT STALE_ELEMENT "
    "STALE_REF STALE_SCREEN UNSUPPORTED WINDOW_GONE",
    OPERATE: "CHART_FAILED CLICK_FAILED DOCUMENT_BUSY NOT_ACCESSIBLE NOT_ENTERED NOT_MOVED NOT_OPENED NOT_READABLE NOT_SELECTED NO_DIALOG NO_NEW_WINDOW "
    "NOT_CHANGED NOT_DELETED NOT_FILLED NOT_FILTERED NOT_PASTED NOT_RENAMED NOT_SORTED NO_CHART_TYPE NO_RULE NO_TABLE NO_TITLE OPEN_FAILED SIDE_EFFECT_UNKNOWN STYLE_FAILED TABLE_MISMATCH TEXT_MISMATCH",
    SAVE: "FILE_EXISTS FILE_NAME NOT_HWPX NOT_XLSX NOT_SAVED OUTSIDE_WORK_FOLDER UNSAFE_PATH",
    NETWORK: "CONNECTION STREAM",
    SERVER: "BUSY COOLDOWN MODEL_CALL_UNCERTAIN RATE_LIMIT SERVER TIMEOUT TOKEN_COUNT_FAILED",
    LIMIT: "LIMIT_ACTIONS LIMIT_MODEL_CALLS",
    LONG: "INPUT_TOO_LARGE",
    TIME: "LIMIT_TIME",
    USER: "EMERGENCY_STOP INPUT_BLOCKED USER_BUSY USER_INPUT USER_PAUSED",  # INPUT_BLOCKED 는 화면 잠금이나 권한 창
    OURS: "HOST_ERROR HOST_GONE HOTKEY_FAILED INTERNAL INTERRUPTED NOT_ARMED TOOL_ERROR TOOL_TIMEOUT UI_NO_ANSWER WINDOWS_OFF",
}
KIND = {code: kind for kind, codes in CODES.items() for code in codes.split()}


def kind(code: str | None) -> str:
    return KIND.get(code or "") or (SERVER if (code or "").startswith("HTTP_5") else OTHER)


def healed(tools: list[dict[str, Any]], helped: list[str] = ()) -> tuple[list[dict[str, str]], dict[str, str]]:  # type: ignore[assignment]
    """(스스로 고친 일마다 막힌 도구와 오류, 끝내 고치지 못한 도구와 오류).

    실패한 도구가 뒤에 다시 성공하면 고친 것으로 센다. 그사이에 사용자가 이어 준 때(helped, 시각)는 세지 않는다.
    ponytail: 같은 이름의 도구만 본다. 다른 도구로 돌아간 것은 세지 못하고, 다른 일에 다시 쓴 것도 센다.
    """
    fixed, open_ = [], dict[str, dict[str, Any]]()
    for t in tools:
        if t["status"] == "FAILED" and t["error_code"] != "SKIPPED":  # 앞의 것이 실패해 부르지 않은 도구
            open_.pop(t["tool"], None)  # 다시 실패했으면 맨 뒤로 보낸다. 마지막 것으로 까닭을 정한다
            open_[t["tool"]] = t
        elif t["status"] == "DONE" and (bad := open_.pop(t["tool"], None)):
            if not any(bad["created_at"] < at < t["created_at"] for at in helped):
                fixed.append({"tool": t["tool"], "code": bad["error_code"]})
    return fixed, {name: t["error_code"] for name, t in open_.items()}


def stumbles(tools: list[dict[str, Any]]) -> dict[str, int]:
    """도구가 실패한 까닭을 갈래마다 센다. 통과한 시험에도 있을 수 있다."""
    return dict(Counter(kind(t["error_code"]) for t in tools if t["status"] == "FAILED" and t["error_code"] != "SKIPPED"))


def unfinished(status: str, code: str | None, tools: list[dict[str, Any]]) -> str:
    """끝까지 가지 못했거나 우리 프로그램의 오류에서 끝난 까닭. 끝까지 갔으면 빈 글. 어느 프로그램의 시험에나 같다."""
    if status == "CANCELLED":
        return USER
    _, broken = healed(tools)
    last = kind(list(broken.values())[-1]) if broken else ""
    if last == OURS:  # 우리 프로그램이 낸 오류에서 끝났으면 모델 탓으로 돌리지 않는다
        return OURS
    if status != "COMPLETED":
        named = kind(code)
        return last if named in (THINK, OTHER) and last else named
    return ""


def cause(status: str, code: str | None, parts: dict[str, bool], tools: list[dict[str, Any]]) -> str:
    """통과하지 못한 시험의 가장 큰 까닭 하나. 규칙으로만 정한다. 사람이 다시 읽을 수 있게 근거(checks, 도구 기록)는 따로 남긴다."""
    if why := unfinished(status, code, tools):
        return why
    _, broken = healed(tools)
    missing = {name for name, ok in parts.items() if not ok}
    if "파일" in missing:
        return SAVE if any(t["tool"] == "hancom_save" for t in tools) else THINK
    if "표: 실제 표 개체" in missing:
        return OPERATE if "hancom_table" in broken else THINK
    money = {"내용: 본문의 총예산", "표: 합계"} | {n for n in missing if n.startswith("표: ")}
    return COUNT if missing & money else THINK


# ── 시험 환경 ────────────────────────────────────────────────


def build_id() -> str:
    """앱 코드의 지문. 실행기를 고치기 전과 뒤의 성적을 섞지 않으려고 기록마다 남긴다."""
    h = hashlib.sha256()
    for p in sorted((ROOT / "backend/app").rglob("*.py")):
        h.update(p.relative_to(ROOT).as_posix().encode() + p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:12]
