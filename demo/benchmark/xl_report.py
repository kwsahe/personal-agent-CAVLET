# ruff: noqa: E501 (표와 화면의 문구는 한 줄로 둔다)
"""Excel 비교 시험의 기록으로 보고서를 만든다. 모델도 PC 도 쓰지 않는다. 표와 그림의 부품은 hangul_report.py 의 것을 그대로 쓴다.

사용법: .venv\\Scripts\\python.exe demo\\benchmark\\xl_report.py [--logs 폴더] [--mock] [--publish]

- 독립 과제(E), 연속 업무(F), 예비 시험(T)은 끝까지 따로 센다. 서로 다른 조건이라 합치면 뜻이 없다.
- 100점 평가표는 독립 과제에만 매긴다. 재지 못한 갈래가 하나라도 있으면 합계를 내지 않는다.
- 결과는 <기록 폴더>/report 에 둔다. results.json 은 2편 영상이 읽는 원본이고, routing.json 은 나중에 모델을 골라 주는 기능을 만들 때 쓸 실험 기록이다.
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
from app.core.config import Config  # noqa: E402
from app.providers.models import label  # noqa: E402

from demo.benchmark import hangul, report, xl_cases, xl_grade  # noqa: E402
from demo.benchmark import hangul_report as R  # noqa: E402, N812

Row = dict[str, Any]
FOLDER = report.LOGS / xl_cases.LOGS
DOC, CSV = ROOT / "docs/EXCEL_BENCHMARK_REPORT.md", ROOT / "docs/EXCEL_BENCHMARK.csv"
SETS = {  # 앞 글자 → (제목, 설명)
    "E": ("독립 과제 시험", "과제마다 모두 똑같은 기준 파일에서 새로 시작합니다. 앞 과제를 못했어도 다음 과제를 할 수 있어 과제마다의 실력을 봅니다."),
    "F": ("연속 업무 시험", "모델이 앞 과제에서 직접 저장한 파일로 이어 갑니다. 중간에 통과하지 못하면 거기서 멈춥니다. 독립 과제의 성적과 합치지 않습니다."),
    "T": ("예비 시험", "축소 자료(정상 거래 60건)로 절차를 확인한 것입니다. 성적에 넣지 않습니다."),
}  # fmt: skip
DESIGN = "디자인 완성도는 자동으로 잴 수 없어 100점에 넣지 않았습니다. 사람이 결과 파일을 열어 따로 평가해야 하며, 아직 평가하지 않았습니다."


def _suite(first: str) -> Any:
    mine = {c: t for c, t in xl_cases.TITLES.items() if c[0] == first}
    return SimpleNamespace(TITLES=mine, MODELS=xl_cases.MODELS, AFTER=xl_cases.AFTER)


def points(d: Row) -> list[Row]:
    """독립 과제의 100점 평가표. 모델과 회차마다 한 줄."""
    out = []
    for take in sorted({r["take"] for r in d["runs"]}):
        for m in d["models"]:
            mine = {r["case"][1:]: r["checks"] for r in d["runs"] if (r["take"], r["model"]) == (take, m["id"]) and r["state"] in ("통과", "실패")}
            if not mine:
                continue
            got = xl_grade.points_of(mine)
            whole = all(k in got and got[k][1] == got[k][2] for k in xl_grade.AREAS)
            out.append({"model": m["id"], "label": m["label"], "take": take, "areas": got, "total": round(sum(p for p, _, _ in got.values()), 1) if whole else None})
    return out


def reached(d: Row) -> list[Row]:
    """연속 업무에서 처음부터 잇달아 통과한 과제 수."""
    ok = {(r["case"], r["take"], r["model"]) for r in d["runs"] if r["state"] == "통과"}
    out = []
    for take in sorted({r["take"] for r in d["runs"]}):
        for m in d["models"]:
            if any((r["take"], r["model"]) == (take, m["id"]) and r["state"] != "미실행" for r in d["runs"]):
                n = next((i for i, c in enumerate(xl_cases.CHAIN) if (f"F{c}", take, m["id"]) not in ok), len(xl_cases.CHAIN))
                out.append({"model": m["id"], "label": m["label"], "take": take, "steps": n, "of": len(xl_cases.CHAIN)})
    return out


def build(rows: list[Row], kind: str) -> Row:
    """보고서와 영상이 함께 읽는 자료. sets 의 값은 한글 비교의 자료와 같은 모양이다."""
    sets = {first: R.build([r for r in rows if r["case"][0] == first], kind, _suite(first)) for first in SETS}
    for d in sets.values():
        for r in d["runs"]:
            r["group"] = xl_cases.TITLES[r["case"]][0]
    runs = [r for d in sets.values() for r in d["runs"]]
    graders = sorted({str(r.get("grader", "1")) for r in runs if r["state"] != "미실행"})
    if len(graders) > 1:
        raise SystemExit(f"채점 기준이 다른 기록이 섞여 있어 보고서를 만들지 않습니다: {', '.join(graders)}. 기록 폴더를 나눠 주세요.")
    models = [m for m in xl_cases.MODELS if any(r["model"] == m for r in runs)]
    return {
        "schema": 3, "kind": kind, "grader": graders[0] if graders else xl_cases.GRADER, "made": datetime.now().astimezone().isoformat(timespec="seconds"),
        "builds": sorted({b for d in sets.values() for b in d["builds"]}), "setup": next((d["setup"] for d in sets.values() if d["setup"]), {}),
        "models": [{"id": m, "label": label(m), "color": R.COLORS[m]} for m in models], "untested": [label(m) for m in xl_cases.MODELS if m not in models],
        "sets": sets, "points": points(sets["E"]), "chain": reached(sets["F"]), "runs": runs,
    }  # fmt: skip


def routing(d: Row) -> list[Row]:
    """모델 자동 선택(Phase 6)을 만들 때 쓸 실험 기록. 무효와 미실행은 넣지 않는다. 지금 앱은 이 파일을 읽지 않는다."""
    keep = ("case", "group", "title", "take", "model", "state", "cause", "core_ok", "core_all", "looks_ok", "looks_all", "felt_s", "model_s", "ui_s", "calls", "actions", "wrong_actions", "healed", "tokens_in", "tokens_out", "tokens_cache", "cost_micro", "cost_unknown_calls", "build", "grader")  # fmt: skip
    return [{"kind": d["kind"], "app": "excel", "task": r["case"][1:]} | {k: r.get(k) for k in keep} for r in d["runs"] if r["state"] in ("통과", "실패")]


# ── 표 ───────────────────────────────────────────────────────


def score_table(d: Row) -> R.Table:
    head = ["모델", "회차", "합계(100)", *(f"{name}({n})" for name, n in xl_grade.AREAS.values())]
    body = []
    for p in d["points"]:
        cells = []
        for k in xl_grade.AREAS:
            got = p["areas"].get(k)
            cells.append(R.NONE if not got else f"{got[0]:g}" if got[1] == got[2] else f"과제 {got[2]}개 중 {got[1]}개만 잼")
        body.append([p["label"], f"{p['take']}회차", "내지 않음" if p["total"] is None else f"{p['total']:g}", *cells])
    return head, body


def clock(sec: float) -> str:
    return f"{int(sec // 60)}분 {round(sec % 60)}초"


def share(ok: float, every: float) -> str:
    return f"{ok:g}/{every:g} ({ok / every:.1%})".replace(".0%", "%")


def whole(d: Row) -> R.Table:
    """본시험에서 모델마다 제가 한 과제 전부의 합계. 한 과제의 수가 다르면 모델끼리 견줄 수 없다."""
    s = d["sets"]["E"]
    cells: list[list[str]] = []
    for m in s["models"]:
        mine = [r for r in s["runs"] if r["model"] == m["id"] and r["state"] in ("통과", "실패")]
        t, n = R.summary(mine), len(mine)
        every = {k: R._sum(mine, k) for k in ("felt_s", "model_s", "ui_s")}
        rest = None if None in every.values() else every["felt_s"] - every["model_s"] - every["ui_s"]  # type: ignore[operator]
        each = R.NONE if t["cost_micro"] is None or not n else R.won(t["cost_micro"] / n)
        win = "통과 없음" if not t["ok"] else R.NONE if t["cost_micro"] is None else R.won(t["cost_micro"] / t["ok"])
        cells.append([
            f"{len(xl_grade.TASKS)}개 중 {n}개", share(t["ok"], n) if n else "—",
            share(t["core_ok"], t["core_all"]) if t["core_all"] else R.NONE,
            *(R.NONE if v is None else clock(v) for v in (*every.values(), rest)),
            R.num(t["calls"], "번"), R.num(t["tokens_sent"]), R.num(t["tokens_out"]), R.costs(t), each, win, R.num(t["healed"], "번"),
            *(str(sum(r["cause"] == c for r in mine)) for c in (hangul.LIMIT, hangul.LONG, hangul.TIME)),
        ])  # fmt: skip
    rows = (
        "마친 과제", "통과", "핵심 항목", "걸린 시간 합계", "모델의 답을 기다린 시간", "Excel을 움직인 시간", "그 밖의 시간", "API 호출", "보낸 입력 토큰", "출력 토큰", "비용",
        "과제 하나의 평균 비용", "통과 하나에 든 비용", "막혔다가 스스로 고친 일", "호출 한도에 걸린 과제", "입력 길이 한도에 걸린 과제", "시간 제한에 걸린 과제",
    )  # fmt: skip
    return ["항목", *(m["label"] for m in s["models"])], [[name, *(c[i] for c in cells)] for i, name in enumerate(rows)]


WHOLE = "모델마다 본시험에서 한 과제를 모두 더한 값입니다. 한 과제의 수가 다른 모델끼리는 이 표로 견주지 않습니다. 하지 않은 과제는 실패로 세지 않았습니다. ‘그 밖의 시간’은 준비와 저장 확인처럼 모델도 Excel도 아닌 시간입니다."


def chain_table(d: Row) -> R.Table:
    return ["모델", "회차", "처음부터 잇달아 통과한 과제"], [[c["label"], f"{c['take']}회차", f"{c['of']}개 중 {c['steps']}개"] for c in d["chain"]]


def few(d: Row) -> str:
    n = len(d["sets"]["E"]["together"]["tests"])
    if not n:
        return "세 모델이 함께 마친 독립 과제가 아직 없어 모델끼리 견주지 않습니다." if d["runs"] else ""
    return R.few(d["sets"]["E"])


def banner(d: Row) -> str:
    if d["kind"] == "mock":
        return "모의 시험입니다. 정해진 각본대로 답하는 가짜 모델과 가짜 Excel로 시험 도구만 확인했습니다. 아래 숫자는 모델의 성능이 아니고 비용도 가짜 장부의 값입니다."
    if not d["runs"]:
        return "실제 시험을 아직 하지 않았습니다. 이 보고서에는 모델의 성적이 없습니다."
    now = xl_grade.VERSION
    return "" if d["grader"].split("-")[0] == str(now) else f"옛 채점 기준({d['grader']}판)으로 매긴 기록입니다. 지금 기준({now}판)의 결과와 견주면 안 됩니다."


def length(d: Row) -> str:
    """세 모델의 조건이 하나 다르다. 호출 하나에 담을 수 있는 입력의 길이다."""
    paid, free = (Config.model_fields[k].default for k in ("max_input_tokens", "exaone_max_input_tokens"))
    hit = ", ".join(f"{label(r['model'])} {r['case']}" for r in d["runs"] if r.get("cause") == hangul.LONG)
    return (
        f"호출 하나의 입력 길이 한도는 모델마다 다릅니다. Claude는 비용을 지키려고 {paid:,}토큰, K-EXAONE은 {free:,}토큰입니다. "
        + (f"이 한도에 걸려 끝난 과제: {hit}. 한도가 더 높았다면 결과가 달랐을 수 있습니다." if hit else "이 한도에 걸린 과제는 없습니다.")
    )


def limits(d: Row) -> list[str]:
    """이 결과로 말할 수 없는 것."""
    return [x for x in (
        few(d),
        "PC 한 대, Excel 한 버전, 만들어 낸 매출 자료 하나의 결과입니다. 다른 프로그램이나 다른 일에서도 같을지는 모릅니다.",
        "한 업무를 여덟 과제로 나눴습니다. 작업 하나의 한도(모델 호출 12번, 행동 40번, 10분)를 늘리지 않으려는 것이고, 쓴 돈과 호출은 과제마다 그대로 세었습니다.",
        "세 모델 모두 화면 그림이 아니라 표의 내용을 글로 받았습니다. 화면을 직접 보는 방식의 성능이 아닙니다.",
        "셀에 쓰기, 서식, 차트, 저장은 CAVLET이 실제 마우스와 키보드로 했습니다. 무엇을 쓰고 어떤 식을 넣을지는 모델이 정했습니다. 표를 읽는 데에는 Excel이 제공하는 자동화 기능을 썼습니다.",
        "피벗 테이블과 슬라이서는 CAVLET이 아직 다루지 못해 과제에 넣지 않았습니다.",
        "채점은 결과 파일의 사본을 다른 Excel로 다시 셈하고, 입력을 바꿔 표와 차트가 따라 바뀌는지까지 봤습니다." if d["kind"] == "live" else "모의 시험의 채점은 Excel이 아니라 작은 계산기로 다시 셈했습니다.",
        DESIGN,
        length(d),
        "사고 수준은 앱이 모델마다 정해 둔 값을 썼습니다. 모델마다 단계의 뜻이 달라 같은 조건으로 맞출 수 없습니다.",
        "걸린 시간에는 서버가 붐벼 기다린 시간이 들어 있고, 사용자가 마우스를 건드려 멈춘 시간은 뺐습니다.",
        "실패 원인은 정해 둔 규칙으로 하나만 골랐습니다. 여러 까닭이 겹쳤을 수 있습니다.",
        R.DRAFT, R.FREE,
    ) if x]  # fmt: skip


def setup(d: Row) -> R.Table:
    return ["항목", "값"], [*([k, str(v)] for k, v in d["setup"].items()), ["앱 코드의 지문", ", ".join(d["builds"])], ["채점기의 판과 지문", d["grader"]]]


# ── Markdown ─────────────────────────────────────────────────


def markdown(d: Row, level: str = "##") -> str:
    out = [banner(d), ""] if banner(d) else []
    if not d["runs"]:
        return "\n".join(out).rstrip()
    said: list[tuple[str, list[str]]] = []
    for first, (title, about) in SETS.items():
        s = d["sets"][first]
        if not s["runs"]:
            said.append((title, [about, "", "아직 하지 않았습니다.", ""]))
            continue
        lines = [about, ""]
        if first == "E":
            lines += [*R.md(score_table(d)), DESIGN, "", "**A. 모든 모델이 함께 한 과제로 견주기**", ""]
        if first == "F":
            lines += R.md(chain_table(d))
        total = ["**B. 모델마다 한 과제 전부**", "", WHOLE, "", *R.md(whole(d))] if first == "E" else []
        said.append((title, [*lines, R.few(s), "", *R.md(R.overall(s), "함께 마친 과제가 없습니다."), *total, *R.md(R.by_case(s))]))
    said += [("비용", [R.DRAFT, R.FREE, "", *R.md(R.spent(d))]), ("실패 원인", R.md(R.causes(d), "통과하지 못한 시험이 없습니다."))]
    said += [("스스로 고친 일", R.md(R.heals(d), "막혔다가 스스로 고친 일이 없습니다.")), ("시험 기록 전부", R.md(R.every(d)))]
    said += [(f"채점: {c['id']} {c['title']}", R.md(R.graded(s, c["id"]), "채점한 파일이 없습니다.")) for s in d["sets"].values() for c in s["cases"]]
    said += [("시험 환경", R.md(setup(d))), ("한계", [f"- {x}" for x in limits(d)])]
    if d["untested"]:
        said[0][1].append(f"아직 시험하지 않은 모델: {', '.join(d['untested'])}\n")
    for title, lines in said:
        out += [f"{level} {title}", "", *lines, ""]
    return "\n".join(out).replace("\n\n\n", "\n\n").rstrip()


# ── HTML ─────────────────────────────────────────────────────


def _charts(s: Row) -> str:
    if not s["together"]["models"]:
        return ""
    drawn = [
        R.bars(s, "통과한 과제", "ok", "n"), R.bars(s, "채점한 핵심 항목", "core_ok", "core_all"),
        R.dots(s, "걸린 시간", "felt_s", lambda v: f"{v:,.0f}초"), R.dots(s, "API 비용(잠정)", "cost_micro", lambda v: f"${v / 1e6:.3g}"),
        R.dots(s, "API 호출", "calls", lambda v: f"{v:g}번"), R.dots(s, "마우스와 키보드로 누른 횟수", "pressed", lambda v: f"{v:g}번"),
    ]  # fmt: skip
    return f'<div class="charts">{"".join(drawn)}</div>'


def _books(d: Row) -> str:
    """모델이 저장한 통합 문서의 자리. 모양은 Excel 에서 열어 봐야 정확하다."""
    rows = [
        [f"{r['case']} {r['take']}회차", r["title"], r["label"], r["state"], f"docs/{r['docs']}/{xl_cases.PAPERS[r['case'][1:]][1]}"]
        for r in d["runs"] if r["state"] in ("통과", "실패") and r["docs"]
    ]  # fmt: skip
    return R.grid((["시험", "과제", "모델", "결과", "기록 폴더 안의 자리"], rows), "저장된 파일이 없습니다.")


def page(d: Row) -> str:
    title, e = "같은 엑셀 업무, 세 모델", R.E
    lead = "가상 회사의 한 해 매출 자료를 정리하고, 계산하고, 대시보드로 만들고, 고장 난 보고서를 고치는 일을 모델만 바꿔 맡긴 기록입니다. 도구, 요청문, 한도, 채점 기준은 모두 같습니다."
    note = f'<p class="mock" role="note">{e(banner(d))}</p>' if banner(d) else ""
    parts: list[tuple[str, str]] = []
    if d["runs"]:
        for first, (name, about) in SETS.items():
            s, body = d["sets"][first], f"<p>{e(about)}</p>"
            if not s["runs"]:
                parts.append((name, body + "<p>아직 하지 않았습니다.</p>"))
                continue
            if first == "E":
                untested = f"<p>아직 시험하지 않은 모델: {e(', '.join(d['untested']))}</p>" if d["untested"] else ""
                body += f"{untested}<h3>100점 평가표</h3>{R.grid(score_table(d))}<p>{e(DESIGN)}</p>"
            if first == "F":
                body += R.grid(chain_table(d))
            body += f"<h3>과제마다의 결과</h3>{R.board(s)}<p>{e(R.few(s))}</p>{_charts(s)}"
            if s["together"]["models"]:
                body += f"<h3>표로 보기</h3>{R.grid(R.overall(s))}"
            if first == "E":
                body += f"<h3>모델마다 한 과제 전부</h3><p>{e(WHOLE)}</p>{R.grid(whole(d))}"
            parts.append((name, body + f"<details><summary>과제와 모델마다의 평균</summary>{R.grid(R.by_case(s))}</details>"))
        parts += [("비용", f"<p>{e(R.DRAFT)}</p><p>{e(R.FREE)}</p>" + R.grid(R.spent(d)))]
        parts += [("통과하지 못한 까닭", R.grid(R.causes(d), "통과하지 못한 시험이 없습니다.")), ("막혔다가 스스로 고친 일", R.grid(R.heals(d), "막혔다가 스스로 고친 일이 없습니다."))]
        marks = "".join(f"<details><summary>{c['id']} {e(c['title'])}</summary>{R.grid(R.graded(s, c['id']), '채점한 파일이 없습니다.')}</details>" for s in d["sets"].values() for c in s["cases"])
        parts += [("항목마다의 채점", marks), ("모델이 저장한 파일", _books(d)), ("시험 기록 전부", R.grid(R.every(d))), ("시험 환경", R.grid(setup(d)))]
    parts.append(("이 결과로 말할 수 없는 것", "<ul>" + "".join(f"<li>{e(x)}</li>" for x in limits(d)) + "</ul>"))
    return R.shell(title, lead, note, d, parts)


# ── 저장 ─────────────────────────────────────────────────────


def make(logs: Path, kind: str) -> tuple[Row, Path]:
    from demo.benchmark.run import Book

    d = build(Book(logs / f"{kind}.jsonl").rows, kind)
    out = logs / ("report" if kind == "live" else "report-mock")
    out.mkdir(parents=True, exist_ok=True)
    table = R.every(d)
    text = {
        "results.json": json.dumps(d, ensure_ascii=False, indent=1), "routing.json": json.dumps(routing(d), ensure_ascii=False, indent=1),
        "report.html": page(d), "report.md": "# Excel 비교 시험 결과\n\n" + markdown(d) + "\n",
        "cost.md": "\n".join(["# 비용", "", banner(d), R.DRAFT, R.FREE, "", *R.md(R.spent(d))]) + "\n",
        "failures.md": "\n".join(["# 통과하지 못한 시험", "", banner(d), *R.md(R.causes(d), "통과하지 못한 시험이 없습니다."), *R.md((table[0], [r for r in table[1] if r[3] != "통과"]))]) + "\n",
    }  # fmt: skip
    for name, body in text.items():
        (out / name).write_text(body, "utf-8", newline="\n")
    R.write_csv(d, out / "results.csv")
    return d, out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Excel 비교 시험의 보고서를 만듭니다.")
    p.add_argument("--logs", type=Path, default=FOLDER)
    p.add_argument("--mock", action="store_true", help="모의 시험의 기록으로 만든다")
    p.add_argument("--publish", action="store_true", help="저장소의 문서와 CSV 도 바꾼다")
    a = p.parse_args(argv)
    if a.mock and a.publish:
        raise SystemExit("모의 시험의 결과는 저장소의 보고서에 올리지 않습니다.")
    d, out = make(a.logs, "mock" if a.mock else "live")
    if a.publish:
        report.update(DOC, markdown(d, "###"))
        R.write_csv(d, CSV)
    print(f"{banner(d) or few(d)}\n{out / 'report.html'}")


if __name__ == "__main__":
    main()
