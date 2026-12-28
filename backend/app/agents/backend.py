"""작업을 실제로 수행하는 장치의 경계. 지금은 이 PC(local_gram) 하나뿐이다.

예산 장부와 승인은 어떤 장치가 일하든 이 앱의 중앙 DB 가 관리한다.
"""

import shutil
from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy import func, select

from app.core.config import get_config
from app.core.util import now_iso
from app.db.models import Artifact, LedgerEntry, Task
from app.db.session import get_setting, put_setting, read, write
from app.host.client import HostClient
from app.tools import isolation
from app.tools.browser import BrowserSession
from app.tools.gui import Desktop


@dataclass
class Runtime:
    """작업 하나가 쓰는 브라우저와 가상 데스크톱. 처음 필요할 때 켠다."""

    task_id: str
    host: HostClient | None = None  # 이 PC 를 다루는 작업에만 있다. 작업이 끝나도 창은 남겨 둔다
    before: dict[str, str] = field(default_factory=dict)  # 작업을 시작할 때 시험 폴더에 있던 것
    _browser: BrowserSession | None = None
    _desktop: Desktop | None = None
    idle_since: str = field(default_factory=now_iso)

    async def browser(self) -> BrowserSession:
        if self._browser is None:
            self._browser = BrowserSession(self.task_id)
        return self._browser

    async def desktop(self) -> Desktop:
        if self._desktop is None:
            self._desktop = Desktop(self.task_id)
        return self._desktop

    async def suspend(self) -> None:
        """브라우저만 닫는다. 가상 데스크톱은 저장하지 않은 내용이 있을 수 있어 남긴다."""
        if self._browser:
            await self._browser.close()
            self._browser = None

    async def close(self) -> None:
        await self.suspend()
        # 이전 실행에서 이어받지 못한 데스크톱도 이름으로 찾아 치운다.
        if self._desktop:
            await self._desktop.stop()
            self._desktop = None
        if self.host:
            await self.host.rest()
        elif test := isolation.group(self.task_id):  # 이 PC 의 Chrome 은 열려 있어 일꾼이 나중에 치운다
            shutil.rmtree(isolation.scratch(test), ignore_errors=True)


class ExecutionBackend(Protocol):
    name: str
    host: HostClient

    def capabilities(self) -> dict[str, bool]: ...

    def open(self, task_id: str) -> Runtime: ...

    def cancel(self, task_id: str) -> None: ...

    def heartbeat(self, worker_id: str, until: str) -> bool: ...

    def artifact_manifest(self, task_id: str) -> list[dict[str, Any]]: ...

    def cost_micro(self, task_id: str) -> int: ...


class LocalGram:
    name = "local_gram"

    def __init__(self) -> None:
        self.host = HostClient()  # 프로세스는 처음 필요할 때 띄운다

    def capabilities(self) -> dict[str, bool]:
        cfg = get_config()
        return {"web": cfg.enable_browser, "gui": cfg.enable_computer_use}

    def open(self, task_id: str) -> Runtime:
        with read() as s:
            here = s.get_one(Task, task_id).environment == "windows"
        return Runtime(task_id, self.host if here else None)

    def cancel(self, task_id: str) -> None:
        with write() as s:
            s.get_one(Task, task_id).control = "CANCEL"

    def heartbeat(self, worker_id: str, until: str) -> bool:
        """일꾼은 하나만 일한다. 다른 일꾼이 살아 있으면 False."""
        with write() as s:
            cur = get_setting(s, "worker")
            if cur and cur["id"] != worker_id and cur["until"] > now_iso():
                return False
            put_setting(s, "worker", {"id": worker_id, "until": until})
            return True

    def artifact_manifest(self, task_id: str) -> list[dict[str, Any]]:
        with read() as s:
            rows = s.scalars(
                select(Artifact).where(Artifact.task_id == task_id, Artifact.kind == "file").order_by(Artifact.name)
            )
            return [
                {"id": a.id, "name": a.name, "size": a.size, "sha256": a.sha256, "mime": a.mime, "meta": a.meta}
                for a in rows
            ]

    def cost_micro(self, task_id: str) -> int:
        with read() as s:
            q = select(func.coalesce(func.sum(LedgerEntry.amount_micro), 0)).where(LedgerEntry.task_id == task_id)
            return int(s.scalar(q) or 0)


def get_backend() -> ExecutionBackend:
    cfg = get_config()
    if cfg.execution_backend != "local_gram" or cfg.enable_remote_worker:
        raise RuntimeError(
            "remote_worker 는 아직 만들지 않은 기능입니다. EXECUTION_BACKEND=local_gram 만 쓸 수 있습니다."
        )
    return LocalGram()
