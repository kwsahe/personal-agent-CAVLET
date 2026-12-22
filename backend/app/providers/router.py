"""어떤 모델에게 맡길지 정하고 그 이유를 남긴다.

고르는 규칙(사용자 지시, docs/adr/0008):
- "자동"은 무료인 K-EXAONE 만 쓴다. 막히거나 점검을 통과하지 못해도 유료인 Claude 로 넘기지 않고 멈춰서 알린다.
- Claude 는 사용자가 작업마다 직접 고를 때 쓴다. K-EXAONE 을 쓰지 않도록 설정한 사람만 "자동"이 Claude 다.
- 데스크톱을 보는 방식(글, 그림)은 한 작업 안에서 바꾸지 않는다(docs/adr/0005).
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
from app.providers.models import EXAONE, MODELS, PRACTICE, ModelInfo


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
    desktop_mode: str | None = None  # 데스크톱을 보는 방식. 데스크톱을 쓰지 않는 일이면 비어 있다

    @property
    def efforts(self) -> tuple[str, ...]:
        return MODELS[self.model].efforts if self.model in MODELS else ()

    @property
    def practice(self) -> bool:
        return self.model == PRACTICE


class Router(Protocol):
    def pick(self, task: Task, messages: list[dict[str, Any]], desktop_mode: str | None = None) -> Route: ...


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


def auto_model(*, this_pc: bool = False) -> str:
    """지금 "자동"이 맡길 모델. K-EXAONE 을 쓰지 않도록 설정하고 Claude 만 허락한 사람에게는 유료일 수 있다."""
    ex = exaone_policy.blocker()
    if this_pc or not (ex and ex.setup):
        return EXAONE
    cl = claude_blocker()
    return PRACTICE if cl and cl.setup else get_config().claude_model_default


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

    def _route(self, model: str, reason: str, mode: str | None = None) -> Route:
        return Route(self._provider(MODELS[model].provider), model, reason, mode)

    def pick(self, task: Task, messages: list[dict[str, Any]], desktop_mode: str | None = None) -> Route:
        """desktop_mode 는 이 작업이 이미 쓰고 있는 데스크톱 방식이다. 시작할 때는 비어 있다.

        "자동"은 무료인 모델만 고른다. 비용이 드는 모델은 사용자가 직접 골랐을 때만 쓴다(docs/adr/0008).
        """
        screen = "gui" in task.capabilities
        want = (desktop_mode or task.screen_mode or None) if screen else None
        if task.model_choice != "auto":
            return self._chosen(task, want, screen)

        this_pc = task.environment == "windows"
        model = auto_model(this_pc=this_pc)
        if model == PRACTICE:
            return self._route(model, "연결된 AI 모델이 없어 연습 모드로 움직입니다.", "vision" if screen else None)
        if model != EXAONE:
            if cl := claude_blocker():
                raise Unavailable(cl.code, cl.message)
            mode = want or (MODELS[model].desktop_mode if screen else None)
            return self._route(model, "연결된 AI 모델이 Claude뿐입니다.", mode)
        if want == "vision":
            raise Unavailable(
                "NEEDS_CLAUDE", "화면 그림으로 다루는 일은 유료인 Claude만 할 수 있습니다. 모델을 직접 골라 주세요."
            )
        if ex := exaone_policy.blocker():
            raise Unavailable(ex.code, ex.message)
        if not exaone_policy.verified():
            raise Unavailable("EXAONE_UNVERIFIED", "설정에서 K-EXAONE ‘연결 확인’을 먼저 실행해 주세요.")
        if screen:
            what = "이 PC의 화면을" if this_pc else "가상 데스크톱을"
            why = f"{what} 그림 대신 글(요소 목록)로 다뤄 무료인 K-EXAONE에게 맡겼습니다."
            return self._route(EXAONE, why, "accessibility")
        return self._route(EXAONE, "글로 하는 일이라 무료인 K-EXAONE에게 맡겼습니다.")

    def _chosen(self, task: Task, want: str | None, screen: bool) -> Route:
        """사용자가 고른 모델만 쓴다. 막혀도 다른 모델로 바꾸지 않는다."""
        info = MODELS.get(task.model_choice)
        if info is None:
            raise Unavailable("MODEL_UNKNOWN", f"모르는 모델입니다: {task.model_choice}")
        if screen and (why := unsuitable(info, task.environment, want)):
            raise Unavailable("MODEL_UNSUITABLE", why)
        stop = {"claude": claude_blocker, "exaone": exaone_policy.blocker}.get(info.provider)
        if stop and (b := stop()):
            raise Unavailable(b.code, f"고른 모델 {info.label}을 쓸 수 없습니다. {b.message}")
        if info.retention_days and not retention_agreed():
            raise Unavailable(
                "RETENTION_CONSENT", f"{info.label}은 설정에서 30일 보관 조건에 동의한 뒤에 쓸 수 있습니다."
            )
        if task.environment == "windows":
            if info.provider == "exaone" and not exaone_policy.verified():
                raise Unavailable("EXAONE_UNVERIFIED", "설정에서 K-EXAONE ‘연결 확인’을 먼저 실행해 주세요.")
            want = "accessibility"
        return self._route(info.id, "직접 고른 모델입니다.", (want or info.desktop_mode) if screen else None)


def retention_agreed() -> bool:
    with read() as s:
        return bool(get_setting(s, "opus_consent"))


def unsuitable(info: ModelInfo, environment: str, mode: str | None) -> str | None:
    """이 모델로 이 데스크톱을 이 방식으로 다룰 수 없는 이유. 화면의 고르기 칸과 실제 실행이 같은 판정을 쓴다."""
    if environment == "windows":
        if not info.accessibility:
            return f"이 PC는 {info.label}로 다룰 수 없습니다. 실제 AI 모델만 맡을 수 있습니다."
        if mode == "vision":
            return "이 PC의 화면을 그림으로 보내는 기능은 아직 만들지 않았습니다. 글로 다루는 방식을 골라 주세요."
    if mode and mode not in info.modes:
        way = "화면 그림으로" if mode == "vision" else "글(요소 목록)로"
        return f"{info.label}은 데스크톱을 {way} 다룰 수 없습니다. 다른 모델이나 방식을 골라 주세요."
    return None


class Fixed:
    """공급자 하나만 쓰는 라우터. 시험용."""

    def __init__(self, provider: ModelProvider) -> None:
        self.provider = provider

    def pick(self, task: Task, messages: list[dict[str, Any]], desktop_mode: str | None = None) -> Route:
        model = get_config().claude_model_default
        mode = desktop_mode or task.screen_mode or MODELS[model].desktop_mode
        return Route(self.provider, model, "시험", mode if "gui" in task.capabilities else None)
