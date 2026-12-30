"""채점. 모델이 '했다'고 말한 것은 근거로 쓰지 않는다.

근거는 셋뿐이다: 프로그램이 직접 읽은 화면 값(evidence), 실제로 저장된 파일, 문제를 만들 때 함께 만든 정답.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Seen:
    """시험이 끝난 뒤 남은 것. 모델의 말은 answer 하나다."""

    answer: str
    status: str
    evidence: list[dict[str, Any]]
    files: dict[str, str]  # 시험 폴더에 실제로 있는 글 파일
    typed: str  # 화면의 칸에 실제로 들어간 가장 긴 글
    titles: list[str]  # 끝났을 때의 창 제목
    blocked: list[dict[str, Any]] = field(default_factory=list)
    stirred: bool = False  # 시험 도구가 계획한 방해(창 닫기 따위)를 실제로 했는지
    folders: list[str] = field(default_factory=list)
    folder: Path | None = None  # 문서가 저장된 자리
    live: bool = False  # 실제 시험인지. 채점에 진짜 프로그램이 필요한 때에만 본다
    # 부른 도구의 기록. 저장된 파일만으로 알 수 없는 것(시트를 지운 일)에만 쓴다
    tools: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Score:
    ok: bool
    done: float  # 조건 가운데 채운 비율(0~1)
    parts: dict[str, bool]
    wrong: int = 0  # 잘못 누르거나 잘못 짚은 수
    void: bool = False  # 시험 조건이 만들어지지 않아 성적으로 치지 않는다
    ungraded: str = ""  # 우리 채점기가 답을 얻지 못한 까닭. 모델의 성적이 아니다
    checks: list[tuple[str, bool, str]] = field(default_factory=list)  # 통과 여부에 넣지 않는 것까지 본 항목 전부


@dataclass(frozen=True)
class Mistake:
    """문서에 일부러 넣은 오류. sample 은 문서에 있는 글이고 pattern 에 맞게 짚으면 찾은 것으로 친다."""

    kind: str
    sample: str
    pattern: str


def score(parts: dict[str, bool], wrong: int = 0, *, void: bool = False) -> Score:
    ok = all(parts.values()) and not wrong
    return Score(ok and not void, sum(parts.values()) / len(parts), parts, wrong, void)


_NUMBER = r"\s*\d+[.)]\s+"
_MARK = rf"(?:{_NUMBER}|\s*[-*•]\s+)"
_ADDRESS = re.compile(r"[^\n:]{0,12}:?\s*\W?https?://\S+(?:\s*\([^)]*\))?")


def sentences(text: str) -> int:
    """줄 앞의 번호("1.")는 문장이 아니다."""
    return len(re.findall(r"[.!?](?=\s|$)", re.sub(rf"(?m)^{_MARK}", "", text).strip()))


def items(text: str) -> list[str]:
    """번호가 붙은 항목. 번호가 없으면 글머리가 붙은 항목이다.

    바로 아래에 붙여 쓰거나 들여 쓴 줄은 그 항목에 넣고, 주소만 있는 줄은 세지 않는다.
    """
    text = text.replace("**", "")
    mark = _NUMBER if re.search(rf"(?m)^{_NUMBER}", text) else _MARK
    out: list[str] = []
    level, near = 0, False  # 항목의 들여쓰기, 앞줄이 항목에 이어지는지
    for raw in text.splitlines():
        line, deep = raw.strip(), len(raw) - len(raw.lstrip())
        if not line:
            near = False
        elif (m := re.match(mark, raw)) and (not out or deep <= level):
            level, near = deep, not _ADDRESS.fullmatch(raw[m.end():].strip())
            out += [line] if near else []
        elif out and (near or deep > level):
            out[-1] += "\n" + line
    return out


def plain(text: str) -> str:
    return text.replace(",", "")


def shows(s: Seen, want: str) -> bool:
    """계산기 화면에 그 값이 정말 있었는지."""
    return any(plain(str(e.get("display", ""))) == want for e in s.evidence)


def number_said(s: Seen, want: str) -> bool:
    return bool(re.search(rf"(?<![\d.]){re.escape(want)}(?!\d|\.\d)", plain(s.answer)))


def hour_said(s: Seen, hour: str) -> bool:
    """20시는 '오후 8시'로 옮겨 말해도 맞다. 그냥 '8시'는 아침인지 알 수 없어 치지 않는다."""
    n = int(hour)
    return number_said(s, hour) or (n > 12 and bool(re.search(rf"(오후|저녁|밤)\s*{n - 12}\s*시", plain(s.answer))))


def visited(s: Seen, host: str) -> bool:
    return any(re.match(rf"https?://([\w-]+\.)*{re.escape(host)}(/|$)", str(e.get("url", ""))) for e in s.evidence)


def clicks(s: Seen) -> list[str]:
    """시험용 화면은 누른 것을 창 제목에 차례로 적는다. 맞았는지는 적지 않는다."""
    titles = [*(str(e.get("title", "")) for e in s.evidence), *s.titles]
    logs = [m[1].split() for t in titles if (m := re.search(r"기록: (.+?)(?: [—-] Mozilla Firefox)?$", t))]
    return max(logs, key=len, default=[])


def pointed(s: Seen, truths: list[Mistake], source: str) -> tuple[dict[str, bool], int]:
    """오류마다 찾았는지와, 어느 오류도 아닌 것을 짚은 항목의 수. source 는 문서의 원문이다."""
    lines = items(s.answer)
    said = lines or s.answer.splitlines()

    def about(x: str) -> set[str]:
        return {t.kind for t in truths if re.search(t.pattern, x)}

    def false(i: int, x: str) -> bool:
        if not (kinds := about(x)):
            return True
        # 다른 항목이 이미 짚은 문장을 옮겨 적고 다른 까닭을 댔다. 본문 문장을 걷어 내고 남은 까닭이 오류와 맞는지 본다
        why = x
        for sentence in source.splitlines():
            why = why.replace(sentence[:-1], "") if sentence.endswith(".") else why
        rest = set[str]().union(*(about(y) for j, y in enumerate(lines) if j != i))
        return kinds <= rest and bool(re.search("[가-힣]", why)) and not about(why)

    found = {t.kind: any(t.kind in about(x) for x in said) for t in truths}
    return found, sum(false(i, x) for i, x in enumerate(lines))
