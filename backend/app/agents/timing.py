"""작업마다 시간을 어디에 썼는지 한 줄씩 남긴다(data/logs/timing.jsonl). 목표, 파일 이름, 화면의 글은 적지 않는다.

최근 것 보기(backend 에서): ..\\.venv\\Scripts\\python.exe -m app.agents.timing [개수]
"""

import json
import logging
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.config import get_config
from app.db.models import ModelCall, Task, ToolRun
from app.db.session import read

log = logging.getLogger(__name__)
INPUTS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def _file() -> Path:
    return get_config().data_dir / "logs" / "timing.jsonl"


def _between(a: str, b: str) -> float:
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()


def measure(task_id: str) -> dict[str, Any]:
    """초 단위. 모델과 도구와 화면의 시간은 저마다 잰 것이고, 화면 읽기(screen_s)는 도구 시간 안에 든다."""
    with read() as s:
        t = s.get_one(Task, task_id)
        calls = list(s.scalars(select(ModelCall).where(ModelCall.task_id == task_id)))
        runs = list(s.scalars(select(ToolRun).where(ToolRun.task_id == task_id)))
    took = [(c.latency_ms or 0) / 1000 for c in calls]
    usage = [c.usage or {} for c in calls]
    began, ended = t.started_at or t.created_at, t.finished_at or t.updated_at
    return {
        "task": t.id,
        "models": sorted({c.model for c in calls}),
        "started_at": began,
        "finished_at": ended,
        "total_s": round(_between(began, ended), 1),
        "model_s": round(sum(took), 1),
        "model_slowest_s": round(max(took, default=0), 1),
        "tool_s": round(sum(_between(r.created_at, r.updated_at) for r in runs), 1),
        "screen_s": round(((t.checkpoint or {}).get("looked_ms", 0)) / 1000, 2),
        "tokens_in": sum(u.get(k) or 0 for u in usage for k in INPUTS),
        "tokens_cached": sum(u.get("cache_read_input_tokens") or 0 for u in usage),
        "tokens_out": sum(u.get("output_tokens") or 0 for u in usage),
        "calls": len(calls),
        "retries": sum(c.status in ("FAILED", "RELEASED") for c in calls),
        "cut": sum(c.stop_reason == "max_tokens" for c in calls),
        "errors": dict(Counter(r.error_code for r in runs if r.error_code)),
        "cost_micro": sum(c.actual_micro or 0 for c in calls),
        "ok": t.status == "COMPLETED",
        "status": t.status,
        "error_code": t.error_code,
    }


def record(task_id: str) -> None:
    """끝난 작업을 적는다. 적지 못해도 작업의 결과에는 영향이 없다."""
    try:
        line = json.dumps(measure(task_id), ensure_ascii=False)
        _file().parent.mkdir(parents=True, exist_ok=True)
        with _file().open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        log.exception("작업 시간을 적지 못했습니다.")


def main(count: int) -> None:
    if not _file().exists():
        print("아직 적힌 작업이 없습니다.")
        return
    print("끝난 때             전체   모델  (가장 긴) 도구  화면 호출 다시 잘림     입력    출력  상태      모델")
    for line in _file().read_text("utf-8").splitlines()[-count:]:
        r = json.loads(line)
        print(
            f"{r['finished_at'][:19]} {r['total_s']:6.0f} {r['model_s']:6.0f} {r['model_slowest_s']:8.0f} "
            f"{r['tool_s']:6.0f} {r['screen_s']:5.1f} {r['calls']:4} {r['retries']:4} {r['cut']:4} "
            f"{r['tokens_in']:8,} {r['tokens_out']:7,}  "
            f"{r['status']:9} {', '.join(r['models'])}"
        )


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 20)
