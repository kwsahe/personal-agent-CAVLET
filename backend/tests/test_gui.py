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
    async def do(name, **args):
        """실행기처럼 판정한 뒤에만 움직인다."""
        t, ctx = registry.ALL[name], ToolContext(desk.task_id, None, [], _rt(desk))
        a = t.args.model_validate(args)
        d = await t.assess(a, ctx)
        return await t.execute(a, ctx) if d.action == "allow" else d

    assert (await do("mouse_move", coordinate=[300, 200])).ok
    assert (await do("cursor_position")).data == {"x": 300, "y": 200}
    assert (await do("left_click", coordinate=[2000, 10])).error_code == "OUT_OF_SCREEN"
    shot = await do("screenshot")
    assert shot.image[1:] == (1024, 768)
    assert (await do("type", text="x")).error_code == "NO_WINDOW"
    assert (await do("desktop_open_app", app="editor")).ok
    assert (await do("key", text="Return; rm -rf /")).error_code == "BAD_KEY"
    assert (await do("type", text="비밀번호는 1234")).code == "SECRET_TEXT"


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


SUM = "계산기를 실행하고 3480 × 26에서 12500을 뺀 다음 8로 나눈 결과를 알려줘."
CALCULATE = [
    use("desktop_open_app", app="calculator"),
    use("type", text="(3480*26-12500)/8"),
    use("key", text="Return"),
    use("wait", duration=1),
    use("screenshot"),
]
WRITE = [use("desktop_open_app", app="editor"), use("type", text="우유\n달걀\n"), use("screenshot")]


@needs_docker
@pytest.mark.parametrize(
    ("goal", "actions", "answer", "failed"),
    [
        (SUM, CALCULATE, "9,747.5입니다.", None),
        (SUM, CALCULATE, "9,757.5입니다.", "계산 결과"),
        (SUM, WRITE[:1], "9,747.5입니다.", "계산 결과"),  # 답이 맞아도 계산기로 구한 것이 아니다
        ("파일 관리자를 열고 폴더에 있는 파일을 알려 줘", [use("desktop_open_app", app="files")], "없습니다", None),
        ("편집기에 장보기를 써 줘", WRITE, "썼습니다", "저장 안 한 창"),
        ("장보기.txt 로 저장해 줘", WRITE, "저장했습니다", "만든 문서"),
    ],
    ids=["계산", "틀린 값", "계산 안 함", "파일 확인", "저장 안 한 글", "없는 파일"],
)
async def test_picture_mode_is_judged_by_what_really_happened(goal, actions, answer, failed):
    """화면 그림으로 다룬 일도 실제 창과 파일로 판정한다. 파일을 부탁하지 않은 일에는 파일을 요구하지 않는다."""
    tid = make_task(goal, caps=["gui"])
    await drain(Worker(FakeProvider([actions, answer, answer])))
    t = get(tid)
    assert t.status == ("FAILED" if failed else "COMPLETED"), t.status_detail
    if failed:
        assert t.error_code == "VERIFY_FAILED" and f"{failed}:" in t.status_detail
    elif goal == SUM:
        assert "계산기 화면의 값 9747.5" in next(c["detail"] for c in t.result["checks"] if c["name"] == "계산 결과")


async def test_picture_mode_without_looking_is_not_complete():
    tid = make_task(SUM, caps=["gui"])
    await drain(Worker(FakeProvider(["9,747.5입니다."] * 2)))
    t = get(tid)
    assert t.error_code == "VERIFY_FAILED" and "화면 확인:" in t.status_detail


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
