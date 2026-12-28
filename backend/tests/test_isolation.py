"""비교 시험은 서로의 결과와 사용자의 자료를 보지 못한다. 이어 하는 시험만 서버가 확인한 앞 시험의 것을 물려받는다."""

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.agents.backend import Runtime
from app.api import work
from app.db import session
from app.db.models import Task
from app.host.__main__ import Service
from app.host.client import HostClient
from app.tools import browser, desktop, files, isolation, windows
from app.tools.base import ToolContext
from app.worker import Worker
from tests.test_api import api, ok, refused  # noqa: F401 준비물
from tests.test_desktop import Hand
from tests.test_engine import get, make_task
from tests.test_exaone import both, exaone, setenv  # noqa: F401 준비물
from tests.test_gui import needs_docker
from tests.test_windows import OPENING, SAVING, info

SECRET = f"오염표식-{uuid4().hex}"  # 다른 시험이 남긴 글. 어디에서도 보이면 안 된다


def bench(**kw):
    """시험 도구가 맡긴 작업."""
    row = {"purpose": "dev", "environment": "docker", "screen_mode": "accessibility", "caps": ["gui"],
           "model_choice": "k-exaone", "status": "COMPLETED", "idempotency_key": f"bench-B14-{uuid4()}"} | kw  # fmt: skip
    return make_task("문서를 써 줘", **row)


def seen_by(task):
    return {n: d.decode() for n, d, _ in desktop.earlier_results(task)}


# ── 가상 데스크톱에 넣는 자료 ────────────────────────────────


@pytest.mark.parametrize(
    "other",
    [
        {},  # 같은 모델로 한 다른 시험이나 다른 회차
        {"model_choice": "claude-haiku-5-5"},
        {"environment": "windows"},
        {"screen_mode": "vision"},
        {"effort": "low"},
        {"purpose": "user"},  # 사용자가 비서에게 시킨 일
    ],
)
def test_a_test_starts_without_anyone_elses_files(env, other):
    """B14 에서 K-EXAONE 이 다른 회차의 답을 읽었다. 용도(dev)가 같으면 모두 넣어 주던 것이 까닭이다."""
    files.save(bench(**other), "걷기.txt", SECRET.encode())
    assert seen_by(bench()) == {}


def test_a_linked_test_gets_only_what_it_follows(env):
    first = bench()
    files.save(first, "CAVLET_소개.txt", "첫 글".encode())
    files.save(bench(), "CAVLET_소개.txt", SECRET.encode())  # 다른 회차가 같은 이름으로 나중에 쓴 글
    second = bench(follows=first)
    assert seen_by(second) == {"CAVLET_소개.txt": "첫 글"}
    files.save(second, "CAVLET_소개.txt", "고친 글".encode())
    assert seen_by(bench(follows=second)) == {"CAVLET_소개.txt": "고친 글"}  # 사슬을 끝까지 따라간다
    assert seen_by(bench(follows=first)) == {"CAVLET_소개.txt": "첫 글"}


def test_the_users_work_still_carries_on(env):
    files.save(make_task("일기 정리"), "일기.txt", "사용자의 글".encode())
    files.save(bench(), "CAVLET_소개.txt", SECRET.encode())
    assert seen_by(make_task("다른 일")) == {"일기.txt": "사용자의 글"}


# ── 무엇을 이을 수 있는지는 서버가 정한다 ────────────────────


@pytest.fixture
def ask(both, api, monkeypatch):  # noqa: F811
    monkeypatch.setattr(work, "switched_on", lambda: True)
    monkeypatch.setattr(work.get_config(), "enable_host_control", True)

    async def new(**kw):
        body = {"goal": "이어서 고쳐 줘", "capabilities": ["gui"], "purpose": "dev", "model": "k-exaone",
                "screen_mode": "accessibility"}  # fmt: skip
        return await api.post("/api/tasks", json=body | kw)

    return new


async def test_only_a_finished_twin_can_be_followed(ask):
    first = bench()
    files.save(first, "CAVLET_소개.txt", "첫 글".encode())
    t = get((await ok(await ask(follows=first), 202))["task_id"])
    assert t.follows == first
    for other in (
        {"model_choice": "claude-haiku-5-5"}, {"environment": "windows"}, {"screen_mode": "vision"}, {"effort": "low"},
        {"purpose": "user"}, {"status": "FAILED"}, {"status": "CANCELLED"}, {"status": "RUNNING"},
    ):  # fmt: skip
        await refused(await ask(follows=bench(**other)), 422, "BAD_FOLLOW")
    await refused(await ask(follows=str(uuid4())), 422, "BAD_FOLLOW")
    await refused(await ask(follows=first, purpose="user"), 422, "BAD_FOLLOW")


async def test_a_test_joins_only_the_conversation_it_follows(ask):
    """대화 번호로 남의 대화에 끼면 시험의 답이 사용자의 대화에 섞인다."""
    mine = get((await ok(await ask(purpose="user"), 202))["task_id"])
    await refused(await ask(conversation_id=mine.conversation_id), 422, "BAD_FOLLOW")
    first = (await ok(await ask(), 202))["task_id"]
    with session.write() as s:
        s.get_one(Task, first).status = "COMPLETED"
    again = await ok(await ask(follows=first), 202)
    assert again["conversation_id"] == get(first).conversation_id != mine.conversation_id


@pytest.mark.parametrize("harm", ["changed", "gone"])
async def test_a_changed_state_is_not_picked_up_again(ask, harm):
    """끊긴 뒤 이어 할 때 앞 시험의 결과가 그대로인지 지문으로 확인한다."""
    first = bench()
    p = files.safe_path(first, "CAVLET_소개.txt")
    files.save(first, p.name, "첫 글".encode())
    p.write_text(SECRET, "utf-8") if harm == "changed" else p.unlink()
    await refused(await ask(follows=first), 409, "FOLLOW_CHANGED")


async def test_this_pc_checks_the_file_in_the_test_folder(ask):
    first = bench(environment="windows")
    here = windows.folder(first) / "CAVLET_소개.txt"
    here.write_text("첫 글", "utf-8")
    await windows.collect(first, {}, SimpleNamespace(alive=False))
    await ok(await ask(follows=first, environment="windows"), 202)
    here.write_text(SECRET, "utf-8")
    await refused(await ask(follows=first, environment="windows"), 409, "FOLLOW_CHANGED")


# ── 이 PC 의 시험 폴더 ───────────────────────────────────────


def on_pc(task):
    return ToolContext(task, None, [], SimpleNamespace(before=windows.snapshot(windows.folder(task))))


def test_every_test_on_this_pc_has_its_own_folder(env):
    old, new, user = bench(environment="windows"), bench(environment="windows"), make_task("사용자의 일")
    base = windows.folder()
    (windows.folder(old) / "걷기.txt").write_text(SECRET, "utf-8")
    (base / "일기.txt").write_text("사용자의 글", "utf-8")
    assert windows.folder(user) == base
    assert len({windows.folder(t) for t in (old, new, user)}) == 3 and base in windows.folder(new).parents
    assert windows.folder(bench(environment="windows", follows=old)) == windows.folder(
        old
    )  # 이어 하는 시험은 같은 자리
    assert windows.snapshot(windows.folder(new)) == {}
    assert set(windows.snapshot(base)) == {"일기.txt"}  # 사용자의 일에는 시험 자료가 보이지 않는다


@pytest.mark.parametrize(
    "trick", ["{old}\\걷기.txt", "{new}\\..\\{name}\\걷기.txt", "{base}\\일기.txt", "{base}\\새 글.txt"]
)
def test_a_test_cannot_reach_out_of_its_folder(env, trick):
    old, new = bench(environment="windows"), bench(environment="windows")
    where = {
        "old": windows.folder(old),
        "new": windows.folder(new),
        "name": windows.folder(old).name,
        "base": windows.folder(),
    }
    (where["old"] / "걷기.txt").write_text(SECRET, "utf-8")
    (where["base"] / "일기.txt").write_text("사용자의 글", "utf-8")
    c, path = on_pc(new), trick.format(**where)
    for kind, name in ((OPENING, "열기(O)"), (SAVING, "저장(S)")):
        d = windows._judge_press(info(**kind, name=name, file_name=path), c)
        assert (d.action, d.code) == ("block", "OUTSIDE_WORK_FOLDER"), (path, name)
    look = info("files", role="text", name="주소", folder=str(where["new"]))
    assert windows._judge_text(look, str(where["old"]), c).code == "OUTSIDE_WORK_FOLDER"
    assert windows._judge_press(info("files", name="위로", folder=str(where["new"])), c).action == "block"


def test_the_users_work_cannot_open_the_tests(env):
    old, user = bench(environment="windows"), make_task("사용자의 일", caps=("gui",), environment="windows")
    (windows.folder(old) / "걷기.txt").write_text(SECRET, "utf-8")
    c, base = on_pc(user), windows.folder()
    opened = windows._judge_press(info(**OPENING, name="열기(O)", file_name=str(windows.folder(old) / "걷기.txt")), c)
    assert opened.code == "OUTSIDE_WORK_FOLDER"
    name = windows.folder(old).parent.name
    row = info("files", role="row", name=name, folder=str(base))
    assert windows._judge_press(row, c).action == "block"
    # 이름을 바꾸면 그 안의 다른 시험이 모두 보인다. 전에 있던 것에 없다고 비서가 만든 것은 아니다
    picked = {"folder": str(base), "selected": [name]}
    assert windows._judge_press(info("files", name="이름 바꾸기", **picked), c).code == "NOT_OURS"
    assert windows._judge_key(info("files", role="list", name="", **picked), "f2", 1, c).code == "NOT_OURS"
    assert windows._judge_text(info("files", role="text", name=name, **picked), "모음", c).code == "NOT_OURS"


async def test_a_same_name_in_another_test_does_not_make_it_ours(env):
    """시험이 만든 '일기.txt' 때문에 사용자의 '일기.txt'를 비서가 만든 파일로 보면 안 된다."""
    old, user = bench(environment="windows"), make_task("사용자의 일")
    (windows.folder(old) / "일기.txt").write_text("시험의 글", "utf-8")
    await windows.collect(old, {}, SimpleNamespace(alive=False))
    theirs = windows.folder() / "일기.txt"
    theirs.write_text("사용자의 글", "utf-8")
    assert not windows.ours(theirs, on_pc(user))
    assert windows.ours(windows.folder(old) / "일기.txt", on_pc(bench(environment="windows", follows=old)))


def test_windows_of_another_test_are_forgotten(env):
    """창은 닫지 않는다(저장하지 않은 글이 있을 수 있다). 비서의 창이 아닌 것으로 쳐서 읽지도 만지지도 않는다."""
    here, there = windows.folder(bench()), windows.folder(bench())
    host = HostClient()
    host.begin(visible=True, folder=here)
    host._windows = {"11": "editor"}
    host.begin(visible=True, folder=here)
    assert host._windows == {"11": "editor"}  # 같은 시험을 이어 하면 쓰던 창을 이어 쓴다
    host.begin(visible=True, folder=there)
    assert host._windows == {}

    ui = SimpleNamespace(visible=False, folder=here, mine={11: "editor"}, seen=[1], led=False)
    process = SimpleNamespace(ui=ui, folder=here, may_capture=False, guard=SimpleNamespace(state="armed"))
    Service.op_arm(process, "모델", True, False, str(here))
    assert ui.mine == {11: "editor"}
    Service.op_arm(process, "모델", True, False, str(there))
    assert ui.mine == {} and ui.seen == [] and ui.folder == process.folder == there


# ── 브라우저의 로그인과 방문 기록 ────────────────────────────


async def test_tests_never_open_the_users_signed_in_browser(env):
    user, a, b = make_task("사용자의 일"), bench(), bench()
    theirs = browser.profile_dir()
    assert browser.profile_dir(user) == theirs
    spots = {browser.profile_dir(a), browser.profile_dir(b), windows._profile(a), windows._profile(b)}
    assert len(spots) == 4 and not spots & {theirs, windows._profile(user)}
    assert not any(theirs in p.parents for p in spots)

    opened = []

    class Chromium:
        async def launch_persistent_context(self, where, **_kw):
            opened.append(where)
            raise RuntimeError("여기까지")

    class Playwright:
        chromium = Chromium()

        async def start(self):
            return self

        async def stop(self):
            pass

    with pytest.MonkeyPatch.context() as m:
        m.setattr(browser, "async_playwright", Playwright)
        for t in (user, a):
            with pytest.raises(RuntimeError, match="여기까지"):
                await browser.BrowserSession(t).start()
    assert opened == [str(theirs), str(browser.profile_dir(a))]


async def test_temporary_profiles_are_cleaned_and_the_users_is_kept(env):
    theirs, done, going = browser.profile_dir(), bench(), bench(status="RUNNING")
    for p in (theirs, browser.profile_dir(done), browser.profile_dir(going), windows._profile(done)):
        p.mkdir(parents=True)
        (p / "Cookies").write_text(SECRET, "utf-8")
    await Runtime(done).close()
    assert not browser.profile_dir(done).exists() and theirs.exists() and browser.profile_dir(going).exists()
    left = bench()  # 일꾼이 갑자기 꺼져 치우지 못한 것
    browser.profile_dir(left).mkdir(parents=True)
    await Worker().sweep()
    assert not browser.profile_dir(left).exists()
    assert (theirs / "Cookies").exists() and browser.profile_dir(going).exists()


async def test_cleaning_does_not_follow_links_out(env, tmp_path):
    import _winapi

    mine = tmp_path / "내 문서"
    mine.mkdir()
    (mine / "중요.txt").write_text("지우면 안 된다", "utf-8")
    home = isolation.scratch(isolation.group(bench()))
    home.mkdir(parents=True)
    _winapi.CreateJunction(str(mine), str(home / "샛길"))
    isolation.sweep(set())
    assert (mine / "중요.txt").exists() and not home.exists()


# ── 실제 가상 데스크톱 ───────────────────────────────────────


@needs_docker
@pytest.mark.gui
async def test_a_mark_left_by_another_test_is_nowhere_in_the_new_desktop(env):
    """앞 시험이 파일, 클립보드, 임시 폴더에 남긴 고유한 글을 다음 시험의 컨테이너 전체에서 찾아 본다."""
    old = Hand(bench(status="RUNNING"))
    try:
        assert (await old("launch_application", application="editor"))["ok"]
        await old("set_text", element_id=old.id("text"), text=SECRET)
        await old("press_key", key="ctrl+a")
        await old.sh(f"printf %s '{SECRET}' | tee /work/걷기.txt /tmp/남은것 >/dev/null")
        await old.sh(f"printf %s '{SECRET}' | xclip -selection clipboard -i >/dev/null 2>&1 & sleep 0.5")
        files.save(old.task_id, "걷기.txt", (await old.sh("cat /work/걷기.txt")).encode())
    finally:
        await old.rt.close()

    new, linked = Hand(bench(status="RUNNING")), Hand(bench(status="RUNNING", follows=old.task_id))
    look = f"grep -rls '{SECRET}' /work /tmp /home /var/tmp 2>/dev/null; true"
    try:
        assert (await new("launch_application", application="files"))["ok"]
        assert await new.sh(look) == "" and await new.sh("ls -A /work") == ""
        assert SECRET not in await new.sh("xclip -selection clipboard -o 2>/dev/null; true")
        assert await new.sh("grep -cE ' (9p|drvfs|virtiofs|fuse[^ ]*) ' /proc/mounts; true") == "0"  # 이 PC 의 폴더
        assert (await linked("launch_application", application="files"))["ok"]
        assert await linked.sh(look) == f"/work/{desktop.EARLIER}/걷기.txt"
    finally:
        await asyncio.gather(new.rt.close(), linked.rt.close())
