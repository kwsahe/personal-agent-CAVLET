# ruff: noqa: E501 (안내 문구는 한 줄로 둔다)
"""시험 기록, 녹화, 영상의 경로와 크기와 해시를 적어 두고, 나중에 달라진 것이 없는지 본다. 파일을 옮기거나 베끼지 않는다.

python demo/keep.py save phase54-v1      목록을 만든다. 같은 이름이 있으면 만들지 않는다
python demo/keep.py check phase54-v1     사라지거나 달라진 파일을 알려 주고, 있으면 1로 끝난다

장부는 계속 늘어나므로 해시 대신 호출과 지출 표를 따로 적어 둔다. 목록은 demo/benchmark/logs/checkpoint 에 남고 Git 에 올리지 않는다.
"""

import hashlib
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WHERE = ROOT / "demo/benchmark/logs/checkpoint"
KEPT = ("demo/benchmark/logs/excel-2", "demo/benchmark/logs/excel-3", "demo/youtube/exaone-vs-claude/raw", "demo/youtube/excel-ai-battle/v1")


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def listed(root: Path, kept: tuple[str, ...]) -> dict[str, list[object]]:
    files = sorted(p for k in kept for p in (root / k).rglob("*") if p.is_file())
    with ThreadPoolExecutor(6) as pool:
        return {p.relative_to(root).as_posix(): [p.stat().st_size, d] for p, d in zip(files, pool.map(digest, files), strict=True)}


def changed(root: Path, old: dict[str, list[object]]) -> list[str]:
    """목록에 있던 것 가운데 사라지거나 달라진 파일. 새로 생긴 파일은 괜찮다."""

    def one(name: str) -> str:
        p = root / name
        if not p.is_file():
            return f"사라짐: {name}"
        return "" if [p.stat().st_size, digest(p)] == old[name] else f"달라짐: {name}"

    with ThreadPoolExecutor(6) as pool:
        return [x for x in pool.map(one, old) if x]


def ledger(db: Path) -> dict[str, list[dict[str, object]]]:
    """호출과 지출만. 대화 글은 적지 않는다."""
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    calls = "select id,task_id,provider,model,billable,status,reserved_micro,actual_micro,usage,latency_ms,created_at from model_calls order by created_at"
    return {"calls": [dict(r) for r in con.execute(calls)], "ledger": [dict(r) for r in con.execute("select * from budget_ledger order by id")]}


def main() -> int:
    what, name = sys.argv[1:3]
    file = WHERE / f"keep-{name}.json"
    if what == "save":
        if file.exists():
            raise SystemExit(f"{file.name} 이(가) 이미 있습니다. 다른 이름을 써 주세요.")
        found = {"files": listed(ROOT, KEPT), **ledger(ROOT / "data/agent.db")}
        file.write_text(json.dumps(found, ensure_ascii=False, indent=0), encoding="utf-8")
        print(f"파일 {len(found['files']):,}개, {sum(int(str(v[0])) for v in found['files'].values()) / 1e9:.1f}GB 를 적었습니다: {file.name}")
        return 0
    bad = changed(ROOT, json.loads(file.read_text(encoding="utf-8"))["files"])
    print("\n".join(bad) or "모두 그대로입니다.")
    return bool(bad)


if __name__ == "__main__":
    raise SystemExit(main())
