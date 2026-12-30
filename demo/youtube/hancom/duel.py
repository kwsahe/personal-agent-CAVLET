# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""한글 비교 시험의 녹화와 결과를 filmkit 이 읽는 모양으로 옮긴다. 2편의 어댑터다.

- 결과는 demo/benchmark/hangul_report.py 가 만든 results.json 에서만 읽는다. 모델 이름과 숫자를 여기나 설정에 적지 않는다.
- 어느 회차를 보일지는 설정의 take 하나로 정하고 모든 모델에 똑같이 쓴다. 잘된 회차만 골라 보이지 않는다.
- 촬영 이름은 '모델 ID.시험'이다. 'any.시험'은 요청문처럼 모두 같은 것을 보일 때 쓴다.
- source 에 rehearse 가 있으면 도형으로 그린 가상 자료를 준다. 모든 장면에 '레이아웃 테스트'라고 적힌다.
"""

import hashlib
import json
import random
import re
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [p for p in (str(HERE), str(HERE.parent)) if p not in sys.path]
import adapter as A  # noqa: E402, N812
import grade as G  # noqa: E402, N812
from filmkit.record import Action, Click, Material, Recording, Rival, Score, Versus  # noqa: E402

T = A.T
NONE = "미측정"
KOREAN = {1: "한", 2: "두", 3: "세"}
CASES = {
    "K1": "새 문서",
    "K2": "고친 문서",
    "K2B": "같은 문서를 고친 것",
    "K3": "조건이 바뀐 문서",
}  # 보는 사람은 시험 번호를 모른다


# ── 결과 → 지표와 문구 ───────────────────────────────────────


def money(micro: float | None) -> str:
    return (
        NONE
        if micro is None
        else "0원"
        if not micro
        else f"${micro / 1e6:.4f}"
        if micro < 1e6
        else f"${micro / 1e6:.2f}"
    )


def span(sec: float | None) -> str:
    return NONE if sec is None else A.span(sec)


def times(n: float | None) -> str:
    return NONE if n is None else f"{n:g}번"


def versus(d: dict[str, Any], take: int) -> Versus:
    """막대와 표에 쓰는 값. 모든 모델이 함께 마친 시험만 센다."""
    sums, both = d["together"]["models"], set(d["together"]["tests"])
    if not sums:
        raise LookupError("모든 모델이 함께 마친 시험이 없어 견주는 영상을 만들 수 없습니다.")
    runs = [r for r in d["runs"] if r["state"] in ("통과", "실패") and f"{r['case']} {r['take']}회차" in both]
    ids = [m["id"] for m in d["models"]]

    def mid(key: str, say: Any) -> dict[str, Score]:
        got = {m: tuple(r[key] for r in runs if r["model"] == m and r.get(key) is not None) for m in ids}
        return {m: Score(say(sums[m][f"{key}_mid"]), sums[m][f"{key}_mid"], got[m]) for m in ids}

    def part(src: dict[str, dict], ok: str, every: str) -> dict[str, Score]:
        return {m: Score(f"{src[m][ok]:g}/{src[m][every]:g}", src[m][ok], whole=int(src[m][every])) if m in src and src[m][every] else Score("하지 않음") for m in ids}  # fmt: skip

    total = lambda key, say: {m: Score(say(sums[m][key]), sums[m][key]) for m in ids}  # noqa: E731
    out = {
        "pass": ("통과한 시험", part(sums, "ok", "n")),
        "core": ("핵심 항목", part(sums, "core_ok", "core_all")),
        "looks": ("서식 항목", part(sums, "looks_ok", "looks_all")),
        "time": ("걸린 시간", mid("felt_s", span)),
        "cost": ("시험 하나의 API 비용", mid("cost_micro", money)),
        "spent": ("API 비용 합계", total("cost_micro", money)),
        "calls": ("모델 호출", mid("calls", times)),
        "healed": ("스스로 고친 일", total("healed", times)),
    }
    for cid, called in CASES.items():  # 아무도 하지 않은 시험도 줄은 만든다. 표에는 '하지 않음'으로 나온다
        mine = d["each"].get(cid, {})
        kept = {m: [r["original_kept"] for r in d["runs"] if r["model"] == m and r["case"] == cid and r["state"] in ("통과", "실패")] for m in ids}  # fmt: skip
        out |= {f"{cid}.{k}": (f"{called} {name}", part(mine, *keys)) for k, name, *keys in (("pass", "통과", "ok", "n"), ("core", "핵심 항목", "core_ok", "core_all"), ("looks", "서식 항목", "looks_ok", "looks_all"))}  # fmt: skip
        if cid in ("K2", "K2B"):
            out[f"{cid}.kept"] = (f"{called} 원본 보존", {m: Score(f"{sum(v)}/{len(v)}", sum(v), whole=len(v)) if v else Score("하지 않음") for m, v in kept.items()})  # fmt: skip
    absent = {
        f"{r['model']}.{r['case']}": f"하지 않았습니다. {r['why']}"
        for r in d["runs"]
        if r["state"] == "미실행" and r["take"] == take
    }
    return Versus([Rival(m["id"], m["label"], m["color"]) for m in d["models"]], out, absent)


def fields(d: dict[str, Any], v: Versus, take: int) -> dict[str, str]:
    """문구에 끼울 값. 결론도 미리 적지 않고 결과에서 만든다."""
    names, n = [r.name for r in v.rivals], len(d["together"]["tests"])
    each = lambda key: ", ".join(f"{r.name}: {v.metrics[key][1][r.id].text}" for r in v.rivals)  # noqa: E731
    call = lambda say: ". ".join(f"{re.sub(r' [0-9.]+$', '', r.name)}, {say(r.id)}" for r in v.rivals)  # noqa: E731 해설은 버전 숫자를 빼고 부른다
    took = max(r["take"] for r in d["runs"])
    missed = [f"{r['label']} {CASES[r['case']]}의 {name.split(': ')[-1]}" for r in d["runs"] if r["state"] == "실패" for name, ok, _ in r["checks"] if not ok and G.core(name)]  # fmt: skip
    first, second = G.order(30), G.order(50, 30)
    caps = {r["cap"] for r in d["runs"] if r.get("cap")}
    return {
        "rivals": ", ".join(names), "count": KOREAN.get(len(names), str(len(names))), "shown": f"{take}회차",
        "few": f"모두가 똑같이 한 시험 {n}개, 같은 시험은 많아야 {took}번. 늘 이렇다는 뜻이 아닙니다",
        "fact.pass": each("pass"), "fact.time": each("time"),
        "fact.cost": each("cost"),
        "say.pass": call(lambda m: f"{v.metrics['pass'][1][m].whole}번 중 {v.metrics['pass'][1][m].value:g}번"),
        "say.time": call(lambda m: v.metrics["time"][1][m].text), "say.cost": call(lambda m: v.metrics["cost"][1][m].text),
        "missed": ("떨어진 핵심 항목: " + ", ".join(missed[:2]) + (f" 외 {len(missed) - 2}개" if len(missed) > 2 else "")) if missed else "핵심 항목은 모두 맞았습니다",
        "limit": "·".join(f"{c}번" for c in sorted(caps)) or NONE,
        "plan.people": f"{first.people}명", "plan.total": A.short(first.total()), "plan2.people": f"{second.people}명", "plan2.total": A.short(second.total()),
        "diff.people": f"{second.people - first.people}명", "date": d["made"][:10],
    }  # fmt: skip


def named(rec: Recording, run: dict[str, Any]) -> Recording:
    """녹화에 그 시험의 채점 결과를 붙인다."""
    said = "통과" if run["state"] == "통과" else f"실패: {run['cause']}"
    return replace(rec, key=f"{run['model']}.{run['case']}", verdict=said, passed=run["state"] == "통과")


def once(takes: dict[str, Recording]) -> dict[str, Recording]:
    """모두 같은 것을 보일 때 쓰는 이름을 더한다."""
    return takes | {f"any.{k.rsplit('.', 1)[1]}": rec for k, rec in reversed(takes.items())}


# ── 실제 녹화 ────────────────────────────────────────────────


def load(source: dict[str, Any], base: Path) -> Material:
    take = int(source.get("take", 1))
    if source.get("rehearse"):
        return rehearsal(take)
    folder, told = ((base / source[k]).resolve() for k in ("folder", "results"))
    if not told.exists():
        raise LookupError(
            "비교 시험의 결과가 없습니다. 시험을 마친 뒤 scripts\\hwp-benchmark-report.ps1 을 먼저 돌려 주세요."
        )
    d = json.loads(told.read_text("utf-8"))
    if d["kind"] != "live":
        raise LookupError("모의 시험의 결과로는 영상을 만들지 않습니다.")
    if not d["runs"]:
        raise LookupError("실제 시험을 아직 하지 않아 보일 것이 없습니다.")
    if len(d["builds"]) != 1:
        raise LookupError("서로 다른 앱 코드로 한 시험이 섞여 있습니다.")
    v = versus(d, take)
    notes = {p.stem: json.loads(p.read_text("utf-8")) for p in folder.glob("film_*_take*.json")}
    films = {n["task"]: stem for stem, n in notes.items()}
    T.use(folder)
    takes, stems = {}, []
    for run in d["runs"]:
        if run["take"] != take or run["state"] not in ("통과", "실패"):
            continue
        key = f"{run['model']}.{run['case']}"
        if not (stem := films.get(run["task"])):
            v.absent[key] = "이 시험은 녹화하지 않았습니다"
            continue
        if notes[stem]["desktop_start"] is None:
            v.absent[key] = "녹화가 끊겨 보일 화면이 없습니다"
            continue
        try:
            takes[key] = named(A.record(T.Take(stem)), run)
        except SystemExit:  # 비서의 것이 아닌 창이 찍힌 촬영은 쓰지 않는다
            v.absent[key] = "다른 창이 찍혀 화면을 쓰지 않습니다"
            continue
        stems.append(stem)
    if not takes:
        raise LookupError(f"{take}회차의 녹화가 하나도 없습니다: {source['folder']}")
    seen = lambda t, size: T.Desktop(t, t.start, size)  # noqa: E731
    h = hashlib.sha256(A.stamp(folder, stems).encode() + told.read_bytes() + Path(__file__).read_bytes())
    return Material(takes=once(takes), fields=fields(d, v, take), stamp=h.hexdigest(), versus=v, check=lambda: [T.C.check(s, seen) for s in stems])  # fmt: skip


# ── 촬영 전에 보는 가상 자료 ─────────────────────────────────


def pretend(goal: str, pace: float, edits: bool, done: bool) -> Recording:
    """도형으로 그린 화면에 한글 시험의 도구 이름만 붙인 기록. 창과 표의 자리는 sample.py 의 것이다."""
    from filmkit import sample as S  # noqa: PLC0415, N812

    rows = [S.HEAD, ("가", "1", "10"), ("나", "2", "20"), ("합계", "3", "30")]
    base = S.record("가상", rows)
    steps = [
        ("desktop_launch_application", "EXECUTING", "계산기 열기", 3, 4),
        ("desktop_enter_keys", "EXECUTING", "계산기 단추 누르기", 4.2, 5.5),
    ]
    steps += [("hancom_open", "EXECUTING", "저장된 문서 열기", 6, 8), ("hancom_edit", "TYPING", "바뀐 곳 고치기", 10, 21)] if edits else [("desktop_launch_application", "EXECUTING", "한컴오피스 한글 열기", 6, 8), ("hancom_write", "TYPING", "본문 쓰기", 8.2, 9.8), ("hancom_table", "TYPING", "표 만들기", 10, 21)]  # fmt: skip
    steps += [("hancom_save", "EXECUTING", "HWPX 파일로 저장", 25, 27)] if done else []

    class Slow:
        def __init__(self) -> None:
            self.src = base.open(0)

        def at(self, t: float) -> Any:
            return self.src.at(t / pace)

        def close(self) -> None: ...

    back = lambda f: lambda t: f(min(t / pace, 98))  # noqa: E731
    return replace(
        base, asked=2 * pace, end=30 * pace, last=36 * pace, request=[s for s in goal.split("\n") if s.strip()], done=done, checks=[],
        actions=[Action(a * pace, b * pace, tool, state, say) for tool, state, say, a, b in steps],
        clicks=[Click(c.at * pace, c.x, c.y, c.app) for c in base.clicks], calls=[c * pace for c in base.calls], checking=[(28.5 * pace, 30 * pace)],
        cursor=back(base.cursor), caret=back(base.caret), typing=back(base.typing), window=back(base.window), open=lambda t: Slow(),
    )  # fmt: skip


def rehearsal(take: int) -> Material:
    """세 번씩 한 것처럼 지어낸 자료. 실패, 미실행, 재지 못한 값이 하나씩 들어 있어 화면이 그것을 견디는지 본다."""
    sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "backend")) if p not in sys.path]
    import asks  # noqa: PLC0415

    from demo.benchmark import hangul, hangul_report  # noqa: PLC0415

    rng, rows, takes = random.Random(54), [], {}  # noqa: S311 가상 자료다
    for k, model in enumerate(hangul.MODELS):
        for n in (1, 2, 3):
            for cid, goal in (("K1", asks.ASK_1), ("K2", asks.ASK_2)):
                bad = (k, n) == (0, 1) and cid == "K2" or (k, n) == (1, 2) and cid == "K1"
                if (k, n, cid) == (1, 2, "K2"):
                    continue
                names = [
                    *hangul.items(G.order(30) if cid == "K1" else G.order(50, 30), G.PARTS),
                    *(["원본 보존"] if cid == "K2" else []),
                    "계산기: 필요한 값을 구함",
                ]
                checks = [[name, not (bad and name == "표: 합계") and name != "모양: 본문", "가상"] for name in names]
                sec, usd = (240, 90, 130)[k] * rng.uniform(0.8, 1.3), (0, 8_000, 130_000)[k] * rng.uniform(0.8, 1.3)
                rows.append({
                    "kind": "mock", "case": cid, "title": "", "model": model, "take": n, "ok": not bad, "void": False, "checks": checks, "parts": {name: ok for name, ok, _ in checks if G.core(name)},
                    "cause": hangul.LIMIT if bad else "", "note": "", "at": "", "task": f"{model}{cid}{n}", "build": "가상", "setup": {}, "docs": None, "response_models": [model], "cap": 12,
                    "wall_s": round(sec, 1), "user_wait_s": 0, "calls": rng.randint(6, 12), "calls_refused": 0, "mouse": None if k == 2 else 20, "keys": 4, "cost_micro": round(usd), "cost_unknown_calls": 0, "healed": k % 2,
                })  # fmt: skip
                if n == take:
                    takes[f"{model}.{cid}"] = pretend(goal, sec / 28, cid == "K2", not bad)
    d = hangul_report.build(rows, "mock")
    v = versus(d, take)
    by = {f"{r['model']}.{r['case']}": r for r in d["runs"] if r["take"] == take}
    del takes[f"{hangul.MODELS[2]}.K2"]  # 녹화가 없는 칸도 하나 둔다
    v.absent[f"{hangul.MODELS[2]}.K2"] = "이 시험은 녹화하지 않았습니다"
    stamp = hashlib.sha256(
        Path(__file__).read_bytes() + json.dumps(d["together"], ensure_ascii=False).encode()
    ).hexdigest()
    return Material(takes=once({k: named(rec, by[k]) for k, rec in takes.items()}), fields=fields(d, v, take), stamp=stamp, versus=v, mark="레이아웃 테스트")  # fmt: skip
