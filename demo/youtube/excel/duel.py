# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""Excel 비교 시험의 녹화와 결과를 filmkit 이 읽는 모양으로 옮긴다. 2편의 어댑터다.

- 결과는 demo/benchmark/xl_report.py 가 만든 results.json 의 독립 과제(E)에서만 읽는다. 예비(T)와 연속 업무(F)는 섞지 않는다.
- 견주는 값은 모든 모델이 함께 마친 과제만 센다. 무효는 빠지고, 하지 않은 과제는 0이 아니라 '하지 않음'이다.
- 여덟 과제를 모두 마친 모델이 둘 이상이면 합계는 그들끼리 견준다. 일부만 한 모델은 몇 개를 했는지만 적고,
  모두가 한 과제만 모은 값(same)에서 함께 견준다.
- 촬영 이름은 '모델 ID.과제'다. 'any.과제'는 요청문처럼 모두 같은 것을 보일 때 쓴다.
"""

import datetime as dt
import hashlib
import inspect
import json
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from itertools import groupby
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [p for p in (str(HERE.parent / "hancom"), str(HERE.parent)) if p not in sys.path]
import adapter as A  # noqa: E402, N812
from filmkit.record import Material, Recording, Rival, Score, Versus  # noqa: E402

T, E = A.T, A.E
NONE, SKIPPED = "미측정", "하지 않음"
NAMES = {  # 보는 사람은 과제 번호를 모른다. 보고서(xl_cases.NAMES)와 같은 차례다
    "E1": "데이터 정리", "E2A": "계산 열", "E2B": "분석 표", "E3A": "대시보드", "E3B": "차트", "E4A": "자료 추가", "E4B": "감소 상품", "E5": "오류 복구",
}  # fmt: skip
ROUNDS = {"one": ("E1", "E2A"), "two": ("E2B", "E3A", "E3B"), "three": ("E4A", "E4B", "E5")}  # 영상의 대결 셋
WHY = {  # 실패를 모두 모델의 탓으로 적지 않는다. 한도에 걸린 것, 답이 틀린 것, 프로그램의 문제를 가른다
    "limit": ("한도에 걸려 끝남", ("호출 한도 초과", "입력 길이 한도 초과", "시간 제한 초과")),
    "wrong": ("답이 틀림", ("모델의 판단 오류", "계산 오류", "도구 호출 형식 오류", "화면 상태 오인식", "저장 실패")),
    "tool": ("프로그램, 서버, 그 밖", ("프로그램 조작 실패", "네트워크 오류", "API 서버 오류", "CAVLET 실행기 자체 오류", "그 밖")),
}  # fmt: skip
SLOW, QUICK = 60, 10  # 답 하나가 이보다 오래 걸리면 오래 걸린 답, 이 안에 오면 빠른 답으로 센다(초)
DOES = {"excel_read": "VERIFYING", "excel_write": "TYPING"}  # 나머지 Excel 도구는 조작이다
SAYS = {
    "excel_open": "통합 문서 열기", "excel_read": "표를 글로 읽기", "excel_write": "값과 수식 쓰기", "excel_format": "서식 맞추기", "excel_chart": "차트 만들기",
    "excel_sheet": "시트 다루기", "excel_rows": "줄과 열 다루기", "excel_save": "새 파일로 저장", "excel_sort": "정렬하기", "excel_filter": "걸러 보기", "excel_copy": "칸 복사",
    "excel_condition": "조건부 서식 넣기", "desktop_launch_application": "프로그램 열기", "desktop_list_applications": "프로그램 확인", "desktop_invoke_element": "화면에서 누르기",
}  # fmt: skip
WIDE = 1800  # Excel 의 본 창. 대화상자는 이보다 좁다
START = 0.9  # Excel 의 창이 뜨고 이만큼은 직전 화면에 멈춰 둔다. 계정 이름은 가림막보다 먼저 그려질 수 있다


# ── 결과 → 지표와 문구 ───────────────────────────────────────


def money(micro: float | None) -> str:
    return NONE if micro is None else "$0" if not micro else f"${micro / 1e6:.4f}"


def span(sec: float | None) -> str:
    return NONE if sec is None else A.span(round(sec))


def times(n: float | None) -> str:
    return NONE if n is None else f"{n:g}번"


def finished(d: dict[str, Any], take: int) -> dict[tuple[str, str], dict[str, Any]]:
    return {(r["model"], r["case"]): r for r in d["sets"]["E"]["runs"] if r["take"] == take and r["state"] in ("통과", "실패")}


def shared(d: dict[str, Any], take: int) -> tuple[set[str], dict[str, int]]:
    """합계에 넣을 과제와, 그 가운데 일부만 해서 합계에서 빠지는 모델(모델 → 한 과제 수)."""
    runs, models = finished(d, take), [m["id"] for m in d["sets"]["E"]["models"]]
    did = {m: {c for x, c in runs if x == m} for m in models}
    if sum(did[m] == set(NAMES) for m in models) >= 2:
        return set(NAMES), {m: len(did[m]) for m in models if did[m] != set(NAMES)}
    both = {t.split()[0] for t in d["sets"]["E"]["together"]["tests"] if t.endswith(f" {take}회차")}
    if not both:
        raise LookupError("모든 모델이 함께 마친 과제가 없어 견주는 영상을 만들 수 없습니다.")
    return both, {}


def versus(d: dict[str, Any], take: int) -> Versus:
    mine = d["sets"]["E"]
    both, _ = shared(d, take)
    models, runs = mine["models"], finished(d, take)

    def some(n: int) -> Score:
        return Score(f"{n}개만 시험" if n else SKIPPED)

    def total(key: str, say: Any, cases: Any = both) -> dict[str, Score]:
        out = {}
        for m in models:
            got = [runs[m["id"], c].get(key) for c in sorted(cases) if (m["id"], c) in runs]
            ok = len(got) == len(cases) and all(v is not None for v in got)
            out[m["id"]] = Score(say(sum(got)), sum(got)) if ok else Score(NONE) if len(got) == len(cases) else some(len(got))
        return out

    def part(ok: str, every: str, cases: Any = both) -> dict[str, Score]:
        out = {}
        for m in models:
            got = [runs[m["id"], c] for c in sorted(cases) if (m["id"], c) in runs]
            a, b = (sum(int(r[k]) if k else 1 for r in got) for k in (ok, every))
            out[m["id"]] = Score(f"{a}/{b}", a, whole=b) if b and len(got) == len(cases) else some(len(got))
        return out

    out = {
        "pass": ("통과한 과제", part("ok", "")), "core": ("자동 채점 항목", part("core_ok", "core_all")), "looks": ("모양 항목", part("looks_ok", "looks_all")),
        "time": ("걸린 시간 합계", total("felt_s", span)), "wait": ("모델의 답을 기다린 시간", total("model_s", span)), "hands": ("Excel을 움직인 시간", total("ui_s", span)),
        "calls": ("모델 호출 합계", total("calls", times)), "cost": ("API 비용 합계", total("cost_micro", money)), "healed": ("스스로 고친 일", total("healed", times)),
    }  # fmt: skip
    for name, (called_, group) in WHY.items():
        lost = {m["id"]: [r for c in both if (r := runs.get((m["id"], c)))] for m in models}
        out[f"why.{name}"] = (called_, {
            m: Score(f"{n}건", n) if len(rows) == len(both) else some(len(rows))
            for m, rows in lost.items() for n in [sum(not r["ok"] and r["cause"] in group for r in rows)]
        })  # fmt: skip
    for name, cases in ROUNDS.items():
        done = [c for c in cases if c in both]
        out[f"{name}.pass"] = ("통과한 과제", part("ok", "", done))
        out[f"{name}.core"] = ("자동 채점 항목", part("core_ok", "core_all", done))
        out[f"{name}.time"] = ("걸린 시간", total("felt_s", span, done) if done else {m["id"]: Score(SKIPPED) for m in models})
    same = {c for c in both if all((m["id"], c) in runs for m in models)}  # 모두가 한 과제. 일부만 한 모델도 여기서는 견준다
    if same:
        out["same.pass"] = ("통과한 과제", part("ok", "", same))
        out["same.core"] = ("자동 채점 항목", part("core_ok", "core_all", same))
        for name, called, key, say in (("time", "걸린 시간", "felt_s", span), ("calls", "모델 호출", "calls", times), ("cost", "API 비용", "cost_micro", money)):
            out[f"same.{name}"] = (called, total(key, say, same))
    for c, called in NAMES.items():
        row = {}
        for m in models:
            r = runs.get((m["id"], c))
            row[m["id"]] = Score(f"{'통과' if r['ok'] else '실패'} {r['core_ok']}/{r['core_all']}", r["core_ok"], whole=r["core_all"]) if r else Score(SKIPPED)
        out[f"{c}.core"] = (called, row)
    for p in d["points"]:  # 일곱 갈래를 모두 쟀을 때만 합계가 있다
        if p["take"] == take and p["total"] is not None:
            out.setdefault("points", ("100점 평가표", {m["id"]: Score(NONE) for m in models}))[1][p["model"]] = Score(f"{p['total']:g}점", p["total"])
    absent = {f"{r['model']}.{r['case']}": "이 과제는 하지 않았습니다" if r["state"] == "미실행" else "환경 문제로 무효가 된 시험입니다" for r in mine["runs"] if r["take"] == take and r["state"] in ("미실행", "무효")}
    return Versus([Rival(m["id"], m["label"], m["color"]) for m in models], out, {k: v for k, v in absent.items() if tuple(k.rsplit(".", 1)) not in runs})


def bare(name: str) -> str:
    return re.sub(r" [0-9.]+$", "", name)


def short(name: str) -> str:
    """해설은 버전 숫자를 빼고 부른다."""
    return bare(name).replace("K-EXAONE", "엑사원")


def topic(name: str) -> str:
    """은/는을 붙인다. 영어 이름은 모음으로 끝나면 받침이 없는 것으로 본다."""
    end = name[-1]
    closed = (ord(end) - ord("가")) % 28 if "가" <= end <= "힣" else end.lower() not in "aeiouy"
    return name + ("은" if closed else "는")


def passed(rows: list[tuple[str, Score]]) -> str:
    """통과한 수를 말이 되는 문장으로. 하나도 통과하지 못한 모델은 '0개'라고 읽지 않는다."""
    out = []
    for none, group in groupby(rows, key=lambda r: not r[1].value):
        names = [topic(n) + ("" if none else f" {s.value:g}개") for n, s in group]
        out.append(", ".join(names) + (" 하나도 통과하지 못했" if none else "를 통과했"))
    return "고, ".join(out) + "습니다"


def about(sec: float) -> str:
    """소리 내어 읽을 어림. 1분 반부터는 분으로 말한다."""
    return f"약 {sec:.0f}초" if sec < 90 else f"약 {sec / 60:.0f}분"


def reasons(runs: list[dict[str, Any]]) -> list[tuple[str, int]]:
    """실패한 까닭과 건수. 많은 것부터."""
    return Counter(r["cause"] for r in runs if not r["ok"]).most_common()


def fields(d: dict[str, Any], v: Versus, take: int, replies: dict[str, list[float]] | None = None) -> dict[str, str]:
    """문구에 끼울 값. 결론도 미리 적지 않고 결과에서 만든다. replies 는 모델마다 답 하나하나에 걸린 시간(초)이다."""
    both, partly = shared(d, take)
    runs = list(finished(d, take).values())
    whole = [r for r in v.rivals if r.id not in partly]
    apart = "".join(f" ({r.name}, {partly[r.id]}개만)" for r in v.rivals if r.id in partly)

    def say(key: str, f: Any, end: str) -> str:
        """소리 내어 읽을 줄. 일부만 한 모델은 합계와 나란히 읽지 않는다."""
        return ", ".join(f"{topic(short(r.name))} {f(v.metrics[key][1][r.id])}" for r in whole) + end

    def won(key: str, total: bool = False) -> str:
        """통과한 수. 과제를 다 하지 않은 모델은 견주지 않고 따로 말한다."""
        scores = v.metrics[key][1]
        did = [(short(r.name), scores[r.id]) for r in v.rivals if scores[r.id].value is not None]
        out = [passed(did)] if did else []
        if did and key != "same.pass":
            out[0] = f"과제 {max(s.whole for _, s in did)}개 가운데 {out[0]}"
        for r in v.rivals:
            if scores[r.id].value is None:
                some = re.match(r"(\d+)개만", scores[r.id].text)
                out.append(f"{topic(short(r.name))} {some[1]}개만 시험{'해서 합계에서 뺐' if total else '했'}습니다" if some else f"{topic(short(r.name))} 시험하지 않았습니다")
        return ". ".join(out)

    each = lambda key: ", ".join(f"{r.name}: {v.metrics[key][1][r.id].text}" for r in v.rivals)  # noqa: E731
    plain = lambda s: s.text  # noqa: E731
    out = {
        "rivals": ", ".join(r.name for r in v.rivals), "count": {2: "두", 3: "세"}.get(len(v.rivals), str(len(v.rivals))), "tasks": str(len(both)),
        "few": f"{len(whole)}개 모델이 똑같이 한 과제 {len(both)}개를 한 번씩 한 결과입니다{apart}. 늘 이렇다는 뜻이 아닙니다",
        "date": d["made"][:10], "grader": d["grader"].split("-")[0],
        "limit": "·".join(f"{c}번" for c in sorted({r["cap"] for r in runs if r.get("cap")})) or NONE,
        "say.pass": won("pass", True), "say.time": say("time", plain, "가 걸렸습니다"), "say.wait": say("wait", plain, "입니다"),
        "say.core": say("core", lambda s: f"{s.value:g}개", "가 맞았습니다"), "core.all": next((f"{s.whole}개" for s in v.metrics["core"][1].values() if s.whole), NONE),
        "say.cost": say("cost", lambda s: spoken(s.value), "입니다"),
    }  # fmt: skip
    for key in ("pass", "core", "time", "calls", "cost", "healed"):
        out[f"fact.{key}"] = each(key)
    for name in (*ROUNDS, *(("same",) if "same.pass" in v.metrics else ())):
        out[f"say.{name}"] = won(f"{name}.pass")
    out["same"] = str(next(iter(v.metrics["same.pass"][1].values())).whole) if "same.pass" in v.metrics else "0"
    listed = lambda rows: ", ".join(f"{k} {n}건" for k, n in reasons(rows)) or "없음"  # noqa: E731
    most = []
    for r in v.rivals:
        for key in ("pass", "core", "time", "wait", "hands", "calls", "cost"):
            out[f"{r.id}.{key}"] = v.metrics[key][1][r.id].text
        mine = [x for x in runs if x["model"] == r.id]
        n = v.metrics["pass"][1][r.id]
        out[f"{r.id}.pass.n"] = n.text if n.value is None else f"{n.value:g}개"
        out[f"{r.id}.pass.said"] = f"{n.text}했습니다" if n.value is None else f"{n.value:g}개를 통과했습니다" if n.value else "하나도 통과하지 못했습니다"
        out[f"{r.id}.done"], out[f"{r.id}.why"] = f"{len(mine)}개", listed(mine)
        if (found := reasons(mine)) and (len(found) == 1 or found[0][1] > found[1][1]):
            most.append(f"{topic(short(r.name))} {found[0][0]}가 {found[0][1]}건")
        for key, name in (("time", "felt_s"), ("wait", "model_s"), ("hands", "ui_s")):
            if mine and all(x.get(name) is not None for x in mine):
                out[f"{r.id}.{key}.about"] = about(sum(x[name] for x in mine))
        took = (replies or {}).get(r.id, [])
        if took and len(took) == sum(x["calls"] or 0 for x in mine):
            slow = [s for s in took if s >= SLOW]
            out[f"{r.id}.slow"], out[f"{r.id}.quick"] = f"{len(slow)}번", f"{sum(s < QUICK for s in took)}번"
            out[f"{r.id}.slow.share"] = f"{sum(slow) / sum(took):.0%}".replace("%", "퍼센트")
    out["done"] = ", ".join(f"{bare(r.name)} {out[f'{r.id}.done']}" for r in v.rivals)
    out["slow.over"], out["quick.under"] = about(SLOW).removeprefix("약 ").replace("60초", "1분"), f"{QUICK}초"
    out["say.why"] = ", ".join(most) + "으로 가장 많았습니다" if most else "실패한 까닭은 모두 달랐습니다"
    out["causes"] = listed(runs)
    return out


def spoken(micro: float | None) -> str:
    """비용을 소리 내어 읽을 말로. 2센트처럼."""
    if micro is None:
        return "재지 못했습니다"
    cents = micro / 1e4
    if (whole := round(cents)) >= 100:
        return f"약 {whole // 100}달러" + (f" {whole % 100}센트" if whole % 100 else "")
    return "0달러" if not micro else f"약 {cents:.0f}센트" if cents >= 2 else f"약 {cents:.1f}센트"


# ── 기록 → 촬영 ──────────────────────────────────────────────


def called(tool: str) -> str:
    """화면에 적는 도구의 이름. 모르는 도구라도 영어 이름을 그대로 내보내지 않는다."""
    return SAYS.get(tool, "화면 다루기")


def sent(row: dict[str, Any]) -> str:
    """모델이 보낸 것 가운데 화면에 적을 것. 식이 있으면 그대로 보인다."""
    raw = row["args"]
    got = json.loads(raw) if isinstance(raw, str) else raw
    if row["tool"] == "excel_write":
        cells = [c for b in got.get("blocks", []) for line in b["values"] for c in line]
        return "\n".join(dict.fromkeys(str(c) for c in cells if str(c).startswith("="))) or f"{len(cells)}칸"
    for k in ("name", "title", "sheet"):
        if isinstance(got.get(k), str):
            return got[k]
    return ""


class Some:
    """고른 프레임만 나오는 통로. 사이의 것은 받지 않고 세기만 한다."""

    def __init__(self, pipe: Any, keep: set[int]) -> None:
        self.pipe, self.keep, self.n, self.raw = pipe, keep, -1, b""

    def read(self, size: int) -> bytes:
        self.n += 1
        if self.n in self.keep:
            self.raw = self.pipe.read(size)
            if not self.n and len(self.raw) < size:
                raise LookupError("녹화를 읽지 못했습니다.")
        return self.raw


def either(said: list[str]) -> str:
    """ffmpeg 의 식은 깊이에 한도가 있다. 둘씩 묶어 얕게 만든다."""
    return said[0] if len(said) == 1 else f"({either(said[: len(said) // 2])}+{either(said[len(said) // 2 :])})"


class Desktop(T.Desktop):
    """Excel 의 창이 뜨는 동안은 직전 화면에 멈춰 둔다. 계정 이름의 자리는 창이 뜬 뒤에야 기록된다."""

    def __init__(self, take: T.Take, start: float, size: tuple[int, int] | None = None) -> None:
        super().__init__(take, start, size or E.SRC)

    def only(self, times: list[float]) -> None:
        """볼 시각을 미리 알면 그 프레임만 받는다. 날것 한 장이 11MB 라, 배속 장면은 버릴 것까지 받느라 대부분의 시간을 썼다.

        프레임은 전과 똑같이 1초에 30장으로 편 뒤에 고르므로, 그림은 모두 받았을 때와 같다.
        """
        skip = self.n + 1  # 첫 장은 늘 받는다. 읽기는 그 장부터 센다
        want = {0} | {n for t in times if (n := self.place(t) - skip) > 0}
        if len(want) * 2 > max(want):  # 거의 다 보는 장면은 그대로 읽는 편이 빠르다
            self.close = self.p.kill
            return
        self.p.kill()
        cmd = self.p.args[:-1] + ["-bsf:v", "noise=drop='not(" + either([f"eq(n,{n})" for n in sorted(want)]) + ")'", "-"]
        self.p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
        self.p.stdout = Some(self.p.stdout, want)
        self.known, self.close = {n + skip for n in want}, self.p.kill

    def place(self, t: float) -> int:
        """그 시각의 프레임 번호. edit.py 의 at 과 같은 셈이다."""
        return int((min(t, self.take.last_live) - self.take.start) * T.FPS)

    def at(self, t: float) -> Any:
        if (known := getattr(self, "known", None)) and 0 <= (n := self.place(t)) and n not in known:
            raise LookupError("미리 적지 않은 때의 화면을 찾았습니다.")
        return super().at(t)

    def setup(self, take: T.Take, size: tuple[int, int]) -> None:
        # Excel 은 화면을 꽉 채운다. cut.py 는 그런 창을 투명한 것으로 보므로, Excel 뒤로 들어간 목록은 여기서 먼저 뺀다
        track = take.log.get("track") or []
        full = {tuple(r[3][1]) for r in track if r[3] and r[3][0] == "excel" and r[3][1][2] > WIDE}
        behind = lambda over: any(tuple(o) in full for o in over)  # noqa: E731
        take.log = take.log | {"covers": [[t, [[r, over] for r, over in rows if not behind(over)]] for t, rows in take.log["covers"]]}
        super().setup(take, size)
        on = [bool(r[3]) and r[3][0] == "excel" and r[3][1][2] > WIDE for r in track]
        seen = False
        for r, now in zip(track, on, strict=True):
            if now and not seen:
                self.arrivals.append((r[0] - T.C.SPAN, r[0] + START))
            seen = seen or now


def unseen(folder: Path, stem: str) -> str:
    """녹화 하나의 모든 프레임에서 가림을 본다."""
    T.use(folder)
    E.SRC = tuple(json.loads((folder / f"{stem}.json").read_text("utf-8"))["size"])
    T.EDGE = E.SRC[0]
    return T.C.check(stem, lambda t, size: Desktop(t, t.start, size))


def veiled(folder: Path, stems: list[str]) -> list[str]:
    """본시험의 녹화는 모두 한 시간이 넘는다. 녹화마다 따로 도는 프로세스로, 큰 것부터 나눠 본다. 결과는 받은 차례대로다."""

    def one(stem: str) -> str:
        r = subprocess.run([sys.executable, "-X", "utf8", __file__, folder, stem], capture_output=True, text=True, encoding="utf-8")
        if r.returncode:
            raise SystemExit(r.stderr.strip().splitlines()[-1])
        return r.stdout.strip()

    with ThreadPoolExecutor(3) as pool:
        order = sorted(stems, key=lambda s: -(folder / f"{s}_desktop.mkv").stat().st_size)
        said = dict(zip(order, pool.map(one, order), strict=True))
    return [said[s] for s in stems]


def followed(take: T.Take, rec: Recording) -> Recording:
    """카메라가 따라갈 것만 바꾼다. 가림과는 상관이 없어서 record 에 넣지 않는다. 거기에 넣으면 지문이 바뀌어 가림 확인과 3D 를 모두 다시 한다."""
    take.typed = cells(take.typed)

    def window(t: float) -> Any:
        front = rec.window(t)  # 대화상자는 기록에 excel.exe 로 남는다. 같은 프로그램의 창이다
        return ("excel", front[1]) if front and front[0] == "excel.exe" else front

    return replace(rec, window=window)


def cells(carets: list[tuple[float, Any]]) -> list[tuple[float, Any]]:
    """글자 커서의 자리를 그 칸에서 글을 시작한 자리로 바꾼다. 긴 수식의 끝을 쫓으면 카메라가 좌우로 오간다."""
    out: list[tuple[float, Any]] = []
    was: Any = None
    for t, c in carets:
        new = not was or c[1] != was[1] or c[0] < was[0]  # 다른 줄이거나 왼쪽으로 돌아왔으면 새로 쓰는 칸이다
        out.append((t, c if new else out[-1][1]))
        was = c
    return out


def record(take: T.Take) -> Recording:
    """한글의 기록과 같은 모양이라 그쪽 것을 쓰고, 글자 커서와 도구의 말만 Excel 의 것으로 바꾼다."""
    take.typed = [(r[0], r[4]) for r in take.track if r[4] and r[3] and r[3][0] == "excel"]
    was, T.Desktop = T.Desktop, Desktop
    try:
        rec = A.record(take)
    finally:
        T.Desktop = was
    rows = [r for r in take.log["tools"] if r["status"] != "DENIED"]
    acts = [
        replace(a, state=DOES.get(a.tool, "EXECUTING"), text=called(a.tool) + (" (실패)" if r["status"] == "FAILED" else ""), args=sent(r))
        for a, r in zip(rec.actions, rows, strict=True)
    ]  # fmt: skip

    def caret(t: float) -> Any:
        _, _, front, c = take.seen(t)
        return tuple(c) if c and front and front[0] == "excel" else None

    def look(t: float) -> Any:
        d = Desktop(take, t)
        d.close = d.p.kill
        return d

    return replace(rec, actions=acts, page=None, targets={}, caret=caret, open=look)


def papers(folder: Path, names: dict[str, str]) -> dict[str, list[list[str]]]:
    """받은 기준 파일에서 시트의 앞부분을 읽는다. 3D 의 표가 지어낸 것이 되지 않게 한다."""
    import openpyxl  # noqa: PLC0415

    out = {}
    for sheet, file in names.items():
        book = openpyxl.load_workbook(folder / file, read_only=True)
        rows = [[told(v) for v in row] for row in book[sheet].iter_rows(max_row=24, values_only=True)]
        book.close()
        wide = max(i + 1 for row in rows for i, v in enumerate(row) if v)
        out[sheet] = [row[: min(wide, 7)] for row in rows]
    return out


def facts(folder: Path, take: int) -> dict[str, str]:
    """과제에 쓴 자료의 크기. 기준 파일과, 고장 낸 자리의 목록에서 센다. 모델에게는 몇 군데인지 알려 주지 않았다."""
    import openpyxl  # noqa: PLC0415

    sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "backend")) if p not in sys.path]
    from demo.benchmark import xl_data as X  # noqa: PLC0415, N812

    def rows(file: str, sheet: str) -> int:
        book = openpyxl.load_workbook(folder / file, read_only=True)
        n = sum(1 for r in book[sheet].iter_rows(min_row=2, values_only=True) if any(v is not None for v in r))
        book.close()
        return n

    raw, clean = rows("매출원본.xlsx", "매출원장"), rows("매출_정리.xlsx", "정리데이터")
    d = X.make("본시험", take)
    return {
        "data.raw": f"{raw:,}", "data.clean": f"{clean:,}", "data.bad": f"{raw - clean:,}", "data.products": str(rows("매출원본.xlsx", "상품정보")),
        "data.people": str(rows("매출원본.xlsx", "담당자정보")), "data.added": str(len(d.added)), "data.flaws": str(len(X.flaws(d).flaws)),
    }  # fmt: skip


def unlike(d: dict[str, Any]) -> str:
    """공개한 보고서의 표가 영상이 읽은 결과와 같은지. 같으면 빈 글."""
    sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "backend")) if p not in sys.path]
    from demo.benchmark import xl_report as X  # noqa: PLC0415, N812

    if X.markdown(d, "###") in X.DOC.read_text("utf-8"):
        return ""
    return f"{X.DOC.name}의 표가 영상이 읽은 결과와 다릅니다. excel-benchmark.ps1 -Report -Real -Publish 로 보고서를 다시 만들어 주세요."


def uneven(d: dict[str, Any]) -> str:
    """세 모델의 조건 가운데 하나 다른 것. 보고서와 같은 말을 쓰고 과제는 이름으로 부른다."""
    from demo.benchmark import xl_report  # noqa: PLC0415 (길은 facts 가 열어 둔다)

    said = xl_report.length({"runs": d["sets"]["E"]["runs"]})
    return re.sub(r" (E\d[AB]?)\b", lambda m: f" '{NAMES[m[1]]}'", said).rstrip(".")


def room(v: Versus) -> dict[str, str]:
    """모델마다 호출 하나에 담을 수 있는 입력의 길이. 시험에 쓴 앱의 설정에서 읽는다."""
    from app.core.config import Config  # noqa: PLC0415 (길은 facts 가 열어 둔다)

    paid, free = (Config.model_fields[k].default for k in ("max_input_tokens", "exaone_max_input_tokens"))
    each = {r.id: paid if r.id.startswith("claude") else free for r in v.rivals}
    mine = dict.fromkeys(("Claude" if r.id.startswith("claude") else bare(r.name), each[r.id]) for r in v.rivals)
    big = ", ".join(f"{k} {f'{n // 10_000}만' if n % 10_000 == 0 else f'{n:,}'}" for k, n in mine)
    return {f"{k}.input": f"{n:,}토큰" for k, n in each.items()} | {"inputs": ", ".join(f"{k} {n:,}토큰" for k, n in mine), "inputs.big": f"{big} 토큰"}


def told(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, dt.datetime | dt.date):
        return f"{v:%Y-%m-%d}"
    return f"{v:,}" if isinstance(v, int) else f"{v:g}" if isinstance(v, float) else str(v)


def named(rec: Recording, run: dict[str, Any]) -> Recording:
    said = "통과" if run["ok"] else f"실패: {run['cause']}"
    return replace(rec, key=f"{run['model']}.{run['case']}", verdict=said, passed=run["ok"])


def load(source: dict[str, Any], base: Path) -> Material:
    take = int(source.get("take", 1))
    folder, told_, files = ((base / source[k]).resolve() for k in ("folder", "results", "files"))
    if not told_.exists():
        raise LookupError("비교 시험의 결과가 없습니다. 시험을 마친 뒤 scripts\\excel-benchmark.ps1 -Report -Real 을 먼저 돌려 주세요.")
    d = json.loads(told_.read_text("utf-8"))
    if d["kind"] != "live":
        raise LookupError("모의 시험의 결과로는 영상을 만들지 않습니다.")
    if len(d["builds"]) != 1:
        raise LookupError("서로 다른 앱 코드로 한 시험이 섞여 있습니다.")
    v = versus(d, take)
    notes = {p.stem: json.loads(p.read_text("utf-8")) for p in folder.glob("film_E*_take*.json")}
    films = {n["task"]: stem for stem, n in notes.items()}
    T.use(folder)
    code = "".join(map(inspect.getsource, (Desktop.__init__, Desktop.setup, unseen, record))) + repr((WIDE, START))
    takes, veils = {}, {}
    for run in d["sets"]["E"]["runs"]:
        if run["take"] != take or run["state"] not in ("통과", "실패"):
            continue
        key = f"{run['model']}.{run['case']}"
        if not (stem := films.get(run["task"])) or notes[stem]["desktop_start"] is None:
            v.absent[key] = "녹화가 끊겨 보일 화면이 없습니다"
            continue
        E.SRC = tuple(notes[stem]["size"])
        T.EDGE = E.SRC[0]  # 한글 촬영과 달리 화면을 통째로 쓴다
        try:
            rec = named(followed(shot := T.Take(stem), record(shot)), run)
        except SystemExit:  # 비서의 것이 아닌 창이 찍힌 촬영은 쓰지 않는다
            v.absent[key] = "다른 창이 찍혀 화면을 쓰지 않습니다"
            continue
        # 녹화마다 제 지문을 갖는다. 녹화가 늘거나 문구를 고쳐도 가림 검사와 3D 프레임을 다시 하지 않는다
        veils[stem] = hashlib.sha256((A.stamp(folder, [stem]) + code).encode()).hexdigest()
        takes[key] = replace(rec, seal=veils[stem])
    if not takes:
        raise LookupError(f"{take}회차의 녹화가 하나도 없습니다: {source['folder']}")
    first: dict[str, Recording] = {}
    for key, rec in takes.items():  # 'any.과제' 는 통과한 것 가운데 모델의 차례가 앞선 것. 없으면 그냥 앞선 것
        name = f"any.{key.rsplit('.', 1)[1]}"
        if name not in first or rec.passed and not first[name].passed:
            first[name] = rec
    replies: dict[str, list[float]] = {}
    for run in finished(d, take).values():
        if run["task"] in films:
            replies.setdefault(run["model"], []).extend(c["latency_ms"] / 1000 for c in notes[films[run["task"]]]["calls"] if c["latency_ms"])
    return Material(takes=takes | first, fields=fields(d, v, take, replies) | facts(files, take) | {"uneven": uneven(d)} | room(v), stamp="", veils=veils, versus=v, papers=papers(files, source["sheets"]), check=lambda names: veiled(folder, names), unlike=lambda: unlike(d))  # fmt: skip


if __name__ == "__main__":  # veiled 가 부른다
    print(unseen(Path(sys.argv[1]), sys.argv[2]))
