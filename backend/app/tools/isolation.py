"""비교 시험(purpose=dev)을 서로, 그리고 사용자의 일과 갈라 놓는 규칙. 무엇을 물려받는지는 여기서만 정한다.

독립 시험은 아무것도 물려받지 않는다. 이어 하는 시험만 Task.follows 가 가리키는 앞 시험들의 결과를 물려받는다.
무엇을 이을 수 있는지는 작업을 만들 때 api/work.py 가 검사한다. 이름, 대화, 키, 용도로 짐작하지 않는다.
설계는 docs/adr/0014 에 있다.
"""

import hashlib
import shutil
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_config
from app.db.models import Artifact, Task
from app.db.session import read

WINDOWS = "windows-test"  # 이 PC 의 시험 폴더(작업 폴더 안)


def lineage(s: Session, task_id: str) -> list[str]:
    """이어 하는 시험이 물려받는 앞 시험들. 가까운 것부터. 독립 시험이면 비어 있다."""
    out: list[str] = []
    t = s.get(Task, task_id)
    while t and t.follows:
        out.append(t.follows)
        t = s.get(Task, t.follows)
    return out


def group(task_id: str) -> str:
    """시험이면 이어지는 시나리오의 첫 작업 번호, 사용자의 일이면 빈 글."""
    with read() as s:
        t = s.get(Task, task_id)
        return [task_id, *lineage(s, task_id)][-1] if t and t.purpose == "dev" else ""


def altered(s: Session, task_ids: list[str]) -> list[str]:
    """앞 시험들이 남긴 파일 가운데 사라졌거나 내용이 바뀐 것. 있으면 그 상태에서는 이어 하지 않는다."""
    newest: dict[str, Artifact] = {}
    q = select(Artifact).where(Artifact.task_id.in_(task_ids), Artifact.kind == "file")
    for a in s.scalars(q.order_by(Artifact.created_at.desc())):
        newest.setdefault(a.name, a)
    root, bad = get_config().workspace_dir, []
    for a in newest.values():
        here = a.meta.get("windows")  # 이 PC 에서는 사본이 아니라 시험 폴더에 있는 것을 이어 쓴다
        p = root / WINDOWS / here if here else root / a.rel_path
        if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != a.sha256:
            bad.append(a.name)
    return bad


# ── 시험 동안만 쓰는 브라우저 프로필 ─────────────────────────


def scratch(first: str) -> Path:
    return get_config().data_dir / "bench" / first


def sweep(alive: set[str]) -> None:
    """끝난 시험의 임시 프로필을 지운다. 이 앱이 만든 폴더만 보고, 폴더 안의 링크는 따라가지 않는다.

    아직 열려 있는 Chrome 이 잡고 있는 파일은 남는다. 다음에 다시 지운다.
    """
    root = get_config().data_dir / "bench"
    keep = {group(t) for t in alive}
    for p in root.iterdir() if root.exists() else []:
        if p.name not in keep:
            shutil.rmtree(p, ignore_errors=True)
