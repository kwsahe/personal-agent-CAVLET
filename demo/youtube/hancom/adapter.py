# ruff: noqa: E501 (문구와 표는 한 줄로 둔다)
"""한글 시연의 실행 기록을 filmkit 이 읽는 모양으로 옮긴다. 측정값은 실행 기록과 채점 결과에서만 읽는다.

다른 앱의 녹화를 쓰려면 이 파일처럼 load(source, base) 를 가진 파일을 하나 더 만들고 에피소드의 adapter 에 적는다.
"""

import hashlib
import json
import re
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path[:0] = [p for p in (str(HERE), str(HERE.parent)) if p not in sys.path]
import timeline as T  # noqa: E402, N812
from filmkit.record import Action, Click, Material, Recording  # noqa: E402

E = T.E
# 도구가 화면에서 하는 일. 여기 없는 도구(화면 읽기)는 눈에 보이는 것이 없어 확인으로 친다
DOES = {
    "desktop_launch_application": "EXECUTING", "desktop_enter_keys": "EXECUTING", "desktop_invoke_element": "EXECUTING",
    "hancom_open": "EXECUTING", "hancom_save": "EXECUTING",
    "hancom_write": "TYPING", "hancom_table": "TYPING", "hancom_edit": "TYPING",
}  # fmt: skip
SAYS = {
    "calculator": "계산기 열기", "hancom": "한컴오피스 한글 열기", "files": "파일 탐색기 열기",
    "desktop_enter_keys": "계산기 단추 누르기", "desktop_invoke_element": "폴더 열기", "hancom_open": "저장된 문서 열기",
    "hancom_save": "HWPX 파일로 저장", "hancom_write": "본문 쓰기", "hancom_table": "표 만들기", "hancom_edit": "바뀐 곳 고치기",
    "hancom_read": "문서 다시 읽기", "desktop_get_ui_tree": "화면 요소 읽기", "desktop_list_applications": "프로그램 확인",
}  # fmt: skip
PAGE = (480, 320, 960, 995)  # 문서가 보이는 자리. 촬영할 때 한글 창의 자리와 크기를 늘 같게 둔다
AHEAD = 1 / 30  # 커서와 단추의 기록이 화면보다 이만큼 늦다. 두 촬영에서 커서가 움직인 프레임을 견줘 잰 값이다
TARGETS = {"calculator": (170, 82), "hancom": (38, 36), "hwp.exe": (104, 38), "files": (0, 0)}


def won(n: int) -> str:
    return f"{n:,}원"


def short(n: int) -> str:
    """69만 원처럼. 만 원으로 떨어지지 않으면 다 적는다."""
    return f"{n // 10_000:,}만 원" if n % 10_000 == 0 else won(n)


def span(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m}분 {s}초" if m else f"{s}초"


def cost(calls: list[dict]) -> str:
    """장부에 적힌 금액. 답을 받은 호출에 금액이 없으면 지어내지 않는다."""
    if not calls or any(c["status"] == "SETTLED" and c.get("actual_micro") is None for c in calls):
        return "미확인"
    micro = sum(c.get("actual_micro") or 0 for c in calls)
    return f"${micro / 1_000_000:g}" if micro else "0원"


def args_of(row: dict) -> str:
    """모델이 실제로 보낸 인자. 화면에 들어가게 앞부분만 둔다."""
    raw = row["args"]
    got = json.loads(raw) if isinstance(raw, str) else raw
    if isinstance(got.get("keys"), str):  # Excel 의 정렬 기준도 keys 인데 그것은 목록이다
        return got["keys"].strip()
    for k in ("application", "name", "element_id"):
        if k in got:
            return str(got[k])
    if "rows" in got:
        return f"{len(got['rows'])}줄 × {len(got['rows'][0])}칸"
    for k, unit in (("paragraphs", "문단"), ("changes", "곳")):
        if k in got:
            return f"{len(got[k])}{unit}"
    return ""


def record(take: T.Take) -> Recording:
    log = take.log
    acts = []
    for r in log["tools"]:
        if r["status"] == "DENIED":
            continue  # 정책에 막힌 일은 화면에서 일어나지 않았다
        args = args_of(r)
        say = SAYS.get(args) or SAYS.get(r["tool"], r["tool"])
        say += " (실패)" if r["status"] == "FAILED" else ""
        acts.append(
            Action(E.ts(r["created_at"]), E.ts(r["updated_at"]), r["tool"], DOES.get(r["tool"], "VERIFYING"), say, args)
        )
    clicks, held = [], False
    for t, at, down, front, *_ in take.track:
        if down and not held:
            clicks.append(Click(t - AHEAD, at[0], at[1], front[0] if front else ""))
        held = down
    for i, a in enumerate(acts):
        hits = [c.at for c in clicks if a.at <= c.at <= a.end and c.app == "calculator"]
        if a.tool == "desktop_enter_keys" and len(hits) == len("".join(a.args.split())):
            acts[i] = replace(a, pressed=tuple(hits))
    codes = [(at, p.get("status"), p.get("code")) for at, ty, p in take.events if ty == "status"] + [(take.end, "", "")]
    until = lambda want: [(a, b) for (a, *was), (b, *_) in zip(codes, codes[1:], strict=False) if want(*was)]  # noqa: E731
    checks = [(c["name"], c["ok"]) for _, ty, p in take.events if ty == "verified" for c in p["checks"]]
    desk = T.Desktop(take, take.start)
    desk.p.kill()

    def shown(t: float) -> float:
        """화면을 멈춰 둔 동안 실제로 보이는 그림의 시각. 멈추기 직전이다."""
        while held := [a for a, b in desk.arrivals if a <= t < b]:
            t = min(held) - 1 / T.FPS
        return t

    def window(t: float) -> tuple[str, Any] | None:
        front = take.seen(shown(t))[2]
        return (front[0], tuple(front[1])) if front else None

    def caret(t: float) -> Any:
        c = take.seen(t)[3]
        front = take.seen(t)[2]
        ok = c and c[1] not in T.BAR and front and front[0] == "hancom" and T.wide(front[1])
        return tuple(c) if ok else None

    def look(t: float) -> Any:
        d = T.Desktop(take, shown(t))
        d.at(shown(t))  # 멈춘 동안 보일 그림을 먼저 읽어 둔다. 없으면 빈 판이 나온다
        d.close = d.p.kill
        return d

    return Recording(
        key=take.key, size=E.SRC, start=take.start, asked=take.asked, end=take.end, last=take.last_live,
        request=[s for s in take.goal.split("\n") if s.strip()], actions=acts, clicks=clicks,
        calls=[c[0] for c in take.calls], done=log["status"] == "COMPLETED", page=PAGE, targets=TARGETS,
        busy=until(lambda s, code: s == "RETRY_WAIT"), checking=until(lambda s, code: s == "VERIFYING"), checks=checks,
        cost=lambda t: cost([c for c in log["calls"] if E.ts(c["created_at"]) <= t]),
        cursor=lambda t: tuple(take.seen(t + AHEAD)[0]), caret=caret, typing=lambda t: tuple(c) if (c := take.typing(t)) else None,
        window=window, veils=lambda t: [tuple(r) for r in desk.hidden(t)], frozen=desk.arriving, open=look,
    )  # fmt: skip


def rows_of(marks: list) -> dict[str, tuple[str, int]]:
    """채점할 때 저장된 파일의 표에서 읽은 줄. {'교재': ('30명 × 5,000원', 150000)}"""
    out = {}
    for name, ok, seen in marks:
        if name.startswith("표: ") and ok and re.search(r"[\d,]{4,}$", seen):
            what = seen.split("|")
            out[name.removeprefix("표: ")] = (
                what[1].strip() if len(what) > 2 else "",
                int(re.sub(r"\D", "", seen.split()[-1])),
            )
    return out


def fields(takes: dict[str, T.Take], marks: dict[str, list]) -> dict[str, str]:
    """문구에 끼울 값. 채점을 통과한 값만 들어간다. 없는 값을 문구가 찾으면 만들기 전에 멈춘다."""
    out: dict[str, str] = {}
    graded = dict(zip(takes, ("원본", "수정본"), strict=False))
    tables = {}
    for name, take in takes.items():
        calls = take.log["calls"]
        out |= {
            f"{name}.time": span(take.end - take.asked),
            f"{name}.calls": f"{len(calls)}번",
            f"{name}.clicks": f"{sum(b[2] and not a[2] for a, b in zip(take.track, take.track[1:], strict=False))}번",
            f"{name}.cost": cost(calls),
            f"{name}.actions": f"{sum(r['status'] == 'DONE' for r in take.log['tools'])}번",
        }
        got = marks.get(graded[name], [])
        seen = {n: s for n, ok, s in got if ok}
        if "파일" in seen:
            out[f"{name}.file"] = seen["파일"].split(",")[0]
        if "내용: 인원" in seen:
            out[f"{name}.people"] = seen["내용: 인원"]
        tables[name] = rows_of(got)
        for k, (how, n) in tables[name].items():
            out |= {f"{name}.{k}": won(n), f"{name}.{k}.short": short(n)}
            if how:
                out[f"{name}.{k}.how"] = how
        if got:
            out[f"{name}.grade"] = f"{sum(ok for _, ok, _ in got)}/{len(got)}"
    calls = [c for t in takes.values() for c in t.log["calls"]]
    out |= {
        "all.time": span(sum(int(t.end - t.asked) for t in takes.values())),
        "all.calls": f"{len(calls)}번",
        "all.busy": f"{sum(c['status'] != 'SETTLED' for c in calls)}번",
        "all.cost": cost(calls),
        "all.tasks": {1: "한", 2: "두", 3: "세"}.get(len(takes), str(len(takes))) + " 작업",
    }
    if len(tables) > 1:
        a, b = list(tables.values())[:2]
        for k in a.keys() & b.keys():
            up = b[k][1] - a[k][1]
            out[f"diff.{k}"] = f"+{short(up)}" if up > 0 else f"-{short(-up)}" if up else "그대로"
            out[f"diff.{k}.short"] = short(abs(up))
        if up := [re.sub(r"\D", "", out.get(f"{n}.people", "")) for n in list(takes)[:2]]:
            if all(up):
                out["diff.people"] = f"{int(up[1]) - int(up[0])}명"
    return out


def stamp(folder: Path, stems: list[str]) -> str:
    """원본, 기록, 채점, 가림 코드의 지문. 하나라도 바뀌면 만들어 둔 조각을 쓰지 않는다."""
    h = hashlib.sha256()
    files = [folder / f"{s}{x}" for s in stems for x in ("_desktop.mkv", ".json")] + [folder / "grade.json"]
    files += [HERE / "timeline.py", HERE / "adapter.py", Path(T.C.__file__), Path(E.__file__)]
    for p in files:
        h.update(p.read_bytes() if p.exists() else b"-")
    return h.hexdigest()


def load(source: dict[str, Any], base: Path) -> Material:
    root = (base / source["folder"]).resolve()
    shots = [root] if list(root.glob("film_*_take*.json")) else [p for p in sorted(root.glob("*")) if list(p.glob("film_*_take*.json"))]  # fmt: skip
    if not shots:
        raise LookupError(f"녹화한 것이 없습니다: {source['folder']}")
    folder = shots[-1]
    T.use(folder)
    found = {s.split("_")[1]: s for s in T.stems(folder)}
    if lost := [k for k in source["takes"].values() if k not in found]:
        raise LookupError(f"끝까지 마친 촬영이 없습니다: {', '.join(lost)}")
    stems = {name: found[k] for name, k in source["takes"].items()}
    takes, veils = {name: T.Take(s) for name, s in stems.items()}, {s: stamp(folder, [s]) for s in stems.values()}
    p = folder / "grade.json"
    marks = json.loads(p.read_text("utf-8")) if p.exists() else {}
    grades = {k: (sum(ok for _, ok, _ in v), len(v), [n for n, ok, _ in v if not ok]) for k, v in marks.items()}
    seen = lambda take, size: T.Desktop(take, take.start, size)  # noqa: E731
    return Material(
        takes={name: replace(record(t), seal=veils[stems[name]]) for name, t in takes.items()},
        fields=fields(takes, marks),
        stamp=stamp(folder, list(stems.values())),
        grades=grades,
        veils=veils,
        check=lambda names: [T.C.check(s, seen) for s in names],
    )
