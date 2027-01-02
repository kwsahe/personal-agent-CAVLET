# ruff: noqa: E501 (표와 화면의 문구는 한 줄로 둔다)
"""한글 비교 시험의 기록으로 보고서를 만든다. 모델도 PC 도 쓰지 않는다.

사용법: .venv\\Scripts\\python.exe demo\\benchmark\\hangul_report.py [--logs 폴더] [--mock] [--publish]

- 결과는 <기록 폴더>/report 에 둔다. results.json 은 2편 영상이 읽는 원본이고, 나머지는 사람이 본다.
- 실제 시험과 모의 시험은 섞지 않는다. --mock 은 report-mock 에 따로 만들고 모의라고 크게 적는다.
- 돌리지 않은 시험은 실패와 나눠 '미실행'으로, 재지 못한 값은 '미측정'으로 적는다. 빈칸을 어림으로 채우지 않는다.
- --publish 는 docs/COMPUTER_USE_BENCHMARK_REPORT.md 의 표시한 자리와 CSV 만 바꾼다. 실제 시험만 올린다.
"""

import argparse
import csv
import html
import json
import statistics
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
from app.providers.models import label  # noqa: E402
from app.tools import hwpx  # noqa: E402

from demo.benchmark import hangul, report  # noqa: E402

Row = dict[str, Any]
FOLDER = report.LOGS / "hangul"
DOC, CSV = ROOT / "docs/COMPUTER_USE_BENCHMARK_REPORT.md", ROOT / "docs/COMPUTER_USE_BENCHMARK.csv"
COLORS = dict(zip(hangul.MODELS, ("#00876a", "#c96a12", "#5661c9"), strict=True))  # 색약에서도 갈리는지 계산으로 확인한 셋. 영상도 같은 색을 쓴다
NONE = "미측정"
FREE = "0원은 K-EXAONE 무료 API 이용 조건에서 이 시험에 나온 API 비용이 0원이라는 뜻입니다. 컴퓨터를 쓰고 개발하는 데 든 돈까지 없다는 말이 아닙니다."
DRAFT = "금액은 CAVLET 장부에 적힌 잠정 값입니다. Claude Console의 청구 금액과 맞춰 보기 전에는 확정된 돈이 아닙니다."
COLUMNS = [
    "group", "case", "title", "take", "model", "label", "response_models", "state", "why", "at", "task", "status", "code", "core_ok", "core_all", "looks_ok", "looks_all",
    "felt_s", "net_s", "model_s", "ui_s", "retry_wait_s", "user_wait_s", "calls", "calls_refused", "actions", "mouse", "keys", "tokens_in", "tokens_out",
    "tokens_cache", "tokens_cache_write", "tokens_sent", "cost_micro", "cost_held_micro", "cost_unknown_calls", "wrong_actions", "healed", "asked_user", "user_resumed", "original_kept", "file_saved",
    "cause", "build", "docs", "note",
]  # fmt: skip

# ── 기록 → 자료 ──────────────────────────────────────────────


def _run(r: Row) -> Row:
    """기록 한 줄을 보고서와 영상이 쓰는 모양으로."""
    parts = r["parts"]
    looks = [ok for name, ok, _ in r["checks"] if name not in parts]
    state = "무효" if r["void"] else "통과" if r["ok"] else "실패"
    # 모델에게 보낸 글의 길이는 새로 읽은 것, 캐시에 쓴 것, 캐시에서 읽은 것의 합이다. 부르지 않았으면 재지 못한 것이 아니라 0 이다
    if r["calls"] == 0:
        r = r | {k: 0 for k in ("tokens_in", "tokens_out", "tokens_cache", "tokens_cache_write") if r.get(k) is None}
    sent = None if r.get("tokens_in") is None else sum(r.get(k) or 0 for k in ("tokens_in", "tokens_cache", "tokens_cache_write"))
    return r | {
        "tokens_sent": sent,
        "label": label(r["model"]), "state": state, "why": r["note"] if r["void"] else r["cause"],
        "core_ok": sum(parts.values()), "core_all": len(parts), "looks_ok": sum(looks), "looks_all": len(looks),
        "felt_s": None if r["wall_s"] is None else round(r["wall_s"] - (r["user_wait_s"] or 0), 1),
        "calls": r["calls"] - r["calls_refused"],  # 답을 받은 것만. 붐비는 서버가 돌려보낸 요청은 모델이 한 일이 아니다
        "pressed": None if r["mouse"] is None else r["mouse"] + r["keys"], "original_kept": parts.get("원본 보존"), "file_saved": parts.get("파일"),
    }  # fmt: skip


def _missing(runs: list[Row], models: list[str], suite: Any) -> list[Row]:
    """한 회차에서 다른 시험은 했는데 이 시험만 없는 자리. 실패로 세지 않는다."""
    done = {(r["case"], r["take"], r["model"]): r for r in runs if r["state"] != "무효"}
    lost = {(r["case"], r["take"], r["model"]) for r in runs if r["state"] == "무효"}
    asked = {(r["take"], r["case"]) for r in runs}
    out = []

    def stuck(cid: str, take: int, m: str) -> str:
        """앞 시험을 통과하지 못해 시작할 수 없었으면 그 앞 시험의 번호."""
        if not (before := suite.AFTER.get(cid)):
            return ""
        if first := done.get((before, take, m)):
            return "" if first["ok"] else before
        return stuck(before, take, m)

    for take in sorted({t for t, _ in asked}):
        for cid in suite.TITLES:
            for m in models:
                why = stuck(cid, take, m)
                if (cid, take, m) in done or not why and (take, cid) not in asked:  # 아무도 맡지 않은 시험은 앞에서 막힌 모델만 적는다
                    continue
                said = f"{why}을(를) 통과하지 못해 이어 할 문서가 없음" if why else "무효가 된 뒤 다시 하지 않음" if (cid, take, m) in lost else "아직 하지 않음"
                out.append({"case": cid, "title": suite.TITLES[cid][1], "take": take, "model": m, "label": label(m), "state": "미실행", "why": said})
    return out


def _known(runs: list[Row], k: str) -> list[float]:
    return [r[k] for r in runs if r.get(k) is not None]


def _sum(runs: list[Row], k: str) -> float | None:
    """하나라도 재지 못했으면 합계도 모른다."""
    known = _known(runs, k)
    return sum(known) if known and len(known) == len(runs) else None


def summary(runs: list[Row]) -> Row:
    """한 모델이 한 시험들의 합계. 무효와 미실행은 이미 빠져 있어야 한다."""
    out: Row = {"n": len(runs), "ok": sum(r["ok"] for r in runs), "causes": dict(Counter(r["cause"] for r in runs if not r["ok"]))}
    for k in ("core_ok", "core_all", "looks_ok", "looks_all", "healed", "user_resumed", "asked_user", "calls", "calls_refused", "mouse", "keys", "actions", "tokens_in", "tokens_out", "tokens_cache", "tokens_sent", "cost_micro", "cost_unknown_calls"):  # fmt: skip
        out[k] = _sum(runs, k)
    for k in ("felt_s", "net_s", "model_s", "ui_s", "calls", "mouse", "keys", "cost_micro"):
        known = _known(runs, k)
        out |= {f"{k}_avg": round(statistics.fmean(known), 1), f"{k}_mid": round(statistics.median(known), 1)} if known else {f"{k}_avg": None, f"{k}_mid": None}
    return out


def build(rows: list[Row], kind: str, suite: Any = hangul) -> Row:
    """보고서와 영상이 함께 읽는 자료. 모델끼리는 모두가 한 같은 시험(번호와 회차)으로만 견준다."""
    runs = [_run(r) for r in rows if r["kind"] == kind and r["case"] in suite.TITLES]
    models = [m for m in suite.MODELS if any(r["model"] == m for r in runs)]
    gaps = _missing(runs, models, suite)
    cases = [c for c in suite.TITLES if any(r["case"] == c for r in [*runs, *gaps])]
    good = [r for r in runs if r["state"] != "무효"]
    done = [{(r["case"], r["take"]) for r in good if r["model"] == m} for m in models]
    both = set.intersection(*done) if done else set()
    same = [r for r in good if (r["case"], r["take"]) in both]
    return {
        "schema": 1, "kind": kind, "made": datetime.now().astimezone().isoformat(timespec="seconds"),
        "builds": sorted({r["build"] for r in runs}), "setup": next((r["setup"] for r in reversed(runs) if r["setup"]), {}),
        "models": [{"id": m, "label": label(m), "color": COLORS[m]} for m in models],
        "untested": [label(m) for m in suite.MODELS if m not in models],
        "cases": [{"id": c, "title": suite.TITLES[c][1]} for c in cases],
        "together": {"tests": sorted(f"{c} {t}회차" for c, t in both), "models": {m: summary([r for r in same if r["model"] == m]) for m in models} if both else {}},
        "each": {c: {m: summary(mine) for m in models if (mine := [r for r in good if (r["case"], r["model"]) == (c, m)])} for c in cases},
        "runs": sorted([*runs, *gaps], key=lambda r: (r["take"], r["case"], suite.MODELS.index(r["model"]))),
    }  # fmt: skip


# ── 숫자를 글로 ──────────────────────────────────────────────


def num(v: float | None, unit: str = "", form: str = ",.0f") -> str:
    return NONE if v is None else f"{v:{form}}{unit}"


def won(micro: float | None) -> str:
    return NONE if micro is None else "0원" if micro == 0 else report.money(micro)


def rate(ok: float | None, every: float | None) -> str:
    return NONE if ok is None or not every else f"{ok:.0f}/{every:.0f}"


def few(d: Row) -> str:
    """표본이 얼마나 되는지. 적으면 우열을 말하지 않는다."""
    n = len(d["together"]["tests"])
    if not n:
        return "모든 모델이 함께 마친 시험이 아직 없어 모델끼리 견주지 않습니다."
    took = max(r["take"] for r in d["runs"])
    if len(d["models"]) == 1:
        return f"아직 한 모델만 했습니다(시험 {n}개, 최대 {took}회 반복). 견줄 모델이 없습니다."
    return f"모든 모델이 똑같이 한 시험 {n}개(최대 {took}회 반복)로만 견줬습니다. 이만한 횟수로는 어느 모델이 늘 낫다고 말할 수 없습니다."


def costs(s: Row) -> str:
    return won(s["cost_micro"]) + (f" + 미확정 {s['cost_unknown_calls']}건" if s["cost_unknown_calls"] else "")


Table = tuple[list[str], list[list[str]]]


def overall(d: Row) -> Table:
    head = ["모델", "통과", "핵심 항목", "서식 항목", "걸린 시간 평균/중앙값", "모델을 기다린 시간", "조작한 시간", "API 호출", "마우스/키보드", "비용", "스스로 고침"]
    body = []
    for m in d["models"]:
        if s := d["together"]["models"].get(m["id"]):
            body.append([
                m["label"], rate(s["ok"], s["n"]), rate(s["core_ok"], s["core_all"]), rate(s["looks_ok"], s["looks_all"]), f"{num(s['felt_s_avg'], '초')} / {num(s['felt_s_mid'], '초')}",
                num(s["model_s_avg"], "초"), num(s["ui_s_avg"], "초"), f"평균 {num(s['calls_avg'], '번', '.1f')}", f"{num(s['mouse_avg'])} / {num(s['keys_avg'])}", costs(s), num(s["healed"], "번"),
            ])  # fmt: skip
    return head, body


def by_case(d: Row) -> Table:
    body = [
        [f"{c['id']} {c['title']}", m["label"], rate(s["ok"], s["n"]), rate(s["core_ok"], s["core_all"]), f"{num(s['felt_s_avg'], '초')} / {num(s['felt_s_mid'], '초')}", num(s["calls_avg"], "번", ".1f"), costs(s)]
        for c in d["cases"] for m in d["models"] if (s := d["each"][c["id"]].get(m["id"]))
    ]  # fmt: skip
    return ["시험", "모델", "통과", "핵심 항목", "걸린 시간 평균/중앙값", "평균 호출", "비용 합계"], body


def spent(d: Row) -> Table:
    """견주는 표와 달리 무효가 된 시험의 돈까지 모두 더한다. 실제로 나간 돈이기 때문이다."""
    body = []
    for m in d["models"]:
        mine = [r for r in d["runs"] if r["model"] == m["id"] and "cost_micro" in r]
        s, lost = summary(mine), [r for r in mine if r["state"] == "무효"]
        wins = sum(r["state"] == "통과" for r in mine)
        each = "통과 없음" if not wins else NONE if s["cost_micro"] is None else won(s["cost_micro"] / wins)
        body.append([m["label"], str(s["n"]), costs(s), won(_sum(lost, "cost_micro") if lost else 0), each, num(s["tokens_sent"]), num(s["tokens_cache"]), num(s["tokens_out"])])
    return ["모델", "부른 시험", "비용", "그 가운데 무효", "통과 하나에 든 돈", "보낸 입력 토큰", "캐시에서 읽음", "출력 토큰"], body


def causes(d: Row) -> Table:
    fails = [r for r in d["runs"] if r["state"] == "실패"]
    found = [c for c in (*hangul.CAUSES, hangul.OTHER) if any(r["cause"] == c for r in fails)]
    return ["원인", *(m["label"] for m in d["models"])], [
        [c, *(str(sum(r["cause"] == c and r["model"] == m["id"] for r in fails) or "") for m in d["models"])] for c in found
    ]  # fmt: skip


def heals(d: Row) -> Table:
    return ["시험", "모델", "막힌 도구", "오류", "갈래", "그 뒤"], [
        [f"{r['case']} {r['take']}회차", r["label"], h["tool"], h["code"], hangul.kind(h["code"]), "다시 해서 성공. 시험은 " + r["state"]]
        for r in d["runs"] for h in r.get("recoveries", [])
    ]  # fmt: skip


def every(d: Row) -> Table:
    body = []
    for r in d["runs"]:
        head = [str(r["take"]), f"{r['case']} {r['title']}", r["label"], r["state"]]
        if r["state"] == "미실행":
            body.append([*head, r["why"], *["—"] * 7])
            continue
        short = ", ".join(n.removeprefix("모양: ") for n, ok, _ in r["checks"] if not ok and n not in r["parts"])
        why = [r["why"]] if r["state"] == "무효" else [r["cause"], r["note"]] if r["state"] != "통과" else [f"서식에서 모자람: {short}" if short else "—"]
        body.append([
            *head, ". ".join(x for x in why if x), rate(r["core_ok"], r["core_all"]), rate(r["looks_ok"], r["looks_all"]) if r["looks_all"] else "—",
            num(r["felt_s"], "초"), f"{num(r['calls'])}({num(r['calls_refused'])})", f"{num(r['mouse'])}/{num(r['keys'])}", won(r["cost_micro"]) + ("+미확정" if r["cost_unknown_calls"] else ""), r["at"].replace("T", " ")[:16],
        ])  # fmt: skip
    return ["회차", "시험", "모델", "결과", "까닭", "핵심", "서식", "걸린 시간", "호출(거절)", "마우스/키보드", "비용", "시작"], body


def graded(d: Row, cid: str) -> Table:
    """한 시험에서 문서의 항목마다 누가 맞았는지."""
    runs = [r for r in d["runs"] if r["case"] == cid and r["state"] in ("통과", "실패")]
    names = list(dict.fromkeys(name for r in runs for name, _, _ in r["checks"]))
    marks = [{name: ok for name, ok, _ in r["checks"]} for r in runs]
    return ["항목", *(f"{r['label']} {r['take']}회" for r in runs)], [[n, *("—" if n not in m else "✓" if m[n] else "✗" for m in marks)] for n in names]


def limits(d: Row) -> list[str]:
    """이 결과로 말할 수 없는 것."""
    return [
        few(d),
        "PC 한 대, 한글 한 버전, 한글 문서 작업 하나의 결과입니다. 다른 프로그램이나 다른 일에서도 같을지는 모릅니다.",
        "세 모델 모두 화면 그림이 아니라 Windows 접근성 정보를 글로 받았습니다. 화면을 직접 보는 방식의 성능이 아닙니다.",
        "마우스와 키보드는 CAVLET이 움직였고, 문서의 글과 표는 한글이 제공하는 자동화 기능으로 넣었습니다. 모델은 무엇을 할지 정했습니다.",
        "사고 수준은 앱이 모델마다 정해 둔 값을 썼습니다. 모델마다 단계의 뜻이 달라 같은 조건으로 맞출 수 없습니다.",
        "걸린 시간에는 서버가 붐벼 기다린 시간이 들어 있고, 사용자가 마우스를 건드려 멈춘 시간은 뺐습니다.",
        "실패 원인은 정해 둔 규칙으로 하나만 골랐습니다. 여러 까닭이 겹쳤을 수 있습니다.",
        DRAFT, FREE,
    ]  # fmt: skip


# ── Markdown, CSV ────────────────────────────────────────────


def md(t: Table, none: str = "없습니다.") -> list[str]:
    return report._table(*t) if t[1] else [none, ""]


def banner(d: Row) -> str:
    if d["kind"] == "mock":
        return "모의 시험입니다. 정해진 각본대로 답하는 가짜 모델과 가짜 PC로 시험 도구만 확인했습니다. 아래 숫자는 모델의 성능이 아니고 비용도 가짜 장부의 값입니다."
    return "" if d["runs"] else "실제 시험을 아직 하지 않았습니다. 이 보고서에는 모델의 성적이 없습니다."


def markdown(d: Row, level: str = "##") -> str:
    out = [banner(d), ""] if banner(d) else []
    if not d["runs"]:
        return "\n".join(out).rstrip()
    said = [("종합 비교", [few(d), "", *md(overall(d), "함께 마친 시험이 없습니다.")]), ("시험마다", md(by_case(d))), ("비용", [DRAFT, FREE, "", *md(spent(d))])]
    said += [("실패 원인", md(causes(d), "통과하지 못한 시험이 없습니다.")), ("스스로 고친 일", md(heals(d), "막혔다가 스스로 고친 일이 없습니다."))]
    said += [("시험 기록 전부", md(every(d)))]
    said += [(f"문서 채점: {c['id']} {c['title']}", md(graded(d, c["id"]), "채점한 문서가 없습니다.")) for c in d["cases"]]
    said += [("시험 환경", md((["항목", "값"], [[k, str(v)] for k, v in d["setup"].items()] + [["앱 코드의 지문", ", ".join(d["builds"])]]))), ("한계", [f"- {x}" for x in limits(d)])]
    if d["untested"]:
        said[0][1].append(f"아직 시험하지 않은 모델: {', '.join(d['untested'])}\n")
    for title, lines in said:
        out += [f"{level} {title}", "", *lines, ""]
    return "\n".join(out).replace("\n\n\n", "\n\n").rstrip()


def write_csv(d: Row, path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:  # 엑셀에서 한글이 깨지지 않게 한다
        w = csv.DictWriter(f, COLUMNS, extrasaction="ignore", restval="")
        w.writeheader()
        w.writerows(r | {"response_models": "|".join(r.get("response_models", []))} for r in d["runs"])


# ── HTML ─────────────────────────────────────────────────────

STYLE = """
:root{--desk:#dbe7e2;--deep:#c5d7d0;--paper:#fff;--ink:#15302d;--soft:#4a605c;--line:#c9d7d2;--edge:#748b85;--jade:#0e5e57;--seal:#b3261e;--wash:#fcefed;
--title:"Gowun Dodum","Malgun Gothic",sans-serif;--body:"IBM Plex Sans KR","Malgun Gothic",sans-serif}
*{box-sizing:border-box}html,body{overflow-x:clip}body{margin:0;background:var(--paper);color:var(--ink);font:400 1rem/1.65 var(--body);word-break:keep-all;overflow-wrap:anywhere}
h1,h2,h3{font-family:var(--title);font-weight:400;line-height:1.35;margin:0;text-wrap:balance}h1{font-size:2.125rem}h2{font-size:1.375rem;margin-bottom:12px}h3{font-size:1.125rem;margin:28px 0 8px}
header{background:var(--desk);padding:48px 0 40px}.in{width:min(1120px,100% - 40px);margin-inline:auto}header p{max-width:46rem;margin:12px 0 0}
section{padding:36px 0 8px}section>p,li{max-width:46rem}p{margin:0 0 12px}ul{margin:0;padding-left:1.2em}
.mock{background:var(--wash);border:2px solid var(--seal);padding:12px 16px;margin-top:20px;max-width:46rem}
.legend{display:flex;flex-wrap:wrap;gap:8px 24px;padding:0;margin:20px 0 0;list-style:none}.legend i{display:inline-block;width:12px;height:12px;border-radius:50%;margin-right:8px}
.scroll{overflow-x:auto;margin-bottom:12px}table{border-collapse:collapse;width:100%;font-size:.9375rem;font-variant-numeric:tabular-nums}th,td{padding:8px 12px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}
th{font-weight:600;color:var(--soft);white-space:nowrap}thead th{border-bottom:1px solid var(--edge)}td:first-child,th:first-child{padding-left:0}td{white-space:nowrap}td.long,.papers td{white-space:normal}td.long{min-width:17rem}
.no{color:var(--seal);font-weight:600}.yes{color:var(--jade)}.un{color:var(--soft)}td small,th small{display:block;font-weight:400;white-space:normal;color:var(--soft);font-size:.875rem}
.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,440px),1fr));gap:28px 48px}figure{margin:0;min-width:0}figcaption{font-weight:600;margin-bottom:4px}figcaption small{display:block;color:var(--soft);font-weight:400;font-size:.875rem}
svg{display:block;width:100%;height:auto}svg text{font:13px var(--body);fill:var(--soft)}svg .v{fill:var(--ink);font-weight:600}.mark:focus{outline:none}.mark:hover .hit,.mark:focus-visible .hit{stroke:var(--ink);stroke-width:2}
#tip{position:fixed;z-index:9;pointer-events:none;background:var(--ink);color:#fff;padding:6px 10px;border-radius:4px;font-size:.875rem;max-width:280px}#tip b{display:block}#tip[hidden]{display:none}
details{border-top:1px solid var(--line);padding:10px 0}summary{cursor:pointer;font-weight:600}summary:focus-visible{outline:3px solid var(--jade);outline-offset:2px}
.papers{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:20px;margin-top:12px}.papers article{border:1px solid var(--line);padding:16px;min-width:0;font-size:.875rem}.papers p{margin:0 0 6px;white-space:pre-wrap}.papers table{font-size:.8125rem;margin:8px 0}.papers td{padding:4px 6px;border:1px solid var(--line)}
footer{color:var(--soft);font-size:.875rem;padding:32px 0 48px}@media(max-width:560px){svg text{font-size:17px}}@media print{.scroll{overflow:visible}#tip{display:none}}
"""
SCRIPT = """
const tip=document.getElementById('tip');
const show=(m,x,y)=>{const [v,...rest]=m.dataset.tip.split('|');const b=document.createElement('b');b.textContent=v;tip.replaceChildren(b,rest.join(' '));tip.hidden=false;
tip.style.left=Math.min(x+14,innerWidth-tip.offsetWidth-8)+'px';tip.style.top=Math.max(8,y-tip.offsetHeight-10)+'px'};
for(const m of document.querySelectorAll('.mark')){m.addEventListener('pointermove',e=>show(m,e.clientX,e.clientY));m.addEventListener('pointerleave',()=>tip.hidden=true);
m.addEventListener('focus',()=>{const r=m.getBoundingClientRect();show(m,r.left+r.width/2,r.top)});m.addEventListener('blur',()=>tip.hidden=true)}
"""
E = html.escape
MARK = {"✓": '<span class="yes">✓</span>', "✗": '<span class="no">✗</span>', "통과": '<span class="yes">✓ 통과</span>', "실패": '<span class="no">✗ 실패</span>', "무효": '<span class="un">무효</span>', "미실행": '<span class="un">미실행</span>'}


def grid(t: Table, none: str = "없습니다.") -> str:
    if not t[1]:
        return f"<p>{E(none)}</p>"
    head = "".join(f'<th scope="col">{E(h)}</th>' for h in t[0])
    body = "".join("<tr>" + "".join(f"<td{' class=long' if len(c) > 30 else ''}>{MARK.get(c) or E(c)}</td>" for c in row) + "</tr>" for row in t[1])
    return f'<div class="scroll" tabindex="0"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def board(d: Row) -> str:
    """시험(줄)과 모델(칸)마다의 결과. 적은 횟수에서는 비율보다 이쪽이 정직하다."""
    at = {(r["take"], r["case"], r["model"]): r for r in d["runs"] if r["state"] != "무효"}
    titles, rows = {c["id"]: c["title"] for c in d["cases"]}, []
    for take, cid in sorted({k[:2] for k in at}):
        cells = ""
        for m in d["models"]:
            r = at.get((take, cid, m["id"])) or {"state": "미실행", "why": "아직 하지 않음"}  # 다른 모델만 앞에서 막힌 시험
            under = r["why"] if r["state"] == "미실행" else f"핵심 {rate(r['core_ok'], r['core_all'])}" + (f", 서식 {rate(r['looks_ok'], r['looks_all'])}" if r["looks_all"] else "") + (f", {r['cause']}" if r["cause"] else "")
            cells += f"<td class=long>{MARK[r['state']]}<small>{E(under)}</small></td>"
        rows.append(f'<tr><th scope="row">{cid} {take}회차<small>{E(titles[cid])}</small></th>{cells}</tr>')
    head = "".join(f'<th scope="col">{E(m["label"])}</th>' for m in d["models"])
    return f'<div class="scroll" tabindex="0"><table><thead><tr><th scope="col">시험</th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'


def nice(top: float) -> list[float]:
    """0부터 가장 큰 값을 덮는 눈금 셋이나 넷."""
    if top <= 0:
        return [0, 1]
    step = 10.0 ** len(str(int(top))) if top >= 1 else 10.0 ** -(len(str(int(1 / top))) - 1)
    while top / step < 2:
        step /= 2 if str(step)[0] in "12" or step < 1 else 2.5
    ticks = [0.0]
    while ticks[-1] < top:
        ticks.append(ticks[-1] + step)
    return ticks


def dots(d: Row, title: str, k: str, say: Any) -> str:
    """모델마다 시험 하나를 점 하나로 찍고 중앙값에 줄을 긋는다. 몇 번 하지 않은 시험을 평균 막대 하나로 감추지 않는다."""
    both = set(d["together"]["tests"])
    runs = [r for r in d["runs"] if r["state"] in ("통과", "실패") and f"{r['case']} {r['take']}회차" in both]
    if not _known(runs, k):
        return f"<figure><figcaption>{E(title)}</figcaption><p>{NONE}</p></figure>"
    ticks = nice(max(_known(runs, k)))
    left, right, line = 150, 380, 44
    x = lambda v: left + (right - left) * v / ticks[-1]  # noqa: E731
    high = line * len(d["models"]) + 26
    out = [f'<line x1="{x(t):.1f}" x2="{x(t):.1f}" y1="4" y2="{high - 22}" stroke="#c9d7d2"/><text x="{x(t):.1f}" y="{high - 6}" text-anchor="middle">{E(say(t)) if i % (1 + (len(ticks) > 5)) == 0 else ""}</text>' for i, t in enumerate(ticks)]
    for i, m in enumerate(d["models"]):
        y, mine = line * i + line / 2 + 2, [r for r in runs if r["model"] == m["id"]]
        known = _known(mine, k)
        out.append(f'<text x="0" y="{y + 4}">{E(m["label"])}</text>')
        if not known:
            out.append(f'<text x="{left}" y="{y + 4}">{NONE}</text>')
            continue
        mid = statistics.median(known)
        out.append(f'<text class="v" x="{right + 16}" y="{y + 4}">{E(say(mid))}</text>')
        for r in mine:
            if r.get(k) is not None:
                said = f"{say(r[k])}|{r['label']}, {r['case']} {r['take']}회차, {r['state']}"
                out.append(f'<g class="mark" tabindex="0" role="img" aria-label="{E(said.replace("|", ", "))}" data-tip="{E(said)}"><circle cx="{x(r[k]):.1f}" cy="{y}" r="13" fill="transparent"/><circle class="hit" cx="{x(r[k]):.1f}" cy="{y}" r="6" fill="{m["color"]}" stroke="#fff" stroke-width="2"/></g>')
        out.append(f'<line x1="{x(mid):.1f}" x2="{x(mid):.1f}" y1="{y - 15}" y2="{y + 15}" stroke="#15302d" stroke-width="2"/>')
    return f'<figure><figcaption>{E(title)}<small>점은 시험 하나, 세로줄과 오른쪽 숫자는 중앙값</small></figcaption><svg viewBox="0 0 470 {high}" role="group" aria-label="{E(title)}">{"".join(out)}</svg></figure>'


def bars(d: Row, title: str, ok: str, every_: str) -> str:
    out = []
    for i, m in enumerate(d["models"]):
        s, y = d["together"]["models"][m["id"]], 44 * i + 24
        wide = 230 * s[ok] / s[every_] if s[every_] else 0
        said = f"{rate(s[ok], s[every_])}|{m['label']}"
        shape = f'<path class="hit" d="M150 {y - 9}h{wide - 4:.1f}q4 0 4 4v10q0 4 -4 4h-{wide - 4:.1f}z" fill="{m["color"]}"/>' if wide > 4 else ""
        out.append(f'<text x="0" y="{y + 4}">{E(m["label"])}</text><g class="mark" tabindex="0" role="img" aria-label="{E(said.replace("|", ", "))}" data-tip="{E(said)}"><rect x="150" y="{y - 14}" width="230" height="28" fill="transparent"/><rect x="150" y="{y - 9}" width="230" height="18" rx="4" fill="#dbe7e2"/>{shape}</g><text class="v" x="396" y="{y + 4}">{E(rate(s[ok], s[every_]))}</text>')
    return f'<figure><figcaption>{E(title)}</figcaption><svg viewBox="0 0 470 {44 * len(d["models"]) + 4}" role="group" aria-label="{E(title)}">{"".join(out)}</svg></figure>'


def _paper(path: Path) -> str:
    try:
        doc = hwpx.read(path)
    except (OSError, hwpx.NotHwpx):
        return "<p>읽을 수 없는 문서입니다.</p>"
    out = []
    for p in doc.paragraphs:
        if p.text.strip():
            out.append(f"<p>{f'<b>{E(p.text)}</b>' if p.bold else E(p.text)}</p>")
        for t in p.tables:
            out.append("<table>" + "".join("<tr>" + "".join(f"<td>{E(c)}</td>" for c in row) + "</tr>" for row in t.grid()) + "</table>")
    return "".join(out)


def papers(d: Row, docs: Path) -> str:
    """모델이 저장한 문서의 글을 나란히. 모양은 한글에서 열어 봐야 정확하다."""
    out = []
    for take, cid in sorted({(r["take"], r["case"]) for r in d["runs"]}):
        cells = []
        for r in d["runs"]:
            if (r["take"], r["case"]) == (take, cid) and r["state"] in ("통과", "실패") and r["docs"]:
                name = hangul.question(cid, take)["data"]["file"]
                cells.append(f"<article><h3>{E(r['label'])}, {r['state']}</h3>{_paper(docs / r['docs'] / name)}</article>")
        if cells:
            out.append(f'<details><summary>{cid} {take}회차, {E(hangul.TITLES[cid][1])}</summary><div class="papers">{"".join(cells)}</div></details>')
    return "".join(out) or "<p>저장된 문서가 없습니다.</p>"


def page(d: Row, docs: Path) -> str:
    title = "같은 한글 작업, 세 모델"
    note = f'<p class="mock" role="note">{E(banner(d))}</p>' if banner(d) else ""
    lead = "직접 만든 CAVLET Computer Use에 모델만 바꿔 끼워 같은 한글 작업을 맡긴 기록입니다. 도구, 요청문, 한도, 채점 기준은 모두 같습니다."
    parts: list[tuple[str, str]] = []
    if d["runs"]:
        s = d["together"]["models"]
        untested = f"<p>아직 시험하지 않은 모델: {E(', '.join(d['untested']))}</p>" if d["untested"] else ""
        parts.append(("무엇을 끝냈나", untested + board(d)))
        charts = [bars(d, "통과한 시험", "ok", "n"), bars(d, "문서의 핵심 항목", "core_ok", "core_all"), dots(d, "걸린 시간", "felt_s", lambda v: f"{v:,.0f}초"), dots(d, "API 비용(잠정)", "cost_micro", lambda v: f"${v / 1e6:.3g}"), dots(d, "API 호출", "calls", lambda v: f"{v:g}번"), dots(d, "마우스와 키보드로 누른 횟수", "pressed", lambda v: f"{v:g}번")] if s else []  # fmt: skip
        parts.append(("종합 비교", f"<p>{E(few(d))}</p>" + (f'<div class="charts">{"".join(charts)}</div><h3>표로 보기</h3>' + grid(overall(d)) if s else "")))
        parts += [("시험마다", grid(by_case(d))), ("비용", f"<p>{E(DRAFT)}</p><p>{E(FREE)}</p>" + grid(spent(d)))]
        parts += [("통과하지 못한 까닭", grid(causes(d), "통과하지 못한 시험이 없습니다.")), ("막혔다가 스스로 고친 일", grid(heals(d), "막혔다가 스스로 고친 일이 없습니다."))]
        parts.append(("문서 채점", "".join(f"<h3>{c['id']} {E(c['title'])}</h3>" + grid(graded(d, c["id"]), "채점한 문서가 없습니다.") for c in d["cases"])))
        parts += [("모델이 저장한 문서", papers(d, docs)), ("시험 기록 전부", grid(every(d)))]
        parts.append(("시험 환경", grid((["항목", "값"], [*([k, str(v)] for k, v in d["setup"].items()), ["앱 코드의 지문", ", ".join(d["builds"])]]))))
    parts.append(("이 결과로 말할 수 없는 것", "<ul>" + "".join(f"<li>{E(x)}</li>" for x in limits(d)) + "</ul>"))
    return shell(title, lead, note, d, parts)


def shell(title: str, lead: str, note: str, d: Row, parts: list[tuple[str, str]]) -> str:
    """머리글과 갈래를 한 파일로 묶는다. Excel 비교의 보고서도 함께 쓴다."""
    legend = "".join(f'<li><i style="background:{m["color"]}"></i>{E(m["label"])}</li>' for m in d["models"])
    body = "".join(f'<section><div class="in"><h2>{E(t)}</h2>{x}</div></section>' for t, x in parts).replace('<div class="in"><h2>이 결과', '<div class="in" id="limits"><h2>이 결과')
    return f'<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><style>{STYLE}</style></head><body><header><div class="in"><h1>{title}</h1><p>{E(lead)}</p>{note}<ul class="legend">{legend}</ul></div></header><main>{body}</main><footer><div class="in">{E(d["made"][:16].replace("T", " "))}에 기록에서 자동으로 만들었습니다.</div></footer><div id="tip" role="status" hidden></div><script>{SCRIPT}</script></body></html>'


# ── 저장 ─────────────────────────────────────────────────────


def make(logs: Path, kind: str) -> tuple[Row, Path]:
    from demo.benchmark.run import Book

    rows = Book(logs / f"{kind}.jsonl").rows
    d = build(rows, kind)
    out = logs / ("report" if kind == "live" else "report-mock")
    out.mkdir(parents=True, exist_ok=True)
    text = {
        "results.json": json.dumps(d, ensure_ascii=False, indent=1), "report.html": page(d, logs / "docs"), "report.md": "# 한글 비교 시험 결과\n\n" + markdown(d) + "\n",
        "cost.md": "\n".join(["# 비용", "", banner(d), DRAFT, FREE, "", *md(spent(d))]) + "\n",
        "failures.md": "\n".join(["# 통과하지 못한 시험", "", banner(d), *md(causes(d), "통과하지 못한 시험이 없습니다."), *md((every(d)[0], [r for r in every(d)[1] if r[3] != "통과"]))]) + "\n",
    }  # fmt: skip
    for name, body in text.items():
        (out / name).write_text(body, "utf-8", newline="\n")
    write_csv(d, out / "results.csv")
    return d, out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="한글 비교 시험의 보고서를 만듭니다.")
    p.add_argument("--logs", type=Path, default=FOLDER)
    p.add_argument("--mock", action="store_true", help="모의 시험의 기록으로 만든다")
    p.add_argument("--publish", action="store_true", help="저장소의 문서와 CSV 도 바꾼다")
    a = p.parse_args(argv)
    if a.mock and a.publish:
        raise SystemExit("모의 시험의 결과는 저장소의 보고서에 올리지 않습니다.")
    d, out = make(a.logs, "mock" if a.mock else "live")
    if a.publish:
        report.update(DOC, markdown(d, "###"))
        write_csv(d, CSV)
    print(f"{banner(d) or few(d)}\n{out / 'report.html'}")


if __name__ == "__main__":
    main()
