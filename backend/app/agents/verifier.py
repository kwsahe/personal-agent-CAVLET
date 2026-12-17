"""완료 판정. 모델이 끝났다고 말한 것이 아니라 남은 증거로 판단한다."""

import re
from typing import Any
from urllib.parse import unquote, urlsplit

from app.tools.files import ALLOWED_EXT

_URL = re.compile(r"https?://[^\s<>()\[\]\"'`|,]+")
_EXT = "|".join(e[1:] for e in sorted(ALLOWED_EXT, key=len, reverse=True))
_FILE = re.compile(rf"([^\s/\\:*?\"'`<>|()\[\]‘’“”「」,]+\.(?:{_EXT}))(?![A-Za-z0-9./])", re.I)


def _key(url: str) -> str:
    p = urlsplit(url.rstrip(".。,;:!?"))
    return f"{(p.hostname or '').removeprefix('www.')}{unquote(p.path).rstrip('/')}".lower()


def wanted_files(goal: str) -> list[str]:
    """목표에 적힌 파일 이름. 주소 안에 있는 것은 뺀다."""
    return list(dict.fromkeys(_FILE.findall(_URL.sub(" ", goal))))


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
    if "gui" in capabilities:
        made = [a["name"] for a in artifacts if a["meta"].get("made_in") == "desktop" and a["size"] > 0]
        check("만든 문서", bool(made), f"저장된 파일: {', '.join(made)}" if made else "저장된 파일이 없습니다.")
    names = {a["name"].lower() for a in artifacts if a["size"] > 0}
    if missing := [f for f in wanted_files(goal) if f.lower() not in names]:
        check("요청한 파일", False, f"없는 파일: {', '.join(missing)}")
    elif wanted_files(goal):
        check("요청한 파일", True, f"요청한 이름으로 저장됨: {', '.join(wanted_files(goal))}")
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
