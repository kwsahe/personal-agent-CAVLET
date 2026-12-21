"""모델별 기능 등록부. 라우터와 화면은 모델 이름이 아니라 이 표만 보고 판단한다.

문서에 적힌 기능(아래 값)과 이 PC 에서 직접 확인한 기능(`exaone_check` 설정)은 따로 관리한다.
- Claude: https://platform.claude.com/docs (2026-12-16 확인)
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
    accessibility: bool = False  # 화면 그림 없이 요소 목록(글)으로 가상 데스크톱을 다룬다

    @property
    def desktop_mode(self) -> str | None:
        return "vision" if self.computer_use else "accessibility" if self.accessibility else None


EXAONE = "k-exaone"
# 이 이름으로 부르면 답하는 모델. 공식 문서(docs.exaone.ai)는 2026-12-07 부터 K-EXAONE 2.5 를 K-EXAONE 으로 적는다.
EXAONE_RELEASE = "K-EXAONE 2.5"
PRACTICE = "practice-rules"

MODELS = {
    m.id: m
    for m in (
        ModelInfo(
            EXAONE, "exaone", "K-EXAONE", 1_048_576,
            vision=False, tools=True, structured_output=True, computer_use=False, paid=False,
            note="글 전용. 무료 제공 중이며 개인의 비상업 용도로만 쓸 수 있습니다. 가상 데스크톱은 글로 다룹니다.",
            accessibility=True,
        ),
        ModelInfo(
            "claude-haiku-5-5", "claude", "Claude Haiku 5.5", 1_000_000,
            vision=True, tools=True, structured_output=True, computer_use=True, paid=True,
            note="화면을 보는 일에 쓰는 가장 저렴한 Claude 모델입니다.",
        ),
        ModelInfo(
            "claude-sonnet-5-5", "claude", "Claude Sonnet 5.5", 1_000_000,
            vision=True, tools=True, structured_output=True, computer_use=True, paid=True,
            note="어려운 일과 오류 복구에 씁니다. Haiku보다 약 20배 비쌉니다.",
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
