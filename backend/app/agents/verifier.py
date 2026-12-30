"""완료 판정. 모델이 끝났다고 말한 것이 아니라 남은 증거로 판단한다."""

import re
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from urllib.parse import unquote, urlsplit

from app.tools.files import ALLOWED_EXT

_URL = re.compile(r"https?://[^\s<>()\[\]\"'`|,]+")
_EXT = "|".join(e[1:] for e in sorted(ALLOWED_EXT, key=len, reverse=True))
_FILE = re.compile(rf"([^\s/\\:*?\"'`<>|()\[\]‘’“”「」,]+\.(?:{_EXT}))(?![A-Za-z0-9./])", re.I)
# 빈칸이 든 이름은 따옴표로 묶였을 때만 어디부터가 이름인지 알 수 있다.
_QUOTED = re.compile(rf"[\"'‘“「]([^\s\"'‘’“”「」][^/\\:*?\"'`<>|‘’“”「」\n]{{0,80}}\.(?:{_EXT}))[\"'’”」]", re.I)
_NUMBER = re.compile(r"[-−]?\d[\d,]*(?:\.\d+)?")
_POWER = re.compile(r"([-−]?\d[\d,]*(?:\.\d+)?)\s*[×x*]\s*10(?:\^([-−]?\d+)|([⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+))")  # 1.5×10¹⁵
_SMALL = str.maketrans("⁻⁰¹²³⁴⁵⁶⁷⁸⁹−", "-0123456789-")
# ponytail: 무엇을 해야 했는지는 목표의 낱말로 어림한다. 그래서 저장 안 한 글과 계산 값은 낱말과 상관없이 본다.
_NO_SAVE = re.compile(r"(파일로\s*)?저장(은|을|도)?\s*(하지|안|않)\s*(말|마|고|은)?")
_SAVES = re.compile(r"저장(?!된|한 |돼|되어|했|해\s?(둔|놓|놨))|문서로|파일로")
_MAKES_FILE = re.compile(rf"{_SAVES.pattern}|작성(?!된|한 |돼|되어|했|해\s?(둔|놓|놨))|문서를? 만들")
_EDITS = re.compile(
    r"수정|고쳐|고치|바꿔|바꾸|추가|덧붙|업데이트|갱신|변경|입력|넣어|빼\s?줘|지워|지우|삭제|없애|옮겨|복사"
    r"|에(다|다가)?\s.{0,40}?(적어|써|쓰고|적고)"
)
_DOCUMENT = re.compile(r"파일|문서|메모|편집기|목록|노트")
_FOLDER = re.compile(r"폴더(를|을|도)?\s*(하나\s*|새로\s*)*만들")
_SITE = re.compile(r"브라우저|홈페이지|웹\s?사이트|웹\s?페이지|접속")
_NO_TABLE = re.compile(r"표(는|를|도)?\s*(없이|빼고|말고|넣지|만들지)")
_TABLE = re.compile(
    r"((?<![가-힣])|(?<=예산)|(?<=일정)|(?<=비교)|(?<=시간)|(?<=계획)|(?<=정리)|(?<=요약)|(?<=가격)|(?<=비용))"
    r"표(?=$|[^가-힣]|[를로가는도에와의])"
)
_NO_CHART = re.compile(
    r"((차트|그래프)(나|와|랑|,)?\s*)+(는|은|를|을|도)?\s*(없이|빼|말고|넣지|만들지|그리지|추가하지|필요\s?없|필요하지)"
)
_CHART = re.compile(r"차트|그래프")
_CALCULATES = re.compile(r"계산(?!기)|더하|더한|빼|뺀|곱|나누|나눈|합계|합산")


def _key(url: str) -> str:
    p = urlsplit(url.rstrip(".。,;:!?*"))
    return f"{(p.hostname or '').removeprefix('www.')}{unquote(p.path).rstrip('/')}".lower()


def wanted_files(goal: str, known: Iterable[str] = ()) -> list[str]:
    """목표에 적힌 파일 이름. 주소 안에 있는 것은 뺀다. known 은 실제로 있는 파일 이름이다."""
    text = _URL.sub(" ", goal)
    found = [*_QUOTED.findall(text), *_FILE.findall(_QUOTED.sub(" ", text))]

    def full(f: str) -> str:  # 따옴표 없이 적은 "독서모임 안내.txt" 는 실제 파일 이름과 맞춰 본다
        return next((n for n in known if n.lower().endswith(f" {f}".lower()) and n.lower() in text.lower()), f)

    return list(dict.fromkeys(map(full, found)))


def wants_table(goal: str) -> bool:
    """표를 만들거나 고쳐 달라는 말이 있는지. 발표, 목표, 표현 같은 낱말은 표가 아니다."""
    return bool(_TABLE.search(_NO_TABLE.sub(" ", goal)))


def wants_chart(goal: str) -> bool:
    return bool(_CHART.search(_NO_CHART.sub(" ", goal)))


def _decimal(text: str) -> Decimal:
    return Decimal(text.replace(",", "").replace("−", "-"))


def _numbers(text: str) -> list[Decimal]:
    powers = [_decimal(n).scaleb(int((a or b).translate(_SMALL))) for n, a, b in _POWER.findall(text)]
    return [*powers, *map(_decimal, _NUMBER.findall(_POWER.sub(" ", text)))]


def _result_shown(display: str) -> bool:
    """계산기 화면이 식이 아니라 결과인지."""
    return bool(_NUMBER.fullmatch(display) or ("^" not in display and _POWER.fullmatch(display)))


def _says(answer: str, shown: Decimal) -> bool:
    """답에 계산기 화면의 값이 있는지. 반올림해 적었으면 답에 적은 자리까지 반올림해 비교한다."""
    for n in _numbers(answer):
        if n == shown:
            return True
        places = max(0, -int(n.as_tuple().exponent))
        if 1 <= abs(shown) < 10**15 or 0 < places:
            if places <= 12 and n == shown.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP):
                return True
    return False


def _verify_desktop(
    goal: str, answer: str, evidence: list[dict[str, Any]], made: list[str], empty: list[str]
) -> list[tuple[str, bool, str]]:
    """가상 데스크톱의 점검. 모델의 말이 아니라 도구가 읽은 창과 꺼낸 파일로 본다. 글과 그림 두 방식이 같다."""
    out = []
    seen = [e for e in evidence if e.get("kind") == "ui"]
    last = f"마지막으로 확인한 창: {seen[-1]['title']}" if seen else "프로그램 화면을 한 번도 읽지 않았습니다."
    out.append(("화면 확인", bool(seen), last))

    shown = [e["display"] for e in seen if _result_shown(e.get("display", ""))]
    if shown:
        ok = _says(answer, _numbers(shown[-1])[0])
        out.append(("계산 결과", ok, f"계산기 화면의 값 {shown[-1]}: 답에 {'있습니다.' if ok else '없습니다.'}"))
    elif "계산기" in goal and _CALCULATES.search(goal):
        out.append(("계산 결과", False, "계산기에 결과가 나온 적이 없습니다."))

    # 점검은 두 번 할 수 있다. 첫 점검 뒤에 저장했을 수 있으니 마지막에 본 것만 쓴다.
    final = [e for e in evidence if e.get("kind") == "ui_final"][-1]
    given = {n for e in evidence if e.get("kind") == "given" for n in e["names"]}
    gone = given - set(final.get("left", given))
    asked = _NO_SAVE.sub(" ", goal)
    named = wanted_files(asked, [*made, *given])
    new = [f for f in named if f.lower() not in {g.lower() for g in given}]
    edits = _EDITS.search(asked) and (named or _DOCUMENT.search(asked))
    no_save = asked != goal and not _SAVES.search(asked)  # 저장하지 말라고 한 일. "작성해 줘"는 저장하라는 말이 아니다
    here = final.get("environment") == "windows"  # 가상 데스크톱은 사라지지만 이 PC 의 창은 남는다
    to_file = not here or bool(named) or bool(re.search(r"저장|파일", asked))
    if here and not to_file and not no_save and (edits or _MAKES_FILE.search(asked)):
        n = final["written"]
        out.append(("만든 문서", n > 0, f"창에 글 {n:,}자가 있습니다." if n else "창에 쓴 글이 없습니다."))
    elif not no_save and (new or edits or _MAKES_FILE.search(asked)):
        # 이름이 예전에 만든 파일뿐이면 그 파일이 이번에 실제로 바뀌어야 한다. 예전 것이 있다고 끝난 것이 아니다.
        touched = {f.lower() for f in [*made, *(gone if edits else ())]}
        if here:  # 이미 있던 이름은 덮어쓰지 않고 ‘소개 (2).txt’ 처럼 저장한다
            touched |= {f.lower() for f in named for m in made if m.lower().startswith(f.rpartition(".")[0].lower())}
        ok = bool(made) if new else bool({f.lower() for f in named} & touched if named else touched)
        facts = [f"저장된 파일: {', '.join(made)}" if made else "저장된 파일이 없습니다"]
        facts += [f"지운 파일: {', '.join(sorted(gone))}"] if gone else []
        facts += [f"내용이 없는 빈 파일: {', '.join(empty)}"] if empty else []
        facts += [f"요청한 {', '.join(named)}은(는) 그대로입니다"] if named and not new and not ok else []
        out.append(("만든 문서", ok, ". ".join(facts)))
    if papers := [e for e in evidence if e.get("kind") == "file" and "document" in e]:
        # 저장된 파일을 따로 읽은 사실이다. 글자로 흉내 낸 표는 표가 아니다.
        last_paper = papers[-1]
        if last_paper["document"] is None:
            out.append(("한글 문서", False, f"{last_paper['name']}을(를) 한글 문서로 읽지 못했습니다."))
        elif wants_table(asked):
            tables = last_paper["document"]["tables"]
            shape = ", ".join(f"{t['rows']}줄 {t['columns']}칸" for t in tables)
            detail = f"{last_paper['name']}에 표 {len(tables)}개({shape})" if tables else "저장된 문서에 표가 없습니다."
            out.append(("문서의 표", bool(tables), detail))
    if books := [e for e in evidence if e.get("kind") == "file" and "workbook" in e]:
        book = books[-1]
        if book["workbook"] is None:
            out.append(("통합 문서", False, f"{book['name']}을(를) 통합 문서로 읽지 못했습니다."))
        elif wants_chart(asked):
            n = sum(s["charts"] for s in book["workbook"]["sheets"])
            detail = f"{book['name']}에 차트 {n}개" if n else "저장된 통합 문서에 차트가 없습니다."
            out.append(("문서의 차트", n > 0, detail))
    if here and _FOLDER.search(goal):
        folders = final["folders"]
        out.append(("만든 폴더", bool(folders), f"새 폴더: {', '.join(folders)}" if folders else "새 폴더가 없습니다."))
    if here and _SITE.search(goal):
        pages = [e["url"] for e in seen if e.get("url", "").startswith("http")]
        out.append(("열린 웹페이지", bool(pages), pages[-1] if pages else "브라우저에 열린 페이지가 없습니다."))
    if final["titles"] is None:
        out.append(("저장 안 한 창", False, "마지막 화면을 읽지 못해 저장하지 않은 글이 있는지 확인하지 못했습니다."))
    elif unsaved := [t for t in final["titles"] if t.startswith("*")]:
        if not no_save and to_file:
            out.append(("저장 안 한 창", False, f"저장하지 않은 문서가 열려 있습니다: {', '.join(unsaved)}"))
    return out


def verify(
    goal: str, capabilities: list[str], answer: str, evidence: list[dict[str, Any]], artifacts: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """점검 목록. 하나라도 ok 가 아니면 완료가 아니다."""
    checks = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    check("결과 정리", bool(answer.strip()), "결과 글이 있습니다." if answer.strip() else "결과 글이 비어 있습니다.")
    if "web" in capabilities:
        pages = {_key(u) for e in evidence if e.get("kind") == "page" for u in (e["url"], e.get("asked", e["url"]))}
        check(
            "웹페이지 확인", bool(pages), f"실제로 읽은 페이지 {len(pages)}곳" if pages else "읽은 페이지가 없습니다."
        )
        unseen = [u for u in dict.fromkeys(_URL.findall(answer)) if _key(u) not in pages]
        check(
            "근거 주소",
            not unseen,
            "답에 적힌 주소를 모두 직접 열어 보았습니다." if not unseen else f"열어 보지 않은 주소: {unseen[:3]}",
        )
    have = [a["name"] for a in artifacts if a["size"] > 0]
    if "gui" in capabilities:
        made = [a["name"] for a in artifacts if a["meta"].get("made_in") == "desktop" and a["size"] > 0]
        if any(e.get("kind") == "ui_final" for e in evidence):
            empty = [a["name"] for a in artifacts if a["meta"].get("made_in") == "desktop" and a["size"] == 0]
            for row in _verify_desktop(goal, answer, evidence, made, empty):
                check(*row)
            have += [n for e in evidence if e.get("kind") == "given" for n in e["names"]]
        else:
            check("화면 확인", False, "가상 데스크톱을 쓰지 않았거나 마지막 상태를 확인하지 못했습니다.")
    names, wanted = {n.lower() for n in have}, wanted_files(goal, have)
    if missing := [f for f in wanted if f.lower() not in names]:
        check("요청한 파일", False, f"없는 파일: {', '.join(missing)}")
    elif saved := [f for f in wanted if f.lower() in {a["name"].lower() for a in artifacts if a["size"] > 0}]:
        check("요청한 파일", True, f"요청한 이름으로 저장됨: {', '.join(saved)}")
    return checks


def report(title: str, goal: str, answer: str, evidence: list[dict[str, Any]], checks: list[dict[str, Any]]) -> str:
    """사람이 읽는 결과 문서. 근거표는 도구가 남긴 기록으로만 만든다."""
    out = [f"# {title}", "", "## 맡긴 일", "", goal, "", "## 결과", "", answer.strip(), ""]
    pages = {e["url"]: e for e in evidence if e.get("kind") == "page"}
    if pages:
        out += ["## 직접 확인한 페이지", "", "| 제목 | 주소 | 확인 시각(UTC) | 본문 SHA-256 |", "|---|---|---|---|"]
        for e in pages.values():
            title_cell = (e["title"] or "제목 없음").replace("|", "\\|")
            out.append(f"| {title_cell} | {e['url']} | {e['accessed_at'][:19]} | `{e['sha256'][:16]}…` |")
        out.append("")
    files = {e["name"]: e for e in evidence if e.get("kind") == "file"}
    if files:
        out += ["## 만든 파일", "", "| 이름 | 크기 | SHA-256 |", "|---|---|---|"]
        out += [f"| {e['name']} | {e['size']:,}바이트 | `{e['sha256'][:16]}…` |" for e in files.values()]
        out.append("")
    out += ["## 점검", ""] + [f"- {'통과' if c['ok'] else '실패'}: {c['name']} — {c['detail']}" for c in checks]
    return "\n".join(out) + "\n"
