"""작업별 결과 폴더. 정해진 폴더 안의 단순한 파일 이름만 허용한다."""

import hashlib
import mimetypes
import re
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.config import get_config
from app.core.events import emit_in
from app.core.policy import ALLOW, Decision
from app.db.models import Artifact
from app.db.session import write
from app.tools.base import Args, Tool, ToolContext, ToolResult, fail

ALLOWED_EXT = {".md", ".txt", ".csv", ".json", ".pdf", ".png", ".jpg", ".jpeg", ".xlsx", ".docx", ".pptx"}
TEXT_EXT = {".md", ".txt", ".csv", ".json"}
MAX_BYTES = 20 * 1024 * 1024
_RESERVED = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.I)
_MAGIC = {
    ".pdf": b"%PDF-",
    ".png": b"\x89PNG",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
    ".xlsx": b"PK\x03\x04",
    ".docx": b"PK\x03\x04",
    ".pptx": b"PK\x03\x04",
}


class UnsafePath(ValueError):
    pass


def task_dir(task_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f-]{36}", task_id):
        raise UnsafePath("잘못된 작업 번호입니다.")
    d = get_config().workspace_dir / task_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def safe_path(task_id: str, name: str) -> Path:
    """이름만 받는다. 경로 구분자, 상위 폴더, 장치 이름, 링크는 모두 거절한다."""
    name = name.strip()
    if (
        not name
        or len(name) > 120
        or name.startswith(".")
        or name.endswith((".", " "))
        or re.search(r'[\\/:*?"<>|\x00-\x1f]', name)
        or _RESERVED.match(name)
    ):
        raise UnsafePath("파일 이름에는 폴더 경로나 특수 기호를 쓸 수 없습니다.")
    if Path(name).suffix.lower() not in ALLOWED_EXT:
        raise UnsafePath(f"저장할 수 없는 파일 종류입니다. 가능: {', '.join(sorted(ALLOWED_EXT))}")
    root = task_dir(task_id).resolve()
    path = root / name
    if path.is_symlink() or path.is_junction() or path.resolve().parent != root:
        raise UnsafePath("작업 폴더 밖은 사용할 수 없습니다.")
    return path


def check_content(name: str, data: bytes) -> None:
    ext = Path(name).suffix.lower()
    if len(data) > MAX_BYTES:
        raise UnsafePath("파일이 20MB를 넘습니다.")
    if ext in TEXT_EXT:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as e:
            raise UnsafePath("글 파일의 내용이 올바르지 않습니다.") from e
    elif not data.startswith(_MAGIC[ext]):
        raise UnsafePath("파일 내용이 확장자와 다릅니다.")


def save(
    task_id: str, name: str, data: bytes, *, meta: dict[str, Any] | None = None, overwrite: bool = False
) -> Artifact:
    path = safe_path(task_id, name)
    check_content(path.name, data)
    if path.exists() and not overwrite:
        raise FileExistsError(name)
    path.write_bytes(data)
    # 쓴 내용을 다시 읽어 확인한 값만 기록한다.
    stored = path.read_bytes()
    with write() as s:
        rel = f"{task_id}/{path.name}"
        a = s.scalar(select(Artifact).where(Artifact.rel_path == rel))
        if a is None:
            a = Artifact(task_id=task_id, kind="file", name=path.name, rel_path=rel)
            s.add(a)
        a.size, a.sha256 = len(stored), hashlib.sha256(stored).hexdigest()
        a.mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        a.meta = meta or {}
        s.flush()
        emit_in(s, task_id, "artifact", artifact_id=a.id, name=a.name, size=a.size)
        return a


class WriteArgs(Args):
    name: str
    content: str


class ReadArgs(Args):
    name: str


async def _assess_write(a: WriteArgs, c: ToolContext) -> Decision:
    try:
        path = safe_path(c.task_id, a.name)
    except UnsafePath as e:
        return Decision("block", "BLOCKED", str(e), code="UNSAFE_PATH")
    if not path.exists():
        return ALLOW
    old, new = path.read_bytes(), a.content.encode()
    if old == new:
        return ALLOW
    return Decision(
        "ask",
        "MEDIUM",
        "이미 있는 파일을 새 내용으로 바꿉니다.",
        params={"name": a.name, "old": hashlib.sha256(old).hexdigest(), "new": hashlib.sha256(new).hexdigest()},
        summary={
            "title": "파일을 덮어쓸까요?",
            "target": a.name,
            "details": {"지금 크기": f"{len(old):,}바이트", "새 크기": f"{len(new):,}바이트"},
        },
    )


async def _write(a: WriteArgs, c: ToolContext) -> ToolResult:
    # 덮어쓰기 승인은 assess 가 이미 확인했다.
    art = save(c.task_id, a.name, a.content.encode(), overwrite=True)
    return ToolResult(
        True,
        {"name": art.name, "size": art.size},
        [{"kind": "file", "name": art.name, "size": art.size, "sha256": art.sha256}],
    )


async def _read(a: ReadArgs, c: ToolContext) -> ToolResult:
    try:
        path = safe_path(c.task_id, a.name)
    except UnsafePath as e:
        return fail("UNSAFE_PATH", str(e))
    if path.suffix.lower() not in TEXT_EXT or not path.exists():
        names = [p.name for p in task_dir(c.task_id).iterdir() if p.is_file()]
        return fail("NOT_FOUND", f"읽을 수 있는 글 파일이 아닙니다. 있는 파일: {names}")
    return ToolResult(True, {"name": path.name, "content": path.read_text("utf-8")[:6000]})


TOOLS = [
    Tool(
        "files_write",
        "작업 폴더에 글 파일(.md .txt .csv .json)을 만든다. 기존 파일을 바꾸려면 사용자 승인이 필요하다.",
        WriteArgs,
        _write,
        "work",
        "MEDIUM",
        assess=_assess_write,
    ),
    Tool("files_read", "작업 폴더의 글 파일을 읽는다.", ReadArgs, _read, "work"),
]
