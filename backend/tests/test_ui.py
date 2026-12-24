"""A24 비서 화면을 실제 브라우저로 눌러 본다. A19 · A21 공개 페이지와 가상 데스크톱까지 이어지는 일은 따로 표시한다."""

import re

import pytest
from playwright.sync_api import Page, expect, sync_playwright

from app.core.config import ROOT, get_config
from app.core.util import now_iso
from app.db.session import put_setting, write
from tests.test_process import Server, server  # noqa: F401

pytestmark = pytest.mark.e2e


@pytest.fixture
def page(server, monkeypatch):  # noqa: F811
    if not (ROOT / "apps/web/out/index.html").exists():
        pytest.skip("화면을 먼저 빌드해야 합니다: apps/web 에서 npm ci 와 npm run build")
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(get_config().browsers_dir))
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, locale="ko-KR", accept_downloads=True)
        p = ctx.new_page()
        p.set_default_timeout(20_000)
        expect.set_options(timeout=20_000)
        bad = []
        p.on("pageerror", lambda e: bad.append(str(e)))
        p.on("console", lambda m: m.type == "error" and bad.append(m.text))
        p.goto(f"http://127.0.0.1:{server.port}/")
        yield p
        b.close()
    assert not bad


def say(page: Page, text: str):
    page.get_by_label("맡길 일이나 하고 싶은 말").fill(text)
    page.keyboard.press("Enter")


def new_talk(page: Page, text: str):
    page.get_by_role("link", name="새로 말하기").click()
    expect(page.get_by_role("heading", name="최근 대화")).to_be_visible()
    say(page, text)


def tab_to(page: Page, name: str):
    """마우스 없이 그 버튼까지 간다. 초점 표시가 보이는지도 확인한다."""
    for _ in range(40):
        page.keyboard.press("Tab")
        text, outline = page.evaluate(
            "() => [document.activeElement.innerText, getComputedStyle(document.activeElement).outlineStyle]"
        )
        if (text or "").strip() == name:
            assert outline != "none"
            return
    raise AssertionError(f"키보드로 ‘{name}’에 갈 수 없습니다.")


def test_everyday_use_with_keyboard(page, site):
    # 첫 화면: 인사와 입력창. 연습 모드인 것을 숨기지 않는다
    expect(page.get_by_role("heading", level=1)).to_be_visible()
    expect(page.get_by_text("지금은 연습 모드입니다")).to_be_visible()
    box = page.get_by_label("맡길 일이나 하고 싶은 말")
    expect(box).to_be_focused()

    # 한글을 조합하는 중의 Enter 는 보내기가 아니다
    box.fill("안녕")
    box.dispatch_event("keydown", {"key": "Enter", "isComposing": True, "bubbles": True})
    page.wait_for_timeout(300)
    expect(box).to_have_value("안녕")

    # 말로 맡기기 → 확인 쪽지 → 키보드로 시작 → 결과
    say(page, f"{site.url}/books 를 확인해 책 목록.md 로 저장해 줘")
    expect(page.get_by_role("heading", name="이 일을 시작할까요?")).to_be_visible()
    if page.get_by_label("가상 데스크톱").is_checked():
        page.get_by_label("가상 데스크톱").uncheck()
    tab_to(page, "시작하기")
    page.keyboard.press("Enter")
    card = page.get_by_role("article")
    expect(card.get_by_text("끝냄", exact=True)).to_be_visible()
    with page.expect_download() as got:
        card.get_by_role("link", name=re.compile(r"목록\.md$")).click()
    assert "느린 산책 15,000원" in got.value.path().read_text("utf-8")

    # 자세히 보기는 접혀 있다가 열고, Esc 로 닫는다
    panel = page.get_by_role("complementary", name="작업 자세히 보기")
    expect(panel).to_have_count(0)
    page.get_by_role("button", name="자세히 보기").click()
    expect(panel.get_by_alt_text("비서가 마지막으로 본 화면")).to_be_visible()
    expect(panel.get_by_text("비용 없음")).to_be_visible()
    page.keyboard.press("Escape")
    expect(panel).to_have_count(0)

    # 기억: 말로 저장 → 새 대화에서 참고 → 화면에서 지우기
    new_talk(page, "나는 세 줄로 짧게 정리한 답을 좋아해. 기억해 줘")
    expect(page.get_by_text("기억했어요.")).to_be_visible()
    new_talk(page, "짧게 정리한 답이 뭐가 있을까?")
    expect(page.get_by_text("기억 1개를 참고했어요")).to_be_visible()
    page.get_by_role("link", name="기억", exact=True).click()
    page.get_by_role("button", name="지우기").click()
    page.get_by_role("dialog").get_by_role("button", name="지우기").click()
    expect(page.get_by_text("아직 기억이 없습니다.")).to_be_visible()

    # 비상 정지: 어느 화면에서든 누르면 새 일을 받지 않는다
    page.get_by_role("button", name="비상 정지").click()
    expect(page.get_by_text("비상 정지 중입니다.")).to_be_visible()
    page.get_by_role("link", name="홈", exact=True).click()
    page.get_by_label("맡길 일이나 하고 싶은 말").fill("안녕")
    expect(page.get_by_role("button", name="보내기")).to_be_disabled()
    page.get_by_role("button", name="해제하기").click()
    expect(page.get_by_role("button", name="보내기")).to_be_enabled()

    # 비용과 설정
    page.get_by_role("link", name="비용", exact=True).click()
    expect(page.get_by_text("지금까지 $0.00 썼습니다")).to_be_visible()
    page.get_by_role("link", name="설정", exact=True).click()
    page.get_by_label("화면과 대화에서 쓸 이름").fill("단비")
    page.get_by_role("button", name="이름 바꾸기").click()
    expect(page.get_by_role("banner").get_by_text("단비")).to_be_visible()
    assert page.get_by_role("radio", name=re.compile("^K-EXAONE")).is_disabled()  # 조건이 갖춰지기 전에는 고를 수 없다


@pytest.mark.parametrize("width", [320, 390, 768, 1440])
def test_every_screen_fits(page, width):
    page.set_viewport_size({"width": width, "height": 800})
    for path in ("/", "/tasks/", "/memory/", "/budget/", "/settings/"):
        page.goto(page.url.split("/", 3)[0] + "//" + page.url.split("/", 3)[2] + path)
        expect(page.get_by_role("heading", level=1)).to_be_visible()
        wide = page.evaluate(
            "() => [...document.querySelectorAll('main *, header *')]"
            ".filter(e => !e.closest('.scroll, .hidden, nav') && e.getBoundingClientRect().right > innerWidth + 1)"
            ".map(e => e.className || e.tagName)"
        )
        assert not wide, path


@pytest.fixture
def unlocked(monkeypatch):
    """설정 파일에서 이 PC 다루기를 풀어 둔 상태. 시험 서버에는 모델이 없어 실제로 움직이지는 않는다."""
    monkeypatch.setenv("ENABLE_HOST_CONTROL", "true")


def test_this_pc_needs_to_be_switched_on(unlocked, page, tmp_path):
    def form():
        page.get_by_role("link", name="맡긴 일", exact=True).click()
        page.get_by_text("일을 직접 적어 맡기기").click()

    form()
    expect(page.get_by_label("이 PC", exact=True)).to_be_disabled()
    page.get_by_role("link", name="설정에서 먼저 켜").click()
    section = page.locator("#windows")
    expect(section.get_by_text("Ctrl+Alt+F10")).to_be_visible()
    section.get_by_role("switch", name=re.compile("비서가 이 PC를 다루는 것을 허락")).click()
    band = page.get_by_text("이 PC 다루기가 켜져 있습니다")
    expect(band).to_be_visible()
    section.screenshot(path=tmp_path / "settings.png")

    form()
    expect(page.get_by_label("격리된 화면")).to_be_checked()  # 켜 두어도 기본은 격리된 화면이다
    page.get_by_label("이 PC", exact=True).check()
    expect(page.get_by_text("이 PC의 마우스와 키보드가 저절로 움직입니다")).to_be_visible()
    expect(page.get_by_text("쓸 도구")).to_have_count(0)
    page.get_by_label("할 일").fill("계산기를 열고 1 더하기 2를 계산해줘.")
    page.locator("form.slip").screenshot(path=tmp_path / "form.png")
    page.get_by_role("button", name="이 PC에서 시작하기").click()
    card = page.get_by_role("article")
    expect(card.get_by_text("이 PC에서, 마우스를 움직여 누르기")).to_be_visible()
    expect(card.get_by_text("K-EXAONE을 쓰지 않도록")).to_be_visible()  # 다른 모델로 넘기지 않고 멈춘다
    expect(card.get_by_role("button", name="이어서 하기")).to_be_visible()
    card.get_by_role("button", name="자세히 보기").click()
    page.screenshot(path=tmp_path / "card.png")

    expect(band).to_be_in_viewport()  # 대화를 아래로 내려도 늘 보인다
    page.get_by_role("button", name="이 PC 다루기 끄기").click()
    expect(band).to_have_count(0)


@pytest.fixture
def checked(monkeypatch):
    """첫 연결은 마쳤고 Console 금액은 아직 맞춰 보지 못한 상태. 키는 가짜이고 이 시험은 모델을 부르지 않는다."""
    keys = {"ANTHROPIC_API_KEY": "test-key", "ALLOW_LIVE_API": "true", "MODEL_PROVIDER": "auto"}
    monkeypatch.setattr(Server, "extra", keys)
    first = {
        "at": now_iso(), "ok": True, "console": "waiting", "requested": "claude-haiku-5-5", "micro": 5,
        "answered": "claude-haiku-5-5", "text": "서울", "input_tokens": 29, "output_tokens": 4, "latency_ms": 562,
    }  # fmt: skip
    with write() as s:
        put_setting(s, "live_consent", True)
        put_setting(s, "claude_check", first)


def test_only_the_user_starts_and_ends_the_haiku_trial(checked, page, tmp_path):
    page.get_by_role("link", name="설정", exact=True).click()
    section = page.locator("#models")
    start = section.get_by_role("button", name="Haiku 비교 시험 허락하기")
    expect(start).to_be_enabled()
    expect(section.get_by_text("최대 $0.50, 시험 하나에 최대 $0.05")).to_be_visible()
    start.click()
    expect(section.get_by_text("허락한 상태입니다")).to_be_visible()
    expect(
        section.get_by_role("button", name="같습니다", exact=True)
    ).to_be_visible()  # Console 확인은 그대로 남아 있다
    section.screenshot(path=tmp_path / "trial.png")
    section.get_by_role("button", name="허락 거두기").click()
    expect(section.get_by_text("지난 허락은")).to_be_visible()
    expect(start).to_be_enabled()


def test_only_possible_combinations_can_be_chosen(page, tmp_path):
    """모델마다 할 수 있는 것만 고르게 하고, 못 하는 것은 이유를 보여 준다. 유료면 한도와 보내는 곳을 적는다."""

    def connected(route):
        """모든 모델이 연결된 것처럼 보이게 한다. 나머지는 서버가 준 그대로다."""
        r = route.fetch()
        body = r.json()
        for m in body["models"]:
            m["blocker"] = None
        body["auto"] = "k-exaone"  # 무료 모델이 연결되면 서버가 이렇게 알려 준다
        body["claude"]["first_check"] = {
            "at": "2026-12-22T01:00:00.000000Z", "ok": True, "console": "waiting", "requested": "claude-haiku-5-5",
            "answered": "claude-haiku-5-5", "text": "서울", "input_tokens": 26, "output_tokens": 5, "cache_tokens": 0,
            "latency_ms": 900, "micro": 6,
        }  # fmt: skip
        route.fulfill(response=r, json=body)

    def form():
        page.get_by_role("link", name="맡긴 일", exact=True).click()
        page.get_by_text("일을 직접 적어 맡기기").click()

    form()
    page.get_by_text("모델과 방식: 자동").click()
    picker = page.locator(".pick")
    assert picker.get_by_role("radio", name=re.compile("Opus 5.6")).is_disabled()  # 연결하기 전에는 이유와 함께 막힌다
    expect(picker.get_by_text("지금 고를 수 없음").first).to_be_visible()
    expect(picker.get_by_text("Sonnet 5.5")).to_have_count(0)

    def only_claude(route):
        r = route.fetch()
        body = r.json() | {"auto": "k-exaone"}
        for m in body["models"]:
            m["blocker"] = (
                {"code": "NO_KEY", "message": "EXAONE_API_KEY가 설정되지 않았습니다."}
                if m["id"] == "k-exaone"
                else None
            )
        route.fulfill(response=r, json=body)

    page.route("**/api/models", only_claude)
    page.reload()
    form()
    page.get_by_text("모델과 방식: 자동 (무료, 지금 쓸 수 없음)").click()
    expect(
        picker.get_by_text("유료인 Claude로 저절로 바꾸지 않습니다")
    ).to_be_visible()  # 유료로 바뀌지 않는다고 알린다
    page.unroute("**/api/models")

    page.route("**/api/models", connected)
    page.reload()
    form()
    page.get_by_label("할 일").fill("계산기를 열어 줘")
    page.get_by_label("가상 데스크톱").check()
    page.get_by_text("모델과 방식: 자동 (무료), 글로 보기").click()
    assert picker.get_by_role("radio", name=re.compile("^그림으로 보기")).is_disabled()  # 무료 모델은 그림을 못 본다
    picker.get_by_role("radio", name=re.compile("Sonnet 5.6")).check()
    expect(page.get_by_text("모델과 방식: Claude Sonnet 5.6 (유료), 그림으로 보기")).to_be_visible()
    expect(picker.get_by_text("많아야 $0.50까지 쓰고")).to_be_visible()
    expect(picker.get_by_text("그림을 Anthropic에 보냅니다")).to_be_visible()
    picker.get_by_role("radio", name=re.compile("^글로 보기")).check()
    picker.get_by_label("사고 수준").select_option(label="낮음")
    page.locator("form.slip").screenshot(path=tmp_path / "picker.png")
    with page.expect_request(lambda r: r.url.endswith("/api/tasks") and r.method == "POST") as sent:
        page.get_by_role("button", name="시작하기", exact=True).click()
    assert {k: sent.value.post_data_json[k] for k in ("model", "screen_mode", "effort")} == {
        "model": "claude-sonnet-5-6", "screen_mode": "accessibility", "effort": "low",
    }  # fmt: skip
    # 화면에서만 연결된 것처럼 꾸몄다. 서버는 허락이 없는 유료 모델을 부르지 않고 멈춘다
    expect(page.get_by_role("article").get_by_text("고른 모델 Claude Sonnet 5.6을 쓸 수 없습니다")).to_be_visible()
    page.get_by_role("link", name="설정", exact=True).click()
    expect(page.get_by_text("앱이 계산한 요금")).to_be_visible()
    page.locator(".provider").nth(1).screenshot(path=tmp_path / "claude.png")
    page.get_by_role("link", name="비용", exact=True).click()
    expect(page.get_by_text("이 앱을 만드는 데 쓴 Claude Code 요금은 들어 있지 않습니다")).to_be_visible()
    page.screenshot(path=tmp_path / "budget.png", full_page=True)
    page.unroute_all()


@pytest.mark.web
@pytest.mark.gui
def test_memory_web_desktop_result(page, site):
    """A19 공개 페이지 2곳 · A21 기억 → 웹 조사 → 가상 데스크톱 문서 → 점검된 결과."""
    say(page, "나는 2줄로 정리한 답을 좋아해. 기억해 줘")
    expect(page.get_by_text("기억했어요.")).to_be_visible()
    new_talk(
        page,
        "https://example.com/ 과 https://www.iana.org/help/example-domains 내용을 확인해서 조사.txt 문서로 저장해 줘",
    )
    page.get_by_label("묻지 않고 열어도 되는 사이트").fill("")
    page.get_by_role("button", name="시작하기").click()
    card = page.get_by_role("article")
    for host in ("example.com", "www.iana.org"):
        ask = page.get_by_role("region", name="승인 요청").filter(has_text=host)
        ask.get_by_role("button", name="승인하기").click()
        expect(page.locator(".stamp")).to_be_visible()
    expect(card.get_by_text("끝냄", exact=True)).to_be_visible(timeout=120_000)
    expect(card.get_by_text("결과 점검 통과")).to_be_visible()
    card.get_by_text("직접 열어 본 페이지 2곳").click()
    expect(card.get_by_role("link", name=re.compile("Example"))).to_have_count(2)
    with page.expect_download() as got:
        card.get_by_role("link", name="조사.txt").click()
    text = got.value.path().read_text("utf-8")
    assert "https://example.com/" in text and "https://www.iana.org/help/example-domains" in text
    assert [len(re.findall("^- ", part, re.M)) for part in text.split("■")[1:]] == [2, 2]  # 기억한 취향대로 2줄씩


@pytest.mark.gui
def test_take_over_desktop_then_resume(page, site, tmp_path):
    """멈춘 동안 가상 데스크톱을 직접 만지고, 이어서 하기로 돌려준다."""
    page.get_by_role("link", name="맡긴 일").click()
    page.get_by_text("일을 직접 적어 맡기기").click()
    page.get_by_label("할 일").fill("“우유, 달걀, 대파”를 장보기.txt 문서로 저장해 줘")
    page.get_by_label("웹 브라우저").uncheck()
    page.get_by_label("가상 데스크톱").check()
    page.get_by_role("button", name="시작하기").click()
    card = page.get_by_role("article")
    card.get_by_role("button", name="자세히 보기").click()
    panel = page.get_by_role("complementary", name="작업 자세히 보기")
    expect(panel.get_by_alt_text("비서가 마지막으로 본 화면")).to_be_visible(timeout=40_000)
    card.get_by_role("button", name="일시정지").click()
    expect(card.get_by_role("button", name="이어서 하기")).to_be_visible()

    panel.get_by_role("button", name="화면을 직접 조작하기").click()
    screen = panel.get_by_alt_text("가상 데스크톱 화면. 누르면 그 자리를 클릭합니다.")
    expect(screen).to_be_visible()
    before = screen.get_attribute("src")
    screen.click()
    expect(screen).not_to_have_attribute("src", before)
    panel.get_by_label("입력할 글").fill("두부도 추가")
    panel.get_by_role("button", name="입력", exact=True).click()
    expect(panel.get_by_label("입력할 글")).to_have_value("")
    page.screenshot(path=tmp_path / "takeover.png")

    card.get_by_role("button", name="이어서 하기").click()
    expect(card.get_by_text("끝냄", exact=True)).to_be_visible(timeout=90_000)
    expect(panel.get_by_role("button", name="화면을 직접 조작하기")).to_have_count(0)  # 끝난 뒤에는 만질 수 없다

    # 끝난 작업의 화면 그림은 설정에서 바로 지울 수 있다
    page.get_by_role("link", name="설정").click()
    page.get_by_role("button", name="지금 모두 지우기").click()
    page.screenshot(path=tmp_path / "clear-screens.png")
    page.get_by_role("dialog").get_by_role("button", name="모두 지우기").click()
    expect(page.get_by_text(re.compile(r"화면 그림 \d+장을 지웠습니다."))).to_be_visible()
    expect(page.get_by_text("지금 0장이")).to_be_visible()
    expect(page.get_by_role("button", name="지금 모두 지우기")).to_have_count(0)
