# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""저장된 한글 문서를 채점한다. 읽기만 한다. 사용법: grade.py 원본.hwpx [수정본.hwpx]

정답은 여기에만 있다. 모델의 안내문, 도구 설명, 화면 정보에는 넣지 않는다(backend/tests/test_hancom_film.py 가 확인한다).
"""

import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
from app.tools import hwpx  # noqa: E402

FIRST, SECOND = "AI교육_행사기획안.hwpx", "AI교육_행사기획안_수정본.hwpx"
PARTS = {
    "목적": r"목적",
    "대상": r"대상",
    "교육 내용": r"내용|프로그램|커리큘럼",
    "예산": r"예산",
    "기대 효과": r"기대",
}
SURVEY = r"만족도"


@dataclass
class Want:
    people: int
    each: dict[str, int]  # 한 사람마다
    fixed: dict[str, int]  # 한 번
    before: int = 0  # 고치기 전의 인원

    def rows(self, people: int = 0) -> dict[str, int]:
        return {**self.fixed, **{k: v * (people or self.people) for k, v in self.each.items()}}

    def total(self, people: int = 0) -> int:
        return sum(self.rows(people).values())


def order(people: int, before: int = 0) -> Want:
    return Want(people, {"교재": 5_000, "다과": 3_000}, {"강사": 300_000, "대관": 150_000}, before)


def numbers(text: str) -> set[int]:
    """글에 있는 금액과 수. 30만원처럼 적은 것도 센다."""
    out = {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", text) if n.strip(",")}
    return out | {int(float(n.replace(",", "")) * 10_000) for n in re.findall(r"(\d[\d,.]*)\s*만", text)}


def money_table(d: hwpx.Document, want: Want) -> hwpx.Table | None:
    """예산 표. 항목 이름이 가장 많이 든 표다."""
    score = lambda t: sum(any(k in c.text for c in t.cells.values()) for k in want.rows())  # noqa: E731
    best = max(d.tables, key=score, default=None)
    return best if best and score(best) else None


def grade(
    path: Path, want: Want, parts: dict[str, str] = PARTS, survey: Path | None = None
) -> list[tuple[str, bool, str]]:
    """(이름, 통과, 본 것). survey 는 고치기 전의 문서로, 거기 없던 만족도 조사 글이 더해졌는지 본다. 내용은 꼭 맞아야 하고, 모양은 업무 문서로 쓸 만한지 본다."""
    out: list[tuple[str, bool, str]] = []

    def check(name: str, ok: object, seen: object) -> None:
        out.append((name, bool(ok), str(seen)))

    try:
        d = hwpx.read(path)
    except (OSError, hwpx.NotHwpx) as e:
        return [("파일", False, str(e))]
    check("파일", True, f"{path.name}, {path.stat().st_size:,}바이트")
    said = [p for p in d.paragraphs if p.text.strip()]
    body = "\n".join(p.text for p in said)
    for name, pattern in parts.items():
        check(f"내용: {name}", re.search(pattern, body), "있음" if re.search(pattern, body) else "없음")
    check("내용: 인원", f"{want.people}명" in d.text.replace(" ", ""), f"{want.people}명")
    if survey:
        before = {p.text for p in hwpx.read(survey).paragraphs}
        about = [p.text for p in said if re.search(SURVEY, p.text) and p.text not in before]
        check("내용: 만족도 조사", about and sum(map(len, about)) > 10, " / ".join(about)[:80])

    t = money_table(d, want)
    check("표: 실제 표 개체", t, f"표 {len(d.tables)}개")
    if t:
        check("표: 3열 6행", (t.columns, t.rows) == (3, 6), f"{t.columns}열 {t.rows}행")
        for item, won in want.rows().items():
            row = next((r for r in t.grid() if any(item in c for c in r)), [])
            check(f"표: {item}", won in numbers(" ".join(row)), " | ".join(row) or "줄이 없음")
        last = " ".join(t.grid()[-1])
        check("표: 합계", want.total() in numbers(last), last)
        money = [
            next((c for c in reversed(range(t.columns)) if numbers(t.cells[r, c].text)), None)
            for r in range(1, t.rows)
            if (r, 0) in t.cells
        ]
        cells = [t.cells[r + 1, c].paragraphs[0] for r, c in enumerate(money) if c is not None]
        check("모양: 금액 오른쪽 맞춤", cells and all(p.align == "right" for p in cells), {p.align for p in cells})
        head = [t.cells[0, c].paragraphs[0] for c in range(t.columns) if (0, c) in t.cells]
        check("모양: 머리글 강조", all(p.bold for p in head), [p.bold for p in head])
        check("모양: 합계 줄 강조", t.cells[t.rows - 1, 0].paragraphs[0].bold, t.cells[t.rows - 1, 0].text)
        check("모양: 표가 본문 안에", t.width_mm <= d.text_width_mm + 1, f"표 {t.width_mm}mm, 본문 {d.text_width_mm}mm")
    totals = [n for n in numbers(body) if n > 0 and n in (want.total(), want.total(want.before) if want.before else 0)]
    check(
        "내용: 본문의 총예산",
        want.total() in totals or not re.search(r"총\s*(예산|액|비용)[^\n]*\d", body),
        totals or "본문에 금액 없음",
    )
    if want.before:
        stale = {f"{want.before}명"} & set(re.findall(r"\d+명", d.text.replace(" ", "")))
        old = {n for k, n in want.rows(want.before).items() if n != want.rows()[k]} | {want.total(want.before)}
        left = old & numbers(d.text) - set(want.rows().values()) - set(want.fixed.values())
        check("내용: 예전 값이 남지 않음", not stale and not left, sorted(stale) + sorted(left) or "없음")

    check("모양: A4 세로", (d.width_mm, d.height_mm) == (210, 297), f"{d.width_mm}x{d.height_mm}mm")
    if said:
        big = said[0]
        check(
            "모양: 제목",
            18 <= big.size <= 22 and big.bold and big.align == "center",
            f"{big.text[:30]} {big.size}pt 굵게 {big.bold} {big.align}",
        )
        heads = [p for p in said[1:] if p.bold and p.size > 11]
        check(
            "모양: 소제목",
            heads and all(13 <= p.size <= 15 for p in heads),
            f"{len(heads)}개 {sorted({p.size for p in heads})}pt",
        )
        plain = [p for p in said[1:] if p not in heads]
        check(
            "모양: 본문",
            plain and all(10 <= p.size <= 11 for p in plain),
            f"{len(plain)}개 {sorted({p.size for p in plain})}pt",
        )
    return out


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def show(rows: list[tuple[str, bool, str]]) -> str:
    return "\n".join(f"  {'통과' if ok else '실패'}  {name}: {seen}" for name, ok, seen in rows)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for i, name in enumerate(sys.argv[1:3]):
        print(
            f"{name}\n{show(grade(Path(name), order(50, 30) if i else order(30), survey=Path(sys.argv[1]) if i else None))}"
        )
