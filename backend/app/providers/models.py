"""모델별 기능 등록부. 라우터와 화면은 모델 이름이 아니라 이 표만 보고 판단한다.

문서에 적힌 기능(아래 값)과 이 PC 에서 직접 확인한 기능(`exaone_check`, `claude_check` 설정)은 따로 관리한다.
- Claude: https://platform.claude.com/docs/en/models (2026-12-22 확인)
- K-EXAONE: https://docs.exaone.ai/ko/docs/models · /k-exaone (2026-12-16 확인)
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelInfo:
    id: str
    provider: str  # claude | exaone | fake
    label: str
    context_tokens: int
    vision: bool
    tools: bool
    structured_output: bool
    computer_use: bool
    paid: bool
    note: str
    best_for: str = ""  # 권장 작업
    accessibility: bool = False  # 화면 그림 없이 요소 목록(글)으로 데스크톱을 다룬다
    efforts: tuple[str, ...] = ()  # 사용자가 고를 수 있는 사고 수준
    effort: str | None = None  # 고르지 않았을 때 보낼 사고 수준. None 이면 보내지 않고 모델의 기본에 맡긴다
    retention_days: int = 0  # 공급자가 요청과 답을 반드시 보관하는 기간. 0 이 아니면 따로 동의를 받는다
    legacy: bool = False  # 예전 설정을 위해 남겨 둔 모델. 새로 고르는 목록과 비교 시험에서 뺀다

    @property
    def modes(self) -> tuple[str, ...]:
        """데스크톱을 다룰 수 있는 방식. 앞의 것이 기본이다."""
        return ("vision",) * self.computer_use + ("accessibility",) * self.accessibility

    @property
    def desktop_mode(self) -> str | None:
        return next(iter(self.modes), None)


EXAONE = "k-exaone"
# 이 이름으로 부르면 답하는 모델. 공식 문서(docs.exaone.ai)는 2026-12-07 부터 K-EXAONE 2.5 를 K-EXAONE 으로 적는다.
EXAONE_RELEASE = "K-EXAONE 2.5"
PRACTICE = "practice-rules"
_LEVELS = ("low", "medium", "high")

MODELS = {
    m.id: m
    for m in (
        ModelInfo(
            EXAONE, "exaone", EXAONE_RELEASE, 1_048_576,
            vision=False, tools=True, structured_output=True, computer_use=False, paid=False,
            note="글 전용. 무료 제공 중이며 개인의 비상업 용도로만 쓸 수 있습니다. 데스크톱은 글로 다룹니다.",
            best_for="대화, 간단한 문서, 글로 읽는 웹 조사, 글로 다루는 화면",
            accessibility=True, efforts=("low", "high"),
        ),
        ModelInfo(
            "claude-haiku-5-5", "claude", "Claude Haiku 5.5", 1_000_000,
            vision=True, tools=True, structured_output=True, computer_use=True, paid=True,
            note="가장 저렴한 Claude 모델입니다. 화면 그림도 봅니다.",
            best_for="정보 추출, 분류, 되풀이되는 간단한 일", accessibility=True, efforts=_LEVELS,
        ),
        ModelInfo(
            "claude-sonnet-5-6", "claude", "Claude Sonnet 5.6", 1_000_000,
            vision=True, tools=True, structured_output=True, computer_use=True, paid=True,
            note="여러 단계의 일과 화면 다루기에 씁니다. Haiku보다 약 20배 비쌉니다.",
            best_for="여러 프로그램을 쓰는 일, 문서 분석, 화면 그림으로 다루는 일", accessibility=True, efforts=_LEVELS,
            effort="medium",
        ),
        ModelInfo(
            "claude-opus-5-6", "claude", "Claude Opus 5.6", 1_000_000,
            vision=True, tools=True, structured_output=True, computer_use=True, paid=True,
            note="가장 어려운 일에 씁니다. Sonnet의 2배, Haiku의 약 40배 비쌉니다. "
            "Anthropic이 주고받은 내용을 30일 동안 보관합니다.",
            best_for="어려운 계획과 문제 해결, 중요한 결과의 마지막 확인", accessibility=True, efforts=_LEVELS,
            effort="medium", retention_days=30,
        ),
        ModelInfo(
            "claude-sonnet-5-5", "claude", "Claude Sonnet 5.5", 1_000_000,
            vision=True, tools=True, structured_output=True, computer_use=True, paid=True,
            note="예전 설정을 위해 남겨 둔 모델입니다. 값이 같은 Sonnet 5.6을 권합니다.",
            accessibility=True, efforts=_LEVELS, effort="medium", legacy=True,
        ),
        ModelInfo(
            PRACTICE, "fake", "연습 모드", 0,
            vision=False, tools=True, structured_output=False, computer_use=True, paid=False,
            note="AI가 아니라 정해진 규칙으로 움직입니다. 브라우저와 가상 데스크톱은 실제로 동작합니다.",
        ),
    )
}  # fmt: skip


def label(model: str) -> str:
    return MODELS[model].label if model in MODELS else model
