# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""지난 시험의 대화를 지금 코드의 표현으로 다시 적어, 모델에 보내는 글이 얼마나 줄었는지 잰다. 모델을 부르지 않고 PC 도 움직이지 않는다.

사용법: .venv\\Scripts\\python.exe demo\\benchmark\\replay.py <기록 폴더> --before <고치기 전 체크아웃> [--db <작업 기록 DB>] [--json 파일]

바이트는 잰 값이다. 토큰은 같은 기록의 실제 토큰 수에 맞춘 식으로 바꾼 어림이다. 호출은 헛돈 것 가운데 이번에 까닭을 없앤 것을 셀 뿐이다.
모델이 정말 덜 부르는지는 실제로 다시 시험해야 안다.
"""

import argparse
import inspect
import json
import sqlite3
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
Row = dict[str, Any]
GOAL = "엑셀 통합 문서 매출.xlsx 를 고쳐 줘"  # 도구를 고를 때 보는 목표. 본시험의 과제도 모두 Excel 만 말한다
LOOKING = {"desktop_launch_application", "desktop_invoke_element"}


def size(o: Any) -> int:
    return len((o if isinstance(o, str) else json.dumps(o, ensure_ascii=False)).encode())


def fixed() -> int:
    """부를 때마다 처음에 붙는 지시문과 도구 정의."""
    from app.agents import prompts
    from app.tools import registry

    tools = registry.for_task("work", ["gui"], "accessibility", "windows", GOAL)
    more = {"tools": tools} if "tools" in inspect.signature(prompts.work).parameters else {}
    return size(prompts.work("accessibility", "windows", 12, **more)) + size(registry.definitions(tools))


def elsewhere(checkout: Path) -> int:
    """다른 체크아웃의 코드로 잰 값."""
    code = f"from typing import Any\nimport inspect, json, sys\nsys.path.insert(0, '.')\nGOAL = {GOAL!r}\n"
    code += f"{inspect.getsource(size)}\n{inspect.getsource(fixed)}\nprint(fixed())"
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, check=True, cwd=checkout / "backend")
    return int(done.stdout)


def slim(name: str, r: Row) -> Row:
    """그때의 도구 결과를 지금의 표현으로. 모델이 아는 것은 그대로여야 한다."""
    from app.tools import desktop

    r = {k: v for k, v in r.items() if (k, v) != ("error_code", None)}
    if r.get("state"):
        r["state"] = desktop._public(r["state"])
    if name == "desktop_list_applications":  # 문서 이름을 알려 주는 몫으로 하나를 넣어 셈한다
        r["applications"] = [
            {k: v for k, v in a.items() if k != "about"} | ({"documents": ["매출_대시보드.xlsx"]} if a["application"] == "excel" else {})
            for a in r.get("applications", [])
        ]
    return r


def turns(messages: list[Row], now: bool) -> list[tuple[int, int]]:
    """호출마다 그때까지 쌓여 함께 보낸 (도구 결과, 그 밖) 바이트."""
    out, names, result, other = [], {}, 0, 0
    for m in messages:
        if m["role"] == "assistant":
            out.append((result, other))
        for b in m["content"] if isinstance(m["content"], list) else [m["content"]]:
            if isinstance(b, dict) and b["type"] == "tool_use":
                names[b["id"]] = b["name"]
            if isinstance(b, dict) and b["type"] == "tool_result":
                text = b["content"][0]["text"]
                if now and text.startswith("{"):
                    text = json.dumps(slim(names[b["tool_use_id"]], json.loads(text)), ensure_ascii=False)
                result += size({**b, "content": [{"type": "text", "text": text}]})
            else:
                other += size(b)
    return out


def idle(messages: list[Row], calls: list[Row]) -> Counter[str]:
    """헛돈 호출 가운데 이번에 까닭을 없앤 것."""
    out: Counter[str] = Counter()
    done = {
        b["tool_use_id"]: json.loads(b["content"][0]["text"])
        for m in messages if isinstance(m["content"], list) for b in m["content"]
        if b["type"] == "tool_result" and b["content"][0]["text"].startswith("{")
    }  # fmt: skip
    for m in messages:
        uses = [b for b in m["content"] if b["type"] == "tool_use"] if m["role"] == "assistant" and isinstance(m["content"], list) else []
        if not uses:
            continue
        if all("칸)까지 읽습니다" in done.get(b["id"], {}).get("message", "") for b in uses):
            out["너무 넓은 범위를 읽으려다 거절됨"] += 1
        elif {b["name"] for b in uses} <= LOOKING and not any(b["input"].get("application") == "excel" for b in uses):
            out["탐색기로 문서를 찾음"] += 1
    widest = 0
    for c, then in zip(calls, calls[1:], strict=False):  # 넓혀 둔 한도 안에 들 답이었는지는 다시 물은 답의 길이로 본다
        if c["stop_reason"] == "max_tokens":
            if c["max_output_tokens"] < widest and then["stop_reason"] != "max_tokens" and then["usage"]["output_tokens"] <= widest:
                out["앞에서 잘린 일에서 또 잘림"] += 1
            widest = max(widest, 2 * c["max_output_tokens"])
    return out


def fitted(rows: list[tuple[int, int]], tokens: list[int]) -> tuple[list[float], float]:
    """토큰 = 처음 + a×결과 + b×그 밖. 최소제곱으로 맞춘 계수와 설명력."""
    x = [[1.0, *map(float, r)] for r in rows]
    a = [[sum(r[i] * r[j] for r in x) for j in range(3)] + [sum(r[i] * y for r, y in zip(x, tokens, strict=True))] for i in range(3)]
    for i in range(3):
        for k in range(3):
            if k != i:
                f = a[k][i] / a[i][i]
                a[k] = [p - f * q for p, q in zip(a[k], a[i], strict=True)]
    c = [a[i][3] / a[i][i] for i in range(3)]
    mean = sum(tokens) / len(tokens)
    left = sum((y - sum(p * q for p, q in zip(r, c, strict=True))) ** 2 for r, y in zip(x, tokens, strict=True))
    return c, 1 - left / sum((y - mean) ** 2 for y in tokens)


def compare(tasks: list[Row], was: int, will: int) -> Row:
    """한 모델이 한 일들. tasks 는 {"messages", "calls"}. was 와 will 은 처음에 붙는 글의 바이트(전, 후)."""
    told = [t for t in tasks if sum(m["role"] == "assistant" for m in t["messages"]) == len(t["calls"])]
    old = [r for t in told for r in turns(t["messages"], now=False)]
    new = [r for t in told for r in turns(t["messages"], now=True)]
    tokens = [sum(c["usage"].get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
              for t in told for c in t["calls"]]  # fmt: skip
    (first, a, b), r2 = fitted(old, tokens)
    n = len(tokens)
    reckoned = sum(first * will / was + a * x + b * y for x, y in new) / n
    gone = sum((idle(t["messages"], t["calls"]) for t in tasks), Counter())
    return {
        "calls": sum(len(t["calls"]) for t in tasks), "calls_compared": n,
        "bytes_before": round(sum(was + x + y for x, y in old) / n), "bytes_after": round(sum(will + x + y for x, y in new) / n),
        "tokens_before": round(sum(tokens) / n), "tokens_after_estimate": round(reckoned), "fit_r2": round(r2, 4),
        "idle_calls": dict(gone), "idle_total": sum(gone.values()),
    }  # fmt: skip


def read(logs: Path, db: Path, group: str) -> dict[str, list[Row]]:
    runs = [json.loads(x) for x in (logs / "live.jsonl").read_text("utf-8").splitlines()]
    out: dict[str, list[Row]] = {}
    with sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True) as d:
        d.row_factory = sqlite3.Row
        for r in runs:
            if r["group"] != group or r["void"]:
                continue
            cp = json.loads(d.execute("select checkpoint from tasks where id=?", (r["task"],)).fetchone()[0])
            q = "select stop_reason, max_output_tokens, usage from model_calls where task_id=? and status='SETTLED' order by created_at"
            calls = [{**dict(c), "usage": json.loads(c["usage"])} for c in d.execute(q, (r["task"],))]
            out.setdefault(r["model"], []).append({"messages": cp["messages"], "calls": calls})
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("logs", type=Path)
    p.add_argument("--before", type=Path, required=True)
    p.add_argument("--db", type=Path)
    p.add_argument("--group", default="엑셀")
    p.add_argument("--json", type=Path)
    a = p.parse_args()
    was, will = elsewhere(a.before.resolve()), fixed()
    done = read(a.logs, a.db or a.before / "data/agent.db", a.group)
    out = {"fixed_before": was, "fixed_after": will, "models": {m: compare(t, was, will) for m, t in done.items()}}
    if a.json:
        a.json.write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    drop = lambda x, y: f"{x:,} → {y:,} ({(y - x) / x:+.0%})"  # noqa: E731
    print(f"처음에 붙는 지시문과 도구 정의: {drop(was, will)} 바이트\n")
    print("| 모델 | 한 번에 보낸 글(바이트, 잰 값) | 입력 토큰(평균, 후는 어림) | 헛돈 호출 가운데 까닭을 없앤 것 |\n|---|---|---|---|")
    for m, r in out["models"].items():
        why = ", ".join(f"{k} {v}번" for k, v in r["idle_calls"].items()) or "없음"
        print(f"| {m} | {drop(r['bytes_before'], r['bytes_after'])} | {drop(r['tokens_before'], r['tokens_after_estimate'])} "
              f"| {r['calls']}번 가운데 {r['idle_total']}번({r['idle_total'] / r['calls']:.0%}): {why} |")  # fmt: skip


if __name__ == "__main__":
    main()
