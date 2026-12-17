"""사용자가 직접 로그인하는 창. 비서 전용 프로필을 이 PC 의 화면에 띄운다.

API 와 일꾼 어느 쪽도 막지 않도록 별도 프로세스에서 돈다. 로그인한 사이트 이름은 남겨 두고,
그 사이트의 내용은 K-EXAONE 으로 보내지 않는다(app/providers/outbound.py).
"""

import asyncio
import os
import shutil
import sys

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

from app.core.config import ROOT, get_config
from app.db.session import get_setting, put_setting, write
from app.tools.browser import host_of, launch, profile_dir
from app.tools.net import EgressProxy

MAX_SECONDS = 30 * 60


_watching: set[asyncio.Task[None]] = set()


async def spawn(url: str) -> None:
    """창을 띄우고, 어떤 이유로든 창이 사라지면 일꾼이 다시 브라우저를 쓰게 한다."""
    p = await asyncio.create_subprocess_exec(sys.executable, "-m", "app.tools.login", url, cwd=str(ROOT / "backend"))

    async def watch() -> None:
        await p.wait()
        with write() as s:
            put_setting(s, "login_session", None)

    job = asyncio.create_task(watch())
    _watching.add(job)
    job.add_done_callback(_watching.discard)


async def clear_profile() -> None:
    """쿠키와 저장된 로그인을 모두 지운다. 일꾼이 브라우저를 닫을 때까지 잠깐 기다린다."""
    for attempt in range(20):
        try:
            if profile_dir().exists():
                await asyncio.to_thread(shutil.rmtree, profile_dir())
            break
        except OSError:
            if attempt == 19:
                raise
            await asyncio.sleep(0.5)
    with write() as s:
        put_setting(s, "login_sites", [])


def remember_site(host: str) -> None:
    host = host.removeprefix("www.")
    with write() as s:
        sites = get_setting(s, "login_sites", [])
        if host and host not in sites:
            put_setting(s, "login_sites", [*sites, host])


async def run(url: str, *, headless: bool = False) -> None:
    cfg = get_config()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(cfg.browsers_dir)
    proxy = EgressProxy(cfg.test_hosts)
    await proxy.start()
    try:
        async with async_playwright() as pw:
            for attempt in range(20):  # 일꾼이 같은 프로필을 닫을 때까지 기다린다
                try:
                    ctx = await launch(pw, proxy.url, headless=headless)
                    break
                except PlaywrightError:
                    if attempt == 19:
                        raise
                    await asyncio.sleep(0.5)
            closed = asyncio.Event()
            ctx.on("close", lambda _: closed.set())
            # 로그인 중에 거쳐 간 사이트(통합 로그인 포함)를 모두 기록한다.
            ctx.on(
                "page",
                lambda p: p.on("framenavigated", lambda f: None if f.parent_frame else remember_site(host_of(f.url))),
            )
            page = await ctx.new_page()
            for old in ctx.pages[:-1]:
                await old.close()
            remember_site(host_of(url))
            try:
                await page.goto(url)
            except PlaywrightError:
                pass  # 열지 못해도 창은 남겨 사용자가 주소를 고칠 수 있게 한다
            try:
                await asyncio.wait_for(closed.wait(), MAX_SECONDS)
            except TimeoutError:
                await ctx.close()
    finally:
        await proxy.stop()


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1]))
