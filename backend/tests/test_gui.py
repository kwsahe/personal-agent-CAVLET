"""A11 격리 · A13 가상 데스크톱 · A21 통합. 실제 Docker 컨테이너에서 돈다."""

import shutil
import subprocess

import pytest

from app.agents.backend import Runtime, get_backend
from app.memory import store
from app.providers.fake import FakeProvider, use
from app.tools import files, gui, registry
from app.tools.base import ToolContext
from app.worker import Worker
from tests.test_engine import drain, events, get, make_task, resume


def docker_ready():
    return shutil.which("docker") and not subprocess.run(["docker", "info"], capture_output=True).returncode


needs_docker = pytest.mark.skipif(not docker_ready(), reason="Docker Desktop 이 꺼져 있음")
pytestmark = pytest.mark.gui


@pytest.fixture
async def desk():
    d = gui.Desktop(make_task(caps=["gui"]))
    await d.start()
    yield d
    await d.stop()


@needs_docker
async def test_isolation(desk, monkeypatch):
    async def sh(cmd):
        return (await desk.exec("sh", "-c", f"{cmd} 2>&1 || true")).decode().strip()

    assert await sh("id -u") == "1000"
    assert "Read-only" in await sh("touch /etc/x") and "Read-only" in await sh("touch /opt/x")
    # 이 PC 의 드라이브, Docker 소켓, 비밀 값, 네트워크가 보이지 않는다
    assert await sh("ls /mnt /host /c /var/run/docker.sock 2>/dev/null | grep -v : ") == ""
    assert "ANTHROPIC" not in await sh("env")
    assert await sh("ls /sys/class/net") == "lo"
    assert (
        await sh("grep -E 'CapEff|NoNewPrivs' /proc/self/status | tr -d '\\t'")
        == "CapEff:0000000000000000\nNoNewPrivs:1"
    )
    mounts = await sh("cat /proc/mounts")
    assert "9p" not in mounts and "virtiofs" not in mounts and "drvfs" not in mounts
    info = (
        await gui.docker(
            "inspect",
            "--format",
            "{{json .HostConfig.Binds}} {{.HostConfig.Privileged}} {{json .NetworkSettings.Ports}}",
            desk.name,
        )
    ).decode()
    assert info.split() == ["null", "false", "{}"]


@needs_docker
async def test_mouse_keyboard_and_bounds(desk):
    ctx = ToolContext(desk.task_id, None, [], _rt(desk))

    async def do(name, **args):
        t = registry.ALL[name]
        return await t.execute(t.args.model_validate(args), ctx)

    assert (await do("mouse_move", coordinate=[300, 200])).ok
    assert (await do("cursor_position")).data == {"x": 300, "y": 200}
    assert (await do("left_click", coordinate=[2000, 10])).error_code == "OUT_OF_SCREEN"
    assert (await do("key", text="Return; rm -rf /")).error_code == "BAD_KEY"
    shot = await do("screenshot")
    assert shot.image[1:] == (1024, 768)
    t = registry.ALL["type"]
    assert (await t.assess(t.args(text="비밀번호는 1234"), ctx)).action == "block"


def _rt(desk):
    rt = Runtime(desk.task_id)
    rt._desktop = desk
    return rt


@needs_docker
async def test_export_rejects_bad_files(desk):
    await desk.exec(
        "sh",
        "-c",
        "echo ok > /work/good.txt; echo x > /work/evil.sh; printf 'MZ' > /work/fake.pdf; ln -s /etc/passwd /work/link.txt",
    )
    ok, skipped = await gui.export_files(desk)
    assert [e["name"] for e in ok] == ["good.txt"] and len(skipped) == 2


@needs_docker
async def test_practice_mode_really_types_and_saves():
    tid = make_task("“우유 사기, 3시 회의” 를 할일.txt 문서로 저장해 줘", caps=["gui"])
    w = Worker(FakeProvider())
    await drain(w)
    t = get(tid)
    assert t.status == "COMPLETED", (t.status_detail, [e.payload for e in events(tid)])
    assert files.safe_path(tid, "할일.txt").read_text("utf-8").strip() == "우유 사기, 3시 회의"
    assert (await gui.docker("ps", "-aq", "--filter", f"name={gui.container_name(tid)}")).strip() == b""  # 정리됨


@needs_docker
async def test_failed_action_skips_rest_of_batch():
    tid = make_task("메모 저장", caps=["gui"])
    batch = [use("left_click", coordinate=[5000, 1]), use("type", text="x"), use("screenshot")]
    w = Worker(FakeProvider([batch, "못 했습니다", "못 했습니다"]))
    await drain(w)
    results = w.router.provider.requests[1].messages[-1]["content"][:3]
    assert all(r["is_error"] and r["toolset_name"] == "computer" for r in results)
    assert [r["content"][0]["text"] for r in results[1:]] == [
        "Not executed: an earlier computer action in this turn failed."
    ] * 2
    assert get(tid).error_code == "VERIFY_FAILED"


async def test_docker_off_asks_user_to_turn_it_on(monkeypatch):
    async def off(*_a, **_k):
        raise gui.SandboxError("SANDBOX_UNAVAILABLE", gui.DOCKER_HELP)

    tid = make_task("메모.txt 저장", caps=["gui"])
    with monkeypatch.context() as m:
        m.setattr(gui, "docker", off)
        w = Worker(FakeProvider())
        await drain(w)
    t = get(tid)
    assert (t.status, t.error_code) == ("WAITING_USER", "SANDBOX_UNAVAILABLE") and "Docker Desktop" in t.status_detail
    if docker_ready():  # 켠 뒤 이어서 하면 끝까지 간다
        resume(tid, "켰어요")
        await drain(w)
        assert get(tid).status == "COMPLETED", get(tid).status_detail


@needs_docker
@pytest.mark.browser
async def test_memory_web_and_desktop_together(site):
    """A21: 기억 → 웹 조사 → 가상 데스크톱 문서 → 점검된 결과."""
    store.add("조사 결과는 2줄로 정리하는 것을 좋아함", type="preference")
    tid = make_task(f"{site.url}/ 와 {site.url}/books 를 조사해서 책방조사.txt 문서로 저장", caps=["web", "gui"])
    await drain(Worker(FakeProvider()))
    t = get(tid)
    assert t.status == "COMPLETED", t.status_detail
    doc = files.safe_path(tid, "책방조사.txt").read_text("utf-8")
    assert "오전 10시" in doc and "느린 산책" in doc and site.url in doc
    assert "취향대로 2줄씩" in t.result["text"] and len(t.result["pages"]) == 2
    made = {a["name"]: a["meta"] for a in get_backend().artifact_manifest(tid)}
    assert made["책방조사.txt"]["made_in"] == "desktop"
