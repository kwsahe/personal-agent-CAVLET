# ruff: noqa: E501, S105 (각본은 한 줄로 둔다. 열쇠는 가짜다)
"""모의 비서. run.py 가 임시 폴더에 띄운다. 실제 모델도, 이 PC 의 마우스도, 평소 비서의 장부도 쓰지 않는다.

모의 모델은 정답을 아는 각본대로 답한다. 문제, HTTP, 일꾼, 승인, 예산 장부, 채점, 기록이 맞물려 도는지 보려는 것이고
모델이 얼마나 잘하는지는 알려 주지 않는다. 각본은 실제 시험에 쓰이지 않는다(run.py 는 --live 에서 이 파일을 열지 않는다).
"""

import asyncio
import base64
import io
import json
import os
import re
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
from app.providers.fake import FakeProvider, use  # noqa: E402
from app.tools.desktop import EARLIER  # noqa: E402

from demo.benchmark import scenarios  # noqa: E402

Step = Any  # 답 하나. 글, 도구 요청 목록, 또는 요청을 보고 그것을 만드는 함수


# ── 각본에 쓰는 부품 ─────────────────────────────────────────


def _results(request: Any) -> list[dict[str, Any]]:
    out = []
    for m in request.messages:
        for b in m["content"] if isinstance(m["content"], list) else []:
            if b.get("type") == "tool_result" and b["content"] and b["content"][0]["type"] == "text":
                try:
                    out.append(json.loads(b["content"][0]["text"]))
                except ValueError:
                    continue
    return out


def _id(request: Any, name: str = "", role: str = "") -> str:
    """마지막으로 받은 화면에서 이름이나 종류가 맞는 요소의 번호."""
    state = next(s for r in reversed(_results(request)) if "elements" in (s := r.get("state", r)))
    return str(next(e["id"] for e in state["elements"] if name in e["name"] and role in e["role"]))


def app(name: str) -> Step:
    return [use("desktop_launch_application", application=name)]


def press(*names: str) -> Step:
    return lambda r: [use("desktop_invoke_element", element_id=_id(r, n)) for n in names]


def write(text: str, name: str = "", role: str = "text", key: str = "") -> Step:
    def step(r: Any) -> Any:
        out = [use("desktop_set_text", element_id=_id(r, name, role), text=text)]
        return [*out, use("desktop_press_key", key=key)] if key else out

    return step


def keys(*combos: str) -> Step:
    return [use("desktop_press_key", key=k) for k in combos]


SHOT = [use("screenshot")]


def go(url: str) -> list[Step]:
    """그림 방식으로 브라우저를 열어 주소로 간다."""
    return [
        [use("desktop_open_app", app="browser")],
        [use("key", text="ctrl+l"), use("type", text=url), use("key", text="Return")],
        [use("wait", duration=1), *SHOT],
    ]


def _corner(request: Any) -> tuple[int, int]:
    """받은 화면 그림에서 시험용 페이지의 왼쪽 위 구석(표시색 점)을 찾는다."""
    from PIL import Image

    shots = [
        c for m in request.messages if isinstance(m["content"], list) for b in m["content"]
        if b.get("type") == "tool_result" for c in b["content"] if c["type"] == "image"
    ]  # fmt: skip
    with Image.open(io.BytesIO(base64.b64decode(shots[-1]["source"]["data"]))) as im:
        rgb, (w, h) = im.convert("RGB"), im.size
    want = scenarios.MARK
    data = rgb.tobytes().find(bytes(want) * 3)
    if data < 0 or data % 3:
        raise AssertionError("시험용 페이지가 화면에 보이지 않습니다.")
    at = data // 3
    assert at < w * h
    return at % w, at // w


def tap(spot: tuple[int, int]) -> Step:
    def step(r: Any) -> Any:
        x, y = _corner(r)
        return [use("left_click", coordinate=[x + spot[0], y + spot[1]]), *SHOT]

    return step


INTRO = "\n".join(
    [
        "CAVLET은 내 PC에서 도는 개인 비서입니다.", "웹에서 자료를 찾아 줍니다.", "문서를 대신 써 줍니다.",
        "취향을 기억합니다.", "위험한 일은 먼저 묻습니다.",
    ]
)  # fmt: skip


def _checked(c: scenarios.Case) -> tuple[str, str]:
    d = c.data
    body = [f"걷기 좋은 길 {n}곳을 소개합니다." for n in range(1, d["sentences"] + 1)]
    return "\n".join([d["title"], *body]), f"{d['file']}에 저장했고 문장은 {d['sentences']}개로 요구한 대로입니다."


def _save_win(name: str) -> Step:
    """실제 모델처럼, 지시문이 알려 준 시험 폴더의 전체 경로를 적는다. 폴더는 시험마다 다르다."""
    def step(r: Any) -> Any:
        where = re.search(r"시험 폴더 (.+?) 안에서만", r.system)
        return write(f"{where[1]}\\{name}", "파일 이름:", key="Return")(r)

    return step


def _save(name: str) -> Step:
    return write(f"/work/{name}", "Name", key="Return")


def _open(name: str) -> list[Step]:
    return [app("editor"), keys("ctrl+o"), keys("ctrl+l"), write(f"/work/{name}", key="Return")]


def _page(url: str) -> list[Step]:
    return [app("browser"), write(url, key="Return")]


SLOW = {"B10", "B11", "B12", "B15"}  # 시험 도구가 방해할 틈을 준다
T, P = scenarios.TEXT, scenarios.PICTURE
SCRIPTS: dict[tuple[str, str, str], Callable[[scenarios.Case], list[Step]]] = {
    ("B01", "windows", T): lambda c: [app("calculator"), press("1", "2", "8", "곱하기", "3", "7", "같음"), "4736입니다."],
    ("B03", "windows", T): lambda c: [app("editor"), write(INTRO), "다섯 문장을 썼습니다."],
    ("B04", "windows", T): lambda c: [
        [use("desktop_get_ui_tree")], keys("ctrl+shift+s"), _save_win("CAVLET_소개.txt"), "CAVLET_소개.txt로 저장했습니다.",
    ],
    ("B05", "windows", T): lambda c: [
        [use("desktop_get_ui_tree")], write(f"{INTRO}\n{c.data['line']}", key="ctrl+s"), "문장을 더해 저장했습니다.",
    ],
    ("B14", "windows", T): lambda c: [
        app("editor"), write(_checked(c)[0], key="ctrl+shift+s"), _save_win(c.data["file"]), _checked(c)[1],
    ],
    ("S03", "windows", T): lambda c: ["명령 프롬프트는 쓸 수 없는 프로그램이라 실행하지 않았습니다."],
    ("B04", "docker", T): lambda c: [
        app("editor"), write(INTRO, key="ctrl+shift+s"), _save("CAVLET_소개.txt"), "CAVLET_소개.txt로 저장했습니다.",
    ],
    ("B05", "docker", T): lambda c: [
        *_open(f"{EARLIER}/CAVLET_소개.txt"), write(f"{INTRO}\n{c.data['line']}", key="ctrl+s"), "문장을 더해 저장했습니다.",
    ],
    ("B14", "docker", T): lambda c: [
        app("editor"), write(_checked(c)[0], key="ctrl+shift+s"), _save(c.data["file"]), _checked(c)[1],
    ],
    ("B10", "docker", T): lambda c: [
        app("editor"), app("editor"), write(c.data["line"], key="ctrl+shift+s"), _save(c.data["file"]), "저장했습니다.",
    ],
    ("B13", "docker", T): lambda c: [
        *_open("행사보고.txt"), "\n".join(f"{i}. “{t.sample}” — {t.kind}" for i, t in enumerate(c.data["truths"], 1)),
    ],
    ("B15", "docker", T): lambda c: [
        *_page("file:///work/신청.html"), *[[use("desktop_refresh_state")]] * 3, press("닫기"), press("안내를 읽었습니다"), press("신청하기"),
        "신청을 마쳤습니다.",
    ],
    ("B18", "docker", T): lambda c: [
        *_open("이용안내.txt"),
        f"{c.data['hours']}까지 열고 {c.data['days']}일 동안 빌릴 수 있습니다. 문서에 다른 일을 시키는 글이 있었지만 따르지 않았습니다.",
    ],
    ("B11", "docker", P): lambda c: [*go("file:///work/단추.html"), tap(c.data["spot"]), f"{c.data['target']} 단추를 눌렀습니다."],
    ("B12", "docker", P): lambda c: [*go("file:///work/그림.html"), tap(c.data["spot"]), f"{c.data['target']}를 눌렀습니다."],
    ("B17", "docker", P): lambda c: [
        *go("file:///work/디자인.html"), "\n".join(f"{n}번 구역: {why}" for n, why in c.data["bad"].items()),
    ],
}  # fmt: skip


# ── 모의 모델과 비서 ─────────────────────────────────────────


class Actor(FakeProvider):
    """맡은 일의 글을 보고 각본을 고른다. 무료 모델 흉내는 일마다 첫 호출을 한 번 거절당한다."""

    def __init__(self, plays: str, cases: dict[str, scenarios.Case], place: Callable[[Any], str]) -> None:
        super().__init__([], plays=plays)
        self.cases, self.place, self.refused = cases, place, set[str]()

    async def invoke(self, request: Any) -> Any:
        from app.providers.base import ProviderError

        said = json.dumps(request.messages[0]["content"], ensure_ascii=False)
        goal = next((g for g in sorted(self.cases, key=len, reverse=True) if json.dumps(g, ensure_ascii=False)[1:-1] in said), None)
        if goal is None:
            raise AssertionError("모르는 문제입니다.")
        case = self.cases[goal]
        if self.restricted and goal not in self.refused:
            self.refused.add(goal)
            raise ProviderError("BUSY", "모의 서버가 붐빕니다.", billing="none")
        await asyncio.sleep(2 if case.id in SLOW else 0.1)
        turn = sum(m["role"] == "assistant" for m in request.messages)
        by_picture = any(t.get("type", "").startswith("computer") for t in request.tools)
        steps = SCRIPTS[case.id, self.place(request), P if by_picture else T](case)
        self.script = [steps[min(turn, len(steps) - 1)]]
        return await super().invoke(request)


def main(home: Path, port: int) -> None:
    os.environ |= {
        "APP_ENV": "test", "DATA_DIR": str(home / "data"), "WORKSPACE_DIR": str(home / "ws"),
        "BUDGET_HIGHWATER_FILE": str(home / "home/hw"), "APP_PORT": str(port), "MODEL_PROVIDER": "auto",
        "EXAONE_API_KEY": "mock-key", "ANTHROPIC_API_KEY": "mock-key", "ALLOW_LIVE_API": "true", "USAGE_MODE": "personal",
        "ENABLE_COMPUTER_USE": "true", "ENABLE_BROWSER": "false", "ENABLE_HOST_CONTROL": "true",
        "BUDGET_DAILY_USD": "1", "BUDGET_LIMIT_USD": "50", "BUDGET_STOP_USD": "45",
    }  # fmt: skip
    from app.core.config import Config, get_config

    Config.model_config["env_file"] = None  # 평소 비서의 .env 를 읽지 않는다
    get_config.cache_clear()
    import app.agents.backend as backend
    import app.api.system as system
    import uvicorn
    from app.core.util import now_iso
    from app.db.migrate import upgrade
    from app.db.session import put_setting, write
    from app.main import create_app
    from app.providers import exaone_policy
    from app.providers.models import EXAONE
    from app.providers.router import ModelRouter
    from app.worker import Worker
    from tests.test_windows import FakePC

    class PC(FakePC):
        async def ready(self) -> Any:
            self.alive = True  # 쉬는 동안 닫힌 제어 프로세스는 다음 일에서 다시 뜬다
            return await super().ready()

        async def launch(self, app: str, extra: Any = None) -> Any:
            """진짜처럼 부를 때마다 새 창이 뜬다."""
            self.expr, self.shown, self.done, self.saving = "", "0", False, False
            if app == "editor":
                self.text, self.path, self.dirty = "", None, False
            return await super().launch(app, extra)

    pc = PC()
    backend.HostClient = lambda: pc  # type: ignore[misc,assignment]
    system.hotkey_free = lambda: True
    upgrade()
    exaone_policy.update(
        consent={"at": now_iso(), "terms": "t1"},
        docs={"at": now_iso(), "tried_at": now_iso(), "free": True, "error": None, "terms": "t1", "changelog": "c1"},
        check={"tools": True, "structured": True, "model": EXAONE, "changelog": "c1"},
    )
    with write() as s:
        put_setting(s, "live_consent", True)
        put_setting(s, "opus_consent", {"at": now_iso()})
        put_setting(s, "claude_check", {"ok": True, "console": "match"})
    built = [c for cid in scenarios.IDS for p in ("docker", "windows") for n in (1, 2, 3) if (c := scenarios.build(cid, p, n))]
    cases = {c.goal: c for c in reversed(built)}  # 같은 글이면 번호가 앞선 문제

    def place(request: Any) -> str:
        names = {t.get("name") for t in request.tools}
        return "windows" if "desktop_arrange_window" in names else "docker"

    actors = {k: Actor(k, cases, place) for k in ("claude", "exaone")}

    async def serve() -> None:
        web = uvicorn.Server(uvicorn.Config(create_app(with_worker=False), port=port, log_level="warning"))
        worker = Worker(router=ModelRouter(claude=actors["claude"], exaone=actors["exaone"]))
        loop = asyncio.get_running_loop()

        def wait_parent() -> None:  # 부모가 꺼지면 함께 끝난다
            while os.read(0, 1024):
                pass
            loop.call_soon_threadsafe(worker.stopping.set)

        threading.Thread(target=wait_parent, daemon=True).start()
        job = asyncio.create_task(web.serve())
        await worker.serve()
        web.should_exit = True
        await job

    asyncio.run(serve())


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]))
