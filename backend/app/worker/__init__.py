"""작업 일꾼. 화면(API)과 다른 프로세스에서 한 번에 한 작업만 실행한다."""

import asyncio
import contextlib
import logging
import os
import signal
import sys
import threading
from typing import Any

from sqlalchemy import or_, select, update

from app.agents import timing
from app.agents.backend import ExecutionBackend, Runtime, get_backend
from app.agents.harness import TERMINAL, Runner, delete_screens, set_status
from app.budget import guard
from app.core import policy
from app.core.config import get_config
from app.core.util import awake_seconds, new_id, now_iso
from app.db.models import ModelCall, Task
from app.db.session import get_setting, put_setting, read, write
from app.host.client import switched_on
from app.providers import exaone_policy
from app.providers.base import ModelProvider
from app.providers.router import Fixed, ModelRouter, Router
from app.tools import gui, isolation, windows

log = logging.getLogger("worker")
ACTIVE = ("PLANNING", "RUNNING", "VERIFYING")
LEASE_SECONDS = 12
IDLE_BROWSER_SECONDS = 600
# 이 PC 를 다루다 멈춘 까닭 가운데 답할 것도 승인할 것도 없는 것. 상태 표시창에서 바로 이어 갈 수 있다
RESUME_HERE = ("USER_INPUT", "USER_BUSY", "USER_PAUSED", "HANCOM_OPEN", "INPUT_BLOCKED", "BROWSER_LEFT")


class Worker:
    def __init__(
        self,
        provider: ModelProvider | None = None,
        backend: ExecutionBackend | None = None,
        router: Router | None = None,
    ) -> None:
        self.id = new_id()
        self.backend = backend or get_backend()
        self.router: Router = Fixed(provider) if provider else router or ModelRouter()
        self.runtimes: dict[str, Runtime] = {}
        self.stopping = asyncio.Event()
        self.paused_here = ""  # 상태 표시창의 ‘이어서 하기’로 이어 갈 작업

    # ── 일꾼 하나만 일하게 하기 ───────────────────────────────

    async def acquire(self, wait: float = LEASE_SECONDS + 3) -> bool:
        end = asyncio.get_running_loop().time() + wait
        while not self.backend.heartbeat(self.id, now_iso(LEASE_SECONDS)):
            if asyncio.get_running_loop().time() > end or self.stopping.is_set():
                return False
            await asyncio.sleep(0.5)
        return True

    async def _beat(self) -> None:
        while True:
            await asyncio.sleep(LEASE_SECONDS / 4)
            awake_seconds()  # 절전에서 깨어났는지 알아채게 한다
            if not self.backend.heartbeat(self.id, now_iso(LEASE_SECONDS)):
                log.error("다른 일꾼이 시작되어 이 일꾼은 멈춥니다.")
                self.stopping.set()
                return
            with write() as s:
                s.execute(update(Task).where(Task.lease_owner == self.id).values(lease_until=now_iso(LEASE_SECONDS)))

    def _release(self) -> None:
        with write() as s:
            cur = get_setting(s, "worker")
            if cur and cur["id"] == self.id:
                put_setting(s, "worker", None)

    # ── 복구 ────────────────────────────────────────────────

    def recover(self) -> None:
        """이전 일꾼이 남긴 작업을 정리한다. 과금 여부를 모르는 호출은 자동으로 다시 하지 않는다."""
        uncertain = set(guard.recover_in_flight())
        with read() as s:
            rows = list(s.scalars(select(Task).where(Task.status.in_(ACTIVE))))
            calls = {c.task_id for c in s.scalars(select(ModelCall).where(ModelCall.id.in_(uncertain)))}
        for t in rows:
            if t.control == "CANCEL":
                set_status(t.id, "CANCELLED", detail="취소했습니다.", lease_owner=None)
            elif t.id in calls:
                set_status(
                    t.id,
                    "WAITING_USER",
                    code="MODEL_CALL_UNCERTAIN",
                    detail="모델을 부르던 중 프로그램이 꺼졌습니다. 비용이 나갔을 수 있어 멈춰 두었습니다.",
                    lease_owner=None,
                )
            else:
                set_status(t.id, "QUEUED", detail="프로그램이 다시 켜져 마지막 단계부터 이어 갑니다.", lease_owner=None)

    # ── 작업 하나 ────────────────────────────────────────────

    def _hold(self) -> None:
        """비상 정지 중이면, 시작해 놓고 쉬던 작업을 멈춰 둔다. 정지를 풀어도 사용자가 '이어서 하기'를 눌러야 한다."""
        with read() as s:
            if not get_setting(s, "emergency_stop", False):
                return
            q = select(Task.id).where(Task.status.in_(("QUEUED", "RETRY_WAIT")), Task.started_at.is_not(None))
            started = list(s.scalars(q))
        for tid in started:
            set_status(tid, "PAUSED_POLICY", code="EMERGENCY_STOP", detail="비상 정지로 멈췄습니다.", not_before=None)

    def _resume(self) -> None:
        """상태 표시창의 ‘이어서 하기’. 비서 화면의 단추와 같은 일이다. 비상 정지 중이면 뒤의 _hold 가 다시 멈춘다."""
        host = self.backend.host
        if not host.resumed:
            return
        host.resumed = False
        with read() as s:
            t = s.get(Task, self.paused_here)
            waiting = t is not None and t.status == "WAITING_USER" and t.error_code in RESUME_HERE
        if waiting:
            set_status(self.paused_here, "QUEUED")

    def claim(self) -> Task | None:
        """줄의 맨 앞 작업을 원자적으로 가져온다."""
        self._resume()
        self._hold()
        with write() as s:
            if get_setting(s, "emergency_stop", False):
                return None
            login = get_setting(s, "login_session")
            q = (
                select(Task)
                .where(
                    or_(
                        Task.status == "QUEUED",
                        (Task.status == "RETRY_WAIT") & (Task.not_before <= now_iso()),
                    )
                )
                .order_by(Task.created_at)
            )
            for t in s.scalars(q):
                if login and "web" in t.capabilities:
                    continue  # 사용자가 로그인 창을 쓰는 동안 같은 프로필을 열지 않는다
                t.status, t.status_detail, t.error_code, t.not_before = "PLANNING", "", None, None
                t.lease_owner, t.lease_until = self.id, now_iso(LEASE_SECONDS)
                t.started_at = t.started_at or now_iso()
                return t
        return None

    async def run_one(self, task: Task) -> None:
        # 브라우저 프로필은 한 번에 하나만 열 수 있다.
        for tid, rt in self.runtimes.items():
            if tid != task.id:
                await rt.suspend()
        rt = self.runtimes.setdefault(task.id, self.backend.open(task.id))
        if rt.host:
            rt.host.begin(visible=task.input_mode == "visible", folder=windows.folder(task.id))
        job = asyncio.create_task(Runner(task, self.router, self.backend, rt).run())
        why = await self._watch(task.id, job)
        try:
            await job
        except asyncio.CancelledError:
            self._interrupted(task.id, why)
        except Exception as e:
            log.exception("작업 실행 오류")
            set_status(task.id, "FAILED", code="INTERNAL", detail=f"프로그램 오류로 멈췄습니다: {type(e).__name__}")
        finally:
            with write() as s:
                t = s.get_one(Task, task.id)
                t.lease_owner = t.lease_until = None
            if rt.host:  # 마우스와 키보드에서 손을 떼고, 기다리는 것이 있으면 상태 표시창에 남긴다
                asks = "승인을 기다립니다." if t.status == "WAITING_APPROVAL" else t.status_detail
                waiting = t.status not in (*TERMINAL, "QUEUED")
                here = t.status == "WAITING_USER" and t.error_code in RESUME_HERE
                self.paused_here = task.id if here else ""
                await rt.host.rest(
                    f"{asks}{'' if here else ' 비서 화면에서 답해 주세요.'}" if waiting else "", resume=here
                )
            if t.status in TERMINAL:
                timing.record(task.id)
            rt.idle_since = now_iso()
            await self._tidy()

    async def _watch(self, task_id: str, job: "asyncio.Task[None]") -> str:
        """취소와 비상 정지를 0.3초마다 확인한다."""
        while not job.done():
            await asyncio.wait({job}, timeout=0.3)
            self.backend.host.keep_stop()
            with read() as s:
                stop, control = get_setting(s, "emergency_stop", False), s.get_one(Task, task_id).control
            why = "shutdown" if self.stopping.is_set() else "emergency" if stop else control.lower()
            if why in ("shutdown", "emergency", "cancel") and not job.done():
                job.cancel()
                return why
        return ""

    def _interrupted(self, task_id: str, why: str) -> None:
        with read() as s:
            uncertain = s.scalar(
                select(ModelCall.id).where(ModelCall.task_id == task_id, ModelCall.status == "UNRECONCILED").limit(1)
            )
        note = " 진행 중이던 모델 호출의 비용은 확인이 필요해 예약해 두었습니다." if uncertain else ""
        if why == "cancel":
            set_status(task_id, "CANCELLED", detail=f"취소했습니다. 이미 한 일은 되돌리지 않습니다.{note}")
        elif why == "emergency":
            set_status(task_id, "PAUSED_POLICY", code="EMERGENCY_STOP", detail=f"비상 정지로 멈췄습니다.{note}")
        elif uncertain:
            set_status(task_id, "WAITING_USER", code="MODEL_CALL_UNCERTAIN", detail=f"프로그램이 꺼졌습니다.{note}")
        else:
            set_status(task_id, "QUEUED", detail="프로그램이 다시 켜지면 이어 갑니다.")

    # ── 정리 ────────────────────────────────────────────────

    async def _tidy(self) -> None:
        """끝난 작업의 브라우저와 가상 데스크톱을 닫는다."""
        idle = now_iso(-IDLE_BROWSER_SECONDS)
        with read() as s:
            login, stopped = get_setting(s, "login_session"), get_setting(s, "emergency_stop", False)
            states: dict[str, Any] = {i: s.get_one(Task, i).status for i in self.runtimes}
        for tid, rt in list(self.runtimes.items()):
            if states[tid] in TERMINAL:
                await rt.close()
                del self.runtimes[tid]
            elif rt.idle_since < idle or login:
                await rt.suspend()
        host = self.backend.host
        if host.alive and not stopped and not switched_on():  # 비상 정지 때는 알림을 보여 주고 스스로 끝난다
            await host.close()

    async def sweep(self) -> None:
        """남은 컨테이너와 비교 시험의 임시 프로필, 보존 기간이 지난 화면을 지운다."""
        with read() as s:
            alive = set(s.scalars(select(Task.id).where(Task.status.not_in(TERMINAL))))
        if get_config().enable_computer_use:
            with contextlib.suppress(gui.SandboxError, TimeoutError):  # Docker 가 꺼져 있으면 치울 것도 없다
                await gui.remove_orphans(alive)
        isolation.sweep(alive)
        delete_screens(before=now_iso(-get_config().screenshot_retention_days * 86400))

    async def serve(self) -> None:
        if not await self.acquire():
            log.error("이미 다른 일꾼이 일하고 있어 시작하지 않았습니다.")
            return
        beat = asyncio.create_task(self._beat())
        try:
            self.recover()
            await self.sweep()
            swept = asyncio.get_running_loop().time()
            log.info("일꾼 준비 완료")
            while not self.stopping.is_set():
                policy.expire_stale()
                await self._tidy()
                if exaone_policy.docs_due():
                    await exaone_policy.check_docs()
                if asyncio.get_running_loop().time() - swept > 3600:
                    await self.sweep()
                    swept = asyncio.get_running_loop().time()
                if task := self.claim():
                    await self.run_one(task)
                    continue
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self.stopping.wait(), 0.5)
        finally:
            beat.cancel()
            for rt in self.runtimes.values():
                await rt.suspend()
            await self.backend.host.close()
            self._release()


def main() -> None:
    from app.db.migrate import upgrade

    logging.basicConfig(level=logging.INFO, format="%(asctime)s 일꾼 %(levelname)s %(message)s")
    upgrade()

    async def run() -> None:
        worker = Worker()
        loop = asyncio.get_running_loop()

        def wait_parent() -> None:
            # 부모(서버)가 끝나면 표준 입력이 닫힌다. 강제 종료돼도 일꾼이 홀로 남지 않는다.
            # 종료 중 입력 버퍼의 잠금을 건드리지 않도록 파일 번호로 직접 읽는다.
            while os.read(0, 1024):
                pass
            loop.call_soon_threadsafe(worker.stopping.set)

        if "--attached" in sys.argv:
            threading.Thread(target=wait_parent, daemon=True).start()
        # Ctrl+C 는 같은 창의 모든 프로세스에 온다. 오류를 쏟지 않고 하던 단계를 저장한 뒤 멈춘다.
        signal.signal(signal.SIGINT, lambda *_: loop.call_soon_threadsafe(worker.stopping.set))
        await worker.serve()

    asyncio.run(run())
