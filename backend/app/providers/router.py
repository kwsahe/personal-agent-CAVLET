"""어떤 모델에게 맡길지 정하고 그 이유를 남긴다.

자동 선택 정책(사용자 지시, docs/adr/0004):
- 글로 하는 일(대화·의도 파악·계획·기억 정리·글로 읽는 브라우저) → K-EXAONE
- 화면을 보는 일(그림·가상 데스크톱), 어려운 일과 오류 복구 → Claude (기존 예산 한도 그대로)
- 가상 데스크톱은 Claude 를 연결하지 않았거나 사용자가 K-EXAONE 을 고르면 글로 다루는 방식으로 K-EXAONE 이 맡는다.
  한 작업 안에서는 방식을 바꾸지 않는다(docs/adr/0005).
- K-EXAONE 의 도구 호출이 실제로 확인되기 전에는 자동으로 쓰지 않는다.
"""

from dataclasses import dataclass
from typing import Any, Protocol

from app.budget import guard
from app.core.config import get_config
from app.db.models import Task
from app.db.session import get_setting, read
from app.providers import exaone_policy
from app.providers.base import ModelProvider
from app.providers.exaone_policy import Blocker
from app.providers.models import EXAONE, MODELS, PRACTICE, label


class Unavailable(Exception):
    """지금 이 작업을 맡을 모델이 없다. 사용자가 풀 수 있는 이유를 담는다."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


@dataclass
class Route:
    provider: ModelProvider
    model: str
    reason: str

    @property
    def practice(self) -> bool:
        return self.model == PRACTICE

    @property
    def desktop_mode(self) -> str | None:
        return MODELS[self.model].desktop_mode if self.model in MODELS else None


class Router(Protocol):
    def pick(
        self, task: Task, messages: list[dict[str, Any]], avoid: list[str], desktop_mode: str | None = None
    ) -> Route: ...

    def can_switch(self, task: Task) -> bool: ...


def claude_conditions() -> dict[str, bool]:
    """실제 Claude 를 쓰기 위한 조건. 키 값은 절대 내보내지 않고 있는지만 알린다."""
    cfg = get_config()
    with read() as s:
        consent = bool(get_setting(s, "live_consent", False))
    return {
        "api_key": cfg.has_key(),
        "allow_live_api": cfg.allow_live_api,
        "provider": cfg.model_provider in ("claude", "auto"),
        "consent": consent,
    }


_CLAUDE_SETUP = {
    "provider": "설정 파일의 MODEL_PROVIDER가 Claude를 쓰지 않도록 되어 있습니다.",
    "api_key": "ANTHROPIC_API_KEY가 설정되지 않았습니다.",
    "allow_live_api": "유료 호출이 잠겨 있습니다(ALLOW_LIVE_API).",
    "consent": "Claude 유료 사용을 아직 허락하지 않았습니다.",
}


def claude_blocker() -> Blocker | None:
    conditions = claude_conditions()
    for name, message in _CLAUDE_SETUP.items():
        if not conditions[name]:
            return Blocker(f"CLAUDE_{name.upper()}", message, True)
    try:
        with read() as s:
            guard.check_open(s, get_config())
    except guard.BudgetBlocked as e:
        return Blocker(e.code, e.message)
    return None


def _has_image(o: Any) -> bool:
    if isinstance(o, dict):
        return o.get("type") == "image" or any(_has_image(v) for v in o.values())
    return isinstance(o, list) and any(_has_image(v) for v in o)


class ModelRouter:
    """시험에서는 실제 공급자 대신 FakeProvider 를 넣는다."""

    def __init__(
        self,
        claude: ModelProvider | None = None,
        exaone: ModelProvider | None = None,
        practice: ModelProvider | None = None,
    ) -> None:
        self._made: dict[str, ModelProvider | None] = {"claude": claude, "exaone": exaone, "fake": practice}

    def _provider(self, name: str) -> ModelProvider:
        made = self._made[name]
        if made is None:
            if name == "claude":
                from app.providers.claude import ClaudeProvider

                made = ClaudeProvider()
            elif name == "exaone":
                from app.providers.exaone import ExaoneProvider

                made = ExaoneProvider()
            else:
                from app.providers.fake import FakeProvider

                made = FakeProvider()
            self._made[name] = made
        return made

    def _route(self, model: str, reason: str) -> Route:
        return Route(self._provider(MODELS[model].provider), model, reason)

    def can_switch(self, task: Task) -> bool:
        return task.environment != "windows" and task.model_choice == "auto" and claude_blocker() is None

    def pick(
        self, task: Task, messages: list[dict[str, Any]], avoid: list[str], desktop_mode: str | None = None
    ) -> Route:
        """desktop_mode 는 이 작업이 이미 쓰고 있는 가상 데스크톱 방식이다. 시작할 때는 비어 있다."""
        screen = "gui" in task.capabilities
        if task.environment == "windows":
            return self._this_pc(task)
        if task.model_choice != "auto":
            return self._manual(task.model_choice, screen, desktop_mode)

        ex, cl = exaone_policy.blocker(), claude_blocker()
        if (ex and ex.setup) and (cl and cl.setup):
            return self._route(PRACTICE, "연결된 AI 모델이 없어 연습 모드로 움직입니다.")

        cfg = get_config()
        claude, text = cfg.claude_model_default, ""
        if screen and (desktop_mode == "accessibility" or (desktop_mode is None and cl and cl.setup)):
            if ex:
                raise Unavailable(ex.code, ex.message)
            if not exaone_policy.verified():
                raise Unavailable("EXAONE_UNVERIFIED", "설정에서 K-EXAONE ‘연결 확인’을 먼저 실행해 주세요.")
            return self._route(
                EXAONE, "가상 데스크톱을 화면 그림 대신 글(요소 목록)로 다뤄 무료인 K-EXAONE에게 맡겼습니다."
            )
        if screen:
            why = "가상 데스크톱을 화면 그림으로 보고 조작하는 일은 Claude만 할 수 있습니다."
            if cl:
                raise Unavailable("NEEDS_CLAUDE", f"{why} {cl.message}")
            return self._route(claude, why)
        if _has_image(messages):
            text = "화면 그림을 봐야 해서 Claude에게 맡겼습니다."
        elif task.escalated:
            claude, text = cfg.claude_model_complex, "점검을 통과하지 못해 더 강한 모델에게 다시 맡겼습니다."
        elif "exaone" in avoid:
            text = "K-EXAONE으로 풀리지 않아 Claude로 이어 갑니다."

        ready = ex is None and exaone_policy.verified()
        if not text and ready:
            return self._route(EXAONE, "글로 하는 일이라 무료인 K-EXAONE에게 맡겼습니다.")
        if cl is None:
            if not text:
                text = ex.message if ex else "K-EXAONE의 도구 사용을 아직 확인하지 않았습니다."
                text = f"{text} 그래서 Claude에게 맡겼습니다."
            return self._route(claude, text)
        if ready and "exaone" not in avoid:
            return self._route(EXAONE, f"{cl.message} 그래서 K-EXAONE으로 이어 갑니다.")
        if ex is None and "exaone" not in avoid:
            raise Unavailable("EXAONE_UNVERIFIED", "설정에서 K-EXAONE ‘연결 확인’을 먼저 실행해 주세요.")
        raise Unavailable((ex or cl).code, (ex or cl).message)

    def _this_pc(self, task: Task) -> Route:
        """이 PC 는 지금 K-EXAONE 만 다룬다. 막혀도 비용이 드는 모델이나 연습 모드로 넘기지 않는다(docs/adr/0007)."""
        if task.model_choice not in ("auto", EXAONE):
            raise Unavailable("MODEL_UNSUITABLE", "이 PC를 다루는 일은 지금 K-EXAONE만 맡을 수 있습니다.")
        if b := exaone_policy.blocker():
            raise Unavailable(b.code, f"이 PC를 다루는 일은 K-EXAONE만 맡을 수 있습니다. {b.message}")
        if not exaone_policy.verified():
            raise Unavailable("EXAONE_UNVERIFIED", "설정에서 K-EXAONE ‘연결 확인’을 먼저 실행해 주세요.")
        return self._route(EXAONE, "이 PC의 화면을 글(요소 목록)로 읽어 무료인 K-EXAONE에게 맡겼습니다.")

    def _manual(self, choice: str, screen: bool, desktop_mode: str | None) -> Route:
        """사용자가 고른 모델만 쓴다. 다른 모델로 몰래 바꾸지 않는다."""
        info = MODELS.get(choice)
        if info is None:
            raise Unavailable("MODEL_UNKNOWN", f"모르는 모델입니다: {choice}")
        if screen and info.desktop_mode != (desktop_mode or info.desktop_mode):
            raise Unavailable(
                "MODEL_UNSUITABLE",
                f"{info.label}은 이 작업이 쓰던 가상 데스크톱 방식을 이어받을 수 없습니다. 새 작업으로 맡겨 주세요.",
            )
        stop = {"claude": claude_blocker, "exaone": exaone_policy.blocker}.get(info.provider)
        if stop and (b := stop()):
            raise Unavailable(b.code, f"고른 모델 {label(choice)}을 쓸 수 없습니다. {b.message}")
        return self._route(choice, "직접 고른 모델입니다.")


class Fixed:
    """공급자 하나만 쓰는 라우터. 시험용."""

    def __init__(self, provider: ModelProvider) -> None:
        self.provider = provider

    def pick(
        self, task: Task, messages: list[dict[str, Any]], avoid: list[str], desktop_mode: str | None = None
    ) -> Route:
        cfg = get_config()
        return Route(self.provider, cfg.claude_model_complex if task.escalated else cfg.claude_model_default, "시험")

    def can_switch(self, task: Task) -> bool:
        return False
