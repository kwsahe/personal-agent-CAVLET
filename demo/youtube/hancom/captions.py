# ruff: noqa: E501 (대본은 한 줄로 둔다)
"""완성된 영상의 시간에 맞춰 해설 대본, 자막(SRT), 타임라인을 만든다. 사용법: … captions.py [촬영 폴더]

문장은 장면에 들어가는 만큼만 넣는다. 결과를 말하는 문장은 채점과 호출 기록이 그렇다고 할 때만 쓴다.
목소리는 만들지 않는다. 사용자가 자기 목소리로 읽을 대본이다.
"""

import json
import sys
from pathlib import Path

import timeline as T

PACE = 6.2  # 1초에 읽는 글자 수(빈칸 제외). 천천히 또박또박 읽는 빠르기
REST = 0.35  # 문장 사이에 쉬는 시간(초)


def facts(folder: Path) -> dict[str, bool]:
    """말해도 되는 것들. 저장된 파일의 채점 결과와 실제 호출 기록에서 정한다."""
    T.use(folder)
    takes = {t.key: t for t in map(T.Take, T.stems(folder))}
    p = folder / "grade.json"
    marks = json.loads(p.read_text("utf-8")) if p.exists() else {}
    good = lambda k, *names: bool(marks.get(k)) and all(ok for n, ok, _ in marks[k] if n.startswith(names))  # noqa: E731
    calls = [c for t in takes.values() for c in t.log["calls"]]
    return {
        "free": bool(calls)
        and {c["provider"] for c in calls} == {"exaone"}
        and not sum(c["actual_micro"] or 0 for c in calls),
        "total": good("원본", "표: 합계", "표: 실제"),
        "changed": good("수정본", "표: 합계", "내용: 예전", "내용: 인원"),
        "kept": good("원본 보존", "첫"),
        "survey": good("수정본", "내용: 만족도"),
        "edited": "K2" in takes,
    }


def script(kind: str, ok: dict[str, bool]) -> dict[str, list[str]]:
    """장면마다 할 말. 앞의 문장일수록 중요하다."""
    if kind == "Shorts":
        return {
            "hook": ["지금 한글에서 표를 채우는 건 사람이 아닙니다."],
            "intro": ["LG에서 만든 국산 AI, 엑사원입니다."],
            "K1.ask": ["교육 비용을 알려 주고 기획안을 부탁했습니다."],
            "K1.calc": ["먼저 계산기로 예산을 계산합니다."],
            "K1.open": ["이번엔 한글을 엽니다."],
            "K1.write": ["제목을 크게 쓰고, 행사 목적과 교육 내용까지 우리말로 직접 씁니다."],
            "K1.table": ["진짜 표를 만들어서 계산한 금액을 한 칸씩 채웁니다."],
            "K1.save": ["그리고 한글 파일로 저장합니다."],
            "K2.edit": ["인원이 쉰 명으로 바뀌었다고 하니, 표의 금액도 고칩니다."] if ok["changed"] else [],
            "compare": ["69만 원이 85만 원으로 바뀌었습니다."] if ok["total"] and ok["changed"] else [],
            "result": ["이번 실험에 든 엑사원 API 비용은 0원이었습니다."] if ok["free"] else [],
        }
    if kind == "Portfolio":
        return {}
    return {
        "hook": ["지금 한글에서 표를 채우고 있는 건 사람이 아닙니다.", "LG에서 만든 국산 AI입니다."],
        "intro": ["생각은 LG의 엑사원이 하고, 마우스와 키보드는 제가 만든 비서 캐블릿이 움직입니다."],
        "K1.ask": [
            "다음 달에 서른 명이 듣는 AI 교육을 연다고 하고, 비용 네 가지를 알려 줬습니다.",
            "계산은 계산기로, 문서는 한글로 만들어 달라고 했습니다.",
        ],
        "K1.calc": ["먼저 윈도우 계산기를 켜고 총예산을 구합니다.", "엑사원이 적은 식대로 단추를 하나씩 누릅니다."],
        "K1.open": ["이제 한글을 엽니다."],
        "K1.write": [
            "제목은 크게, 가운데로 맞춥니다.",
            "문장은 미리 써 둔 것이 아닙니다. 엑사원이 그 자리에서 지은 글입니다.",
            "행사 목적과 교육 대상, 교육 내용을 차례로 적습니다.",
            "기다리는 시간이 길어서 빠르게 돌렸고, 화면 오른쪽 위에 몇 배속인지 적어 두었습니다.",
        ],
        "K1.table": [
            "이번 실험에서 제일 궁금했던 장면입니다.",
            "빈칸으로 흉내 낸 표가 아니라 한글의 진짜 표를 만듭니다.",
            "항목과 계산 근거, 금액을 한 칸씩 채웁니다.",
            *(["서른 명이면 총예산은 69만 원, 저장된 파일에서도 그대로 확인했습니다."] if ok["total"] else []),
        ],
        "K1.save": ["다 쓴 문서를 한글 파일로 저장합니다.", "폴더 목록은 개인 정보라 가렸습니다."],
        "K1.done": ["첫 번째 문서가 끝났습니다."],
        "K2.ask": ["이번에는 인원이 쉰 명으로 바뀌었다고 말했습니다.", "만족도 조사 계획도 더해 달라고 했습니다."],
        "K2.calc": ["사람 수에 따라 달라지는 교재비와 다과비를 다시 계산합니다."],
        "K2.open": ["아까 저장한 파일을 다시 엽니다."],
        "K2.edit": [
            "새로 쓰지 않고, 바뀐 곳만 찾아서 고칩니다.",
            *(["총예산은 85만 원이 됐고, 예전 금액은 남지 않았습니다."] if ok["changed"] else []),
        ],
        "K2.write": ["마지막에 만족도 조사 계획을 덧붙입니다."] if ok["survey"] else [],
        "K2.save": ["새 이름으로 저장해서 원래 파일은 그대로 남았습니다."] if ok["kept"] else ["새 이름으로 저장합니다."],
        "K4.open": ["저장된 수정본을 다시 열어 봅니다."],
        "K4.done": ["제대로 저장된 것을 확인했습니다."],
        "compare": ["처음 만든 표와 고친 표를 나란히 놓으면 이렇습니다."],
        "result": [
            *(["엑사원을 부르는 데 든 비용은 0원입니다."] if ok["free"] else []),
            "걸린 시간은 서버를 기다린 시간까지 더한 실제 값입니다.",
        ],
    }  # fmt: skip


def scenes(rows: list[dict]) -> list[dict]:
    """이어진 같은 장면을 하나로."""
    out: list[dict] = []
    for r in rows:
        key = r["scene"] if "stem" not in r or r["scene"] == "hook" else f"{r['stem'].split('_')[1]}.{r['part']}"
        if out and out[-1]["key"] == key:
            out[-1]["end"] = r["at"] + r["seconds"]
        else:
            out.append({"key": key, "start": r["at"], "end": r["at"] + r["seconds"]})
    return out


def fit(parts: list[dict], say: dict[str, list[str]]) -> tuple[list[dict], list[str]]:
    """장면 안에 들어가는 문장만 차례로 놓는다. 남은 문장은 같은 장면이 다시 나올 때 잇는다."""
    left, lines = {k: list(v) for k, v in say.items()}, []
    for s in parts:
        t = s["start"] + 0.15
        while todo := left.get(s["key"]):
            need = len(todo[0].replace(" ", "")) / PACE
            if t + need > s["end"] + 0.1:
                break
            lines.append({"start": t, "end": t + need, "text": todo.pop(0), "key": s["key"]})
            t += need + REST
    shown = {s["key"] for s in parts}  # 찍지 않은 장면의 문장은 '뺀 문장'이 아니다. 하지 않은 일을 읽게 된다
    return lines, [x for k, v in left.items() if k in shown for x in v]


def clock(t: float, comma: bool = True) -> str:
    ms = round(t * 1000)
    h, m, s = ms // 3_600_000, ms // 60_000 % 60, ms // 1000 % 60
    return f"{h:02}:{m:02}:{s:02},{ms % 1000:03}" if comma else f"{ms // 60_000:02}:{s:02}"


NAMES = {
    "hook": "표를 채우는 장면 먼저 보기", "intro": "소개", "compare": "처음 표와 고친 표", "result": "실제 시간과 비용",
    "ask": "사용자의 요청", "calc": "계산기로 예산 계산", "open": "한글 열기", "write": "본문 쓰기", "table": "예산 표 만들기",
    "edit": "인원과 금액 고치기", "save": "HWPX 저장", "done": "결과 확인",
}  # fmt: skip


def name(key: str) -> str:
    take, _, part = key.rpartition(".")
    return NAMES.get(part, part) + {"K2": " (두 번째 요청)", "K4": " (세 번째 요청)"}.get(take, "")


def write(movie: Path, folder: Path) -> tuple[list[dict], list[dict]]:
    """영상 하나의 자막과 대본."""
    kind = movie.stem.rsplit("_", 1)[-1]
    rows = json.loads(movie.with_suffix(".json").read_text("utf-8"))
    parts = scenes(rows)
    lines, out = fit(parts, script(kind, facts(folder)))
    if lines:
        srt = T.OUT / "subtitles" / folder.name / f"{movie.stem}.srt"
        srt.parent.mkdir(parents=True, exist_ok=True)
        body = [f"{i}\n{clock(x['start'])} --> {clock(x['end'])}\n{x['text']}\n" for i, x in enumerate(lines, 1)]
        srt.write_text("\n".join(body), "utf-8")
        md = [
            f"# {movie.stem} 해설 대본",
            "",
            f"영상 길이 {rows[-1]['at'] + rows[-1]['seconds']:.1f}초. 1초에 {PACE}자로 읽는 빠르기에 맞췄다. 굵은 시각에 읽기 시작하면 장면과 맞는다.",
            "",
        ]
        for s in parts:
            mine = [x for x in lines if s["start"] <= x["start"] < s["end"]]
            md += [f"## {clock(s['start'], False)}~{clock(s['end'], False)} {name(s['key'])}", ""]
            md += [f"- **{clock(x['start'], False)}** {x['text']}" for x in mine] or ["- (해설 없이 화면만)"]
            md.append("")
        if out:
            md += ["## 시간이 모자라 뺀 문장", "", *(f"- {x}" for x in out), ""]
        where = T.OUT / "scripts" / folder.name / f"{movie.stem}_Script.md"
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text("\n".join(md), "utf-8")
        print(f"{movie.stem}: 자막 {len(lines)}줄, 뺀 문장 {len(out)}개")
    return rows, parts


def timeline(made: dict[str, tuple[list[dict], list[dict]]], folder: Path) -> Path:
    """어느 장면이 원본의 어디이고, 몇 배속이며, 얼마나 건너뛰었는지."""
    starts = {s: T.Take(s).start for s in T.stems(folder)}
    md = [
        "# CAVLET_EXAONE_HWP 타임라인",
        "",
        "원본 시각은 각 촬영의 처음부터 잰 것이다. 건너뛴 시간은 모두 모델의 답을 기다린 시간이거나 같은 일이 이어지는 시간이다.",
        "",
    ]
    for title, (rows, parts) in made.items():
        cuts = [r for r in rows if "stem" in r]
        real, shown = sum(r["b"] - r["a"] + r["skipped"] for r in cuts), sum(r["seconds"] for r in cuts)
        md += [
            f"## {title}",
            "",
            f"원본 {real:.0f}초를 {shown:.0f}초로 줄였다. 건너뛴 시간은 {sum(r['skipped'] for r in cuts):.0f}초다.",
            "",
        ]
        md += [
            "| 영상 시각 | 장면 |",
            "| --- | --- |",
            *(f"| {clock(s['start'], False)}~{clock(s['end'], False)} | {name(s['key'])} |" for s in parts),
            "",
        ]
        md += ["| 영상 시각 | 원본 | 배속 | 뒤에 건너뛴 시간 | 하는 일 |", "| --- | --- | --- | --- | --- |"]
        for r in cuts:
            a = r["a"] - starts[r["stem"]]
            md.append(
                f"| {clock(r['at'], False)} | {r['stem'].split('_')[1]} {a:.1f}~{a + r['b'] - r['a']:.1f}초 | {r['speed']} | {r['skipped']:.0f}초 | {r['text'][:50].replace('|', '/')} |"
            )
        md.append("")
    out = T.OUT / "scripts" / folder.name / "CAVLET_EXAONE_HWP_Timeline.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(md), "utf-8")
    return out


def main(argv: list[str]) -> None:
    folder = Path(argv[0]).resolve() if argv else T.newest()
    T.use(folder)
    found = [
        p for d in ("edited", "shorts", "portfolio") for p in sorted((T.OUT / d / folder.name).glob("CAVLET_*.mp4"))
    ]
    if not found:
        raise SystemExit("아직 만든 영상이 없습니다. 먼저 scripts\\hwp-render.ps1 을 실행해 주세요.")
    print(timeline({p.stem: write(p, folder) for p in found}, folder))


if __name__ == "__main__":
    main(sys.argv[1:])
