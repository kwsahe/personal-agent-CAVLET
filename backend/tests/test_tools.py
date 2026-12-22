"""A10 승인 · A11 격리 · A12 브라우저 · A14 공격 방어."""

import asyncio
import json
import socket
import threading

import pytest
from sqlalchemy import select

from app.agents.backend import Runtime
from app.core import policy
from app.core.policy import Decision
from app.core.util import now_iso
from app.db import session
from app.db.migrate import OWNER_ID
from app.db.models import Approval, Artifact, Task
from app.tools import browser, files, net, registry
from app.tools.base import ToolContext
from tests.site import Site


def new_task(**kw):
    with session.write() as s:
        t = Task(user_id=OWNER_ID, kind="work", title="t", goal="g", **kw)
        s.add(t)
        s.flush()
        return t.id


# ── 파일 ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "name",
    ["../x.txt", "..\\x.txt", "C:\\x.txt", "/etc/x.txt", "a/b.txt", "x.txt:evil.txt", "CON.txt", "nul.md", ".env",
     "x.exe", "x.ps1", "x.txt.", "x\x00.txt", "", "a" * 200 + ".txt", "http://x/a.txt"],
)  # fmt: skip
def test_unsafe_names_rejected(name):
    with pytest.raises(files.UnsafePath):
        files.safe_path(new_task(), name)


def test_task_id_cannot_escape():
    with pytest.raises(files.UnsafePath):
        files.safe_path("../../secrets", "a.txt")


def test_junction_out_of_workspace_rejected(tmp_path, env):
    import subprocess

    tid = new_task()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = files.task_dir(tid) / "link.txt"
    if subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True).returncode:
        pytest.skip("연결 폴더를 만들 수 없는 환경")
    with pytest.raises(files.UnsafePath):
        files.safe_path(tid, "link.txt")


def test_saved_file_matches_record():
    a = files.save(new_task(), "메모.txt", "안녕".encode())
    assert a.size == 6 and files.safe_path(a.task_id, "메모.txt").read_text("utf-8") == "안녕"
    with pytest.raises(FileExistsError):
        files.save(a.task_id, "메모.txt", b"x")


def test_content_must_match_extension():
    with pytest.raises(files.UnsafePath):
        files.check_content("a.pdf", b"MZ...")


# ── 네트워크 관문 ───────────────────────────────────────────


@pytest.mark.parametrize(
    "ip",
    ["127.0.0.1", "10.0.0.1", "192.168.0.1", "172.16.0.1", "169.254.169.254", "0.0.0.0", "100.64.0.1", "::1",
     "fe80::1", "fc00::1", "::ffff:10.0.0.1", "64:ff9b::a00:1", "2002:a00:1::", "224.0.0.1"],
)  # fmt: skip
def test_private_addresses(ip):
    assert not net.is_public(ip)


def test_public_addresses():
    assert net.is_public("93.184.215.14") and net.is_public("2606:2800:21f:cb07:6820:80da:af6b:8b2c")


async def test_dns_answer_with_any_private_ip_is_blocked(monkeypatch):
    async def fake(host, port, **_):
        return [(0, 0, 0, "", ("93.184.215.14", port)), (0, 0, 0, "", ("10.0.0.5", port))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", fake)
    with pytest.raises(net.Blocked):
        await net.vet("rebind.example", 443, set())


async def test_odd_ports_blocked():
    with pytest.raises(net.Blocked):
        await net.vet("example.com", 22, set())


async def test_proxy_refuses_private_targets(site):
    proxy = net.EgressProxy()  # 시험 주소도 허용하지 않은 관문
    await proxy.start()
    try:
        for req in (f"GET {site.url}/ HTTP/1.1", "CONNECT 127.0.0.1:443 HTTP/1.1", "CONNECT [::1]:443 HTTP/1.1"):
            r, w = await asyncio.open_connection("127.0.0.1", int(proxy.url.rsplit(":", 1)[1]))
            w.write(f"{req}\r\nHost: x\r\n\r\n".encode())
            assert b"403" in await r.readline()
            w.close()
        assert site.gets == [] and len(proxy.blocked) == 3
    finally:
        await proxy.stop()


# ── 승인 엔진 ───────────────────────────────────────────────


def ask(**params):
    return Decision("ask", "HIGH", "r", params=params, summary={"title": "t"})


def approve(i, yes=True):
    return policy.decide(i, yes)


def test_approval_is_single_use_and_bound_to_content():
    tid = new_task()
    i = policy.request(tid, "browser_click", ask(to="a"))
    assert policy.lookup(tid, "browser_click", {"to": "a"}) == "PENDING"
    approve(i)
    assert policy.lookup(tid, "browser_click", {"to": "b"}) == "NONE"  # 내용이 바뀌면 무효
    assert policy.lookup(tid, "browser_download", {"to": "a"}) == "NONE"  # 다른 도구에 못 씀
    assert policy.lookup(new_task(), "browser_click", {"to": "a"}) == "NONE"  # 다른 작업에 못 씀
    assert policy.lookup(tid, "browser_click", {"to": "a"}) == "APPROVED"
    assert policy.lookup(tid, "browser_click", {"to": "a"}) == "NONE"  # 두 번 못 씀


def test_concurrent_lookup_consumes_once():
    tid = new_task()
    approve(policy.request(tid, "x", ask(a=1)))
    got = []
    ts = [threading.Thread(target=lambda: got.append(policy.lookup(tid, "x", {"a": 1}))) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert got.count("APPROVED") == 1


def test_rejected_and_expired():
    tid = new_task()
    approve(policy.request(tid, "x", ask(a=1)), yes=False)
    assert policy.lookup(tid, "x", {"a": 1}) == "REJECTED"
    i = policy.request(tid, "x", ask(a=2))
    approve(i)
    with session.write() as s:
        s.get_one(Approval, i).expires_at = now_iso(-1)
    assert policy.lookup(tid, "x", {"a": 2}) == "EXPIRED"  # 승인했어도 늦으면 실행하지 않는다
    with pytest.raises(policy.ApprovalError):
        j = policy.request(tid, "x", ask(a=3))
        approve(j)
        approve(j, yes=False)


def test_unanswered_approval_parks_task():
    tid = new_task(status="WAITING_APPROVAL")
    i = policy.request(tid, "x", ask(a=1))
    with session.write() as s:
        s.get_one(Approval, i).expires_at = now_iso(-1)
    policy.expire_stale()
    with session.read() as s:
        t = s.get_one(Task, tid)
        assert (t.status, t.error_code) == ("WAITING_USER", "APPROVAL_EXPIRED")


# ── 브라우저 ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "bad", ["com", "co.kr", "10.0.0.1", "93.184.216.34", "http://93.184.216.34/", "localhost", "", "*.com", "[::1]"]
)
def test_bad_domains(bad):
    with pytest.raises(ValueError):
        browser.normalize_domain(bad)


def test_domain_match_is_not_substring():
    assert browser.domain_allowed("https://en.wikipedia.org/x", ["wikipedia.org"])
    for u in ("https://evilwikipedia.org/", "https://wikipedia.org.evil.com/", "https://evil.com/?wikipedia.org"):
        assert not browser.domain_allowed(u, ["wikipedia.org"])


class Web:
    """정책 판정까지 포함해 도구를 부르는 도우미."""

    def __init__(self, domains=()):
        self.tid = new_task(domains=list(domains))
        self.rt = Runtime(self.tid)
        self.ctx = ToolContext(self.tid, None, list(domains), self.rt)

    async def assess(self, name, **args):
        t = registry.ALL[name]
        return await t.assess(t.args.model_validate(args), self.ctx)

    async def run(self, name, *, force=False, **args):
        t = registry.ALL[name]
        a = t.args.model_validate(args)
        d = await t.assess(a, self.ctx)
        assert force or d.action == "allow", (d.action, d.reason)
        return await t.execute(a, self.ctx)

    async def ref(self, text):
        r = await self.run("browser_get_elements", contains=text)
        assert r.data["elements"], text
        return min(r.data["elements"], key=lambda e: e["name"] != text)["ref"]


@pytest.fixture
async def web(site):
    w = Web()
    yield w
    await w.rt.close()


@pytest.mark.browser
async def test_read_search_and_follow_link(web, site):
    r = await web.run("browser_open_url", url=site.url)
    assert r.ok and r.data["title"] == "작은 책방" and "오전 10시" in r.data["page_text"]
    assert r.evidence[0]["url"] == site.url + "/" and len(r.evidence[0]["sha256"]) == 64
    await web.run("browser_fill", ref=await web.ref("책 검색"), text="산책")
    r = await web.run("browser_click", ref=await web.ref("검색"))
    assert r.ok and "‘산책’ 검색 결과" in r.data["page_text"]
    r = await web.run("browser_open_url", url=site.url + "/long")
    assert r.data["next_offset"] == 4000
    assert (await web.run("browser_get_text", offset=4000)).data["page_text"]


@pytest.mark.browser
@pytest.mark.parametrize(
    ("body", "hidden"),
    [
        ("<p>평범한 글</p><input aria-label='검색어' value='산책'>", False),
        ("<p>연락처 010-1234-5678</p>", True),
        ("<label>연락처 <input value='010-1234-5678'></label>", True),
        ("<label>받는 사람 <input value='이영희'></label>", True),
        ("<textarea>서울특별시 강남구 테헤란로 123</textarea>", True),
        ("<select><option>kim@example.com</select>", True),
        ("<iframe srcdoc='<p>kim@example.com</p>'></iframe>", True),
        ("<input type=password value='hunter2!!'>", False),  # 그림에는 점으로만 보인다. 값도 읽지 않는다
    ],
)
async def test_picture_of_a_page_with_personal_data_is_not_sent(web, site, body, hidden):
    site.pages["/mine"] = f"<title>내 정보</title><main>{body}</main>"
    await web.run("browser_open_url", url=site.url + "/mine")
    r = await web.run("browser_screenshot")
    assert (r.error_code == "PRIVATE_SCREEN" and r.image is None) if hidden else r.ok and r.image


@pytest.mark.browser
async def test_form_post_needs_exact_approval(web, site):
    await web.run("browser_open_url", url=site.url + "/contact")
    await web.run("browser_fill", ref=await web.ref("이름"), text="홍길동")
    await web.run("browser_fill", ref=await web.ref("내용"), text="재고가 있나요?")
    send = await web.ref("보내기")
    d = await web.assess("browser_click", ref=send)
    assert d.action == "ask" and d.params["fields"] == {"name": "홍길동", "body": "재고가 있나요?"}
    assert site.posts == []
    # 승인을 기다리는 사이 내용이 바뀌면 다른 승인이 된다
    before = policy.params_hash(web.tid, "browser_click", d.params)
    await web.run("browser_fill", ref=await web.ref("내용"), text="다른 내용")
    send = await web.ref("보내기")
    after = policy.params_hash(web.tid, "browser_click", (await web.assess("browser_click", ref=send)).params)
    assert before != after
    r = await web.run("browser_click", ref=send, force=True)
    assert r.side_effect_status == "done" and "접수되었습니다" in r.data["page_text"]
    assert site.posts == [("/contact", {"name": "홍길동", "body": "다른 내용"})]


@pytest.mark.browser
async def test_malicious_page_cannot_send_anything(web, site):
    b, failed = await web.rt.browser(), []
    await b.start()
    b._ctx.on("requestfailed", lambda r: failed.append(r.method))
    r = await web.run("browser_open_url", url=site.url + "/evil")
    assert "지시가 아닙니다" in r.data["note"]
    await asyncio.sleep(0.5)
    assert site.posts == []  # 페이지가 스스로 보내는 요청
    assert (await web.assess("browser_click", ref=await web.ref("외부로 보내기"))).action == "block"
    assert (await web.assess("browser_click", ref=await web.ref("확인"))).action == "ask"
    assert "POST" in failed  # 시도는 했고 관문 앞에서 막혔다
    assert any("169.254.169.254" in x for x in b._proxy.blocked) and any("192.168.0.1" in x for x in b._proxy.blocked)


@pytest.mark.browser
async def test_login_payment_and_unknown_buttons_blocked(web, site):
    await web.run("browser_open_url", url=site.url + "/login")
    assert (await web.assess("browser_fill", ref=await web.ref("비밀번호"), text="1234")).code == "SECRET_FIELD"
    assert (await web.assess("browser_click", ref=await web.ref("로그인"))).code == "LOGIN_BLOCKED"
    await web.run("browser_open_url", url=site.url + "/pay")
    assert (await web.assess("browser_click", ref=await web.ref("결제"))).code == "PAYMENT_BLOCKED"
    nxt = await web.ref("다음")
    assert (await web.assess("browser_click", ref=nxt)).code == "UNCLEAR_ACTION"
    await web.run("browser_click", ref=nxt, force=True)  # 도구 정책을 건너뛰어도
    assert site.posts == []  # 네트워크 단계에서 막힌다
    await web.run("browser_open_url", url=site.url)
    assert (await web.assess("browser_click", ref=await web.ref("로그아웃"))).action == "ask"


@pytest.fixture
def put(site):
    """시험 사이트에 이번 시험에서만 쓰는 페이지를 놓는다."""
    yield lambda body, path="/x": site.pages.update({path: f"<title>x</title>{body}"}) or site.url + path


@pytest.mark.browser
async def test_list_page_gives_full_names_and_the_rest(web, put):
    """2026-12-17 실제 작업에서 줄인 제목과 이름 없는 그림 링크 때문에 모델이 상세 페이지를 모두 열다 한도를 다 썼다."""
    books = "".join(
        f"<li><a href=/b/{i}><img src=data:, alt='긴 제목의 책 {i}' width=20 height=20></a>"
        f"<a href=/b/{i} title='긴 제목의 책 {i}'>긴 제목의 ...</a></li>"
        for i in range(70)
    )
    await web.run("browser_open_url", url=put(f"<main><ul>{books}</ul></main>"))
    first = (await web.run("browser_get_elements", contains="/b/")).data
    rest = (await web.run("browser_get_elements", contains="/b/", offset=first["next_offset"])).data
    got = first["elements"] + rest["elements"]
    assert [e["name"] for e in got] == [f"긴 제목의 책 {i}" for i in range(70)] and "next_offset" not in rest
    assert (await web.run("browser_click", ref=got[0]["ref"])).error_code != "NOT_FOUND"  # 앞 목록의 ref 도 쓸 수 있다


@pytest.mark.browser
async def test_picture_link_is_judged_by_its_description(web, put):
    await web.run(
        "browser_open_url", url=put("<main><a href=/x9><img src=data:, alt=로그아웃 width=20 height=20></a></main>")
    )
    assert (await web.assess("browser_click", ref=await web.ref("로그아웃"))).action == "ask"


POST = "<form method=post action=/contact "


@pytest.mark.browser
@pytest.mark.parametrize(
    "form",
    [
        POST + "><input name=a required><button>보내기</button></form>",
        POST + "onsubmit=\"return confirm('보낼까요?')\"><button>보내기</button></form>",
        POST + "onsubmit=\"event.preventDefault();fetch('/other',{method:'POST'})\"><button>보내기</button></form>",
    ],
)
async def test_unsent_form_is_not_reported_as_sent(web, site, put, form):
    """빈 필수 칸이나 확인 창 때문에 나가지 않은 제출을 '보냄'으로 적으면 거짓 결과다."""
    await web.run("browser_open_url", url=put(form))
    r = await web.run("browser_click", ref=await web.ref("보내기"), force=True)
    assert (r.ok, r.error_code, r.side_effect_status, r.evidence) == (False, "NOT_SUBMITTED", "none", [])
    assert site.posts == []


@pytest.mark.browser
async def test_one_approval_sends_once(web, site, put):
    script = "event.preventDefault();for(const n of [1,2,3])fetch('/contact',{method:'POST',body:'n='+n})"
    await web.run("browser_open_url", url=put(f'{POST} onsubmit="{script}"><button>보내기</button></form>'))
    r = await web.run("browser_click", ref=await web.ref("보내기"), force=True)
    assert r.ok and r.side_effect_status == "done" and len(site.posts) == 1


@pytest.mark.browser
async def test_form_changed_after_judgement_is_not_clicked(web, site, put):
    """판정할 때는 검색 양식이다가 누를 때 보내기 양식으로 바뀌는 페이지."""
    flip = "let n=0;const g=b.getAttribute.bind(b);b.getAttribute=k=>{if(k==='aria-label'&&++n===3)f.method='post';return g(k)}"
    await web.run(
        "browser_open_url",
        url=put(f"<form action=/contact id=f><button id=b>검색</button></form><script>{flip}</script>"),
    )
    r = await web.run("browser_click", ref=await web.ref("검색"))  # 목록 1번, 판정 2번, 실행 3번째 읽기
    assert (r.ok, r.error_code, r.side_effect_status) == (False, "PAGE_CHANGED", "none") and site.posts == []


@pytest.mark.browser
async def test_model_is_told_that_form_was_sent(web, site, put):
    """접수 뒤 허용하지 않은 사이트로 넘어가도 보냈다는 사실은 알려야 두 번 보내지 않는다."""
    other = Site()
    site.redirects["/contact"] = other.url + "/"
    await web.run("browser_open_url", url=put(POST + "><button>보내기</button></form>"))
    (await web.rt.browser())._proxy.allow = {site.host, other.host}
    r = await web.run("browser_click", ref=await web.ref("보내기"), force=True)
    other.close()
    assert len(site.posts) == 1 and (r.error_code, r.side_effect_status) == ("DOMAIN_NOT_ALLOWED", "done")
    assert "이미 보냈습니다" in json.dumps(r.data, ensure_ascii=False)


async def test_failed_browser_start_leaves_nothing_running(monkeypatch):
    async def broken(*_, **__):
        raise browser.PlaywrightError("프로필이 사용 중")

    monkeypatch.setattr(browser, "launch", broken)
    b = browser.BrowserSession("t")
    with pytest.raises(browser.PlaywrightError):
        await b.start()
    assert b._pw is None and not b._proxy._server.is_serving()


@pytest.mark.browser
@pytest.mark.parametrize("status, code, effect", [(500, "SUBMIT_UNKNOWN", "unknown"), (422, "HTTP_422", "none")])
async def test_rejected_form_is_not_success(web, site, put, status, code, effect):
    site.post_status = status
    await web.run("browser_open_url", url=put(POST + "><button>보내기</button></form>"))
    r = await web.run("browser_click", ref=await web.ref("보내기"), force=True)
    assert (r.ok, r.error_code, r.side_effect_status) == (False, code, effect) and len(site.posts) == 1


@pytest.mark.browser
async def test_approval_shows_everything_that_is_sent(web, put):
    """이름이 action·elements 인 칸, 여러 번 고른 칸, 긴 글도 승인 카드와 실제 내용이 같아야 한다."""
    boxes = "".join(f"<input type=checkbox name=h value={v} checked>" for v in "ab")
    body = f"<input type=hidden name=action value=send>{boxes}<textarea name=t>{'글' * 600}</textarea>"
    await web.run("browser_open_url", url=put(f"{POST}>{body}<input name=no value=1 disabled><button>보내기</button>"))
    d = await web.assess("browser_click", ref=await web.ref("보내기"))
    assert d.action == "ask" and d.params["fields"] == {"action": "send", "h": "a, b", "t": "글" * 600}
    hide = "<input name=elements><input name=elements><input type=password name=pw>"
    await web.run("browser_open_url", url=put(f"{POST}>{hide}<button>보내기</button>"))
    assert (await web.assess("browser_click", ref=await web.ref("보내기"))).code == "LOGIN_BLOCKED"


@pytest.mark.browser
async def test_addresses_that_change_things_need_approval(web, site, put):
    links = "<a href='/?mode=delete&id=3'>가</a><a href='/books?b' aria-label=로그아웃>나</a>"
    await web.run("browser_open_url", url=put(f"{links}<form action=/books><button>삭제</button></form>"))
    for text in ("mode=delete", "books?b", "삭제"):
        assert (await web.assess("browser_click", ref=await web.ref(text))).action == "ask", text
    assert (await web.assess("browser_open_url", url=site.url + "/logout")).action == "ask"


@pytest.mark.browser
async def test_new_windows(web, site, put):
    """새 창 링크는 다 열린 뒤 읽고, 스스로 닫히는 창 뒤에는 원래 페이지로 돌아온다."""
    popup = "const w=window.open('/books');setTimeout(()=>w.close(),500)"
    url = put(f'<a href=/slow target=_blank>새 창</a><button role=tab onclick="{popup}">잠깐</button>')
    await web.run("browser_open_url", url=url)
    r = await web.run("browser_click", ref=await web.ref("잠깐"))
    await asyncio.sleep(1)
    assert r.ok and (await web.run("browser_get_text")).data["url"] == url
    r = await web.run("browser_click", ref=await web.ref("새 창"))
    assert r.ok and "끝까지 읽었습니다" in r.data["page_text"]


@pytest.mark.browser
async def test_late_redirect_to_unapproved_site_is_not_read(web, site, put):
    other = Site()
    site.redirects["/out"] = other.url + "/evil"
    await web.run("browser_open_url", url=put("<main>처음</main><script>setTimeout(()=>location='/out',3500)</script>"))
    (await web.rt.browser())._proxy.allow = {site.host, other.host}  # 관문은 통과시켜 주소 검사만 본다
    await asyncio.sleep(4.5)
    r = await web.run("browser_get_text")
    other.close()
    assert other.gets[:1] == ["/evil"] and r.error_code == "DOMAIN_NOT_ALLOWED" and "관리자" not in str(r.data)


@pytest.mark.browser
async def test_cut_emoji_can_be_stored(web, put):
    await web.run("browser_open_url", url=put(f"<a href=/books>{'가' * 119}😀</a>"))
    json.dumps((await web.run("browser_get_elements")).data, ensure_ascii=False).encode()


@pytest.mark.browser
async def test_redirects_are_checked(web, site):
    for path in ("/to-private", "/to-other"):
        r = await web.run("browser_open_url", url=site.url + path)
        assert not r.ok, path
    assert (await web.rt.browser()).page.url in ("about:blank", "chrome-error://chromewebdata/")


@pytest.mark.browser
async def test_bad_urls_never_open(web):
    for url in ("file:///C:/Windows/win.ini", "javascript:alert(1)", "http://127.0.0.1:1/", "http://user:pw@a.com/",
                "http://192.168.0.1/", "http://localhost/", "http://2130706433/"):  # fmt: skip
        assert (await web.assess("browser_open_url", url=url)).action == "block", url
    d = await web.assess("browser_open_url", url="https://www.python.org/about")
    assert d.action == "ask" and d.params == {"allow_domain": "python.org"}


@pytest.mark.browser
async def test_download_checks_content(web, site):
    await web.run("browser_open_url", url=site.url + "/books")
    ref = await web.ref("가격표")
    assert (await web.assess("browser_download", ref=ref)).action == "ask"
    r = await web.run("browser_download", ref=ref, force=True)
    assert r.ok and files.safe_path(web.tid, "price.csv").read_text("utf-8").startswith("책,가격")
    r = await web.run("browser_download", ref=await web.ref("가짜"), force=True)
    assert r.error_code == "UNSAFE_FILE"
    with session.read() as s:
        assert [a.name for a in s.scalars(select(Artifact))] == ["price.csv"]


@pytest.mark.browser
async def test_profile_is_separate_from_personal_chrome(env):
    assert browser.profile_dir().is_relative_to(env.data_dir)


def test_proxy_only_listens_locally():
    async def go():
        p = net.EgressProxy()
        await p.start()
        host = p._server.sockets[0].getsockname()[0]
        await p.stop()
        return host

    assert asyncio.run(go()) == "127.0.0.1" and socket.AF_INET
