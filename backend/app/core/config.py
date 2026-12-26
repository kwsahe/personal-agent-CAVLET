"""환경 설정. 키 값은 이 프로세스 밖으로 내보내지 않는다."""

from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]
MICRO = 1_000_000


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    app_env: str = "development"
    app_bind_host: str = "127.0.0.1"
    app_port: int = 8321
    app_timezone: str = "Asia/Seoul"

    anthropic_api_key: SecretStr = SecretStr("")
    # fake=연습 모드만, claude/exaone=그 공급자만, auto=정책에 따라 나눠 쓴다
    model_provider: Literal["fake", "claude", "exaone", "auto"] = "fake"
    claude_model_default: str = "claude-haiku-5-5"
    claude_model_complex: str = "claude-sonnet-5-6"
    claude_model_expert: str = "claude-opus-5-6"  # 사용자가 직접 고를 때와 비교 시험에서만 쓴다
    allow_premium_models: bool = False
    allow_live_api: bool = False
    prompt_cache: bool = True  # 여러 번 이어 부르는 일에서 앞부분을 정가의 1/20~1/10 로 다시 읽는다

    exaone_api_key: SecretStr = SecretStr("")
    # 키를 발급받은 날. 비워 두면 이 앱이 키를 처음 본 날부터 30일로 센다.
    exaone_key_issued_on: date | None = None
    # 약관상 K-EXAONE 은 personal(개인의 비상업 용도)에서만 켜진다.
    usage_mode: Literal["personal", "commercial", "shared"] = "personal"
    exaone_max_output_tokens: int = 8_192  # 생각하는 토큰도 여기에 포함된다
    exaone_max_input_tokens: int = 200_000

    @field_validator("exaone_key_issued_on", mode="before")
    @classmethod
    def _blank_date(cls, v: object) -> object:
        return v or None

    budget_mode: str = "lifetime"
    budget_limit_usd: Decimal = Decimal("50.00")
    budget_stop_usd: Decimal = Decimal("45.00")
    budget_daily_usd: Decimal = Decimal("1.00")
    budget_task_usd: Decimal = Decimal("0.25")
    budget_gui_task_usd: Decimal = Decimal("0.50")
    budget_dev_test_usd: Decimal = Decimal("5.00")

    max_concurrent_model_calls: int = 1
    max_input_tokens: int = 40_000
    max_output_tokens: int = 2_048
    max_output_tokens_retry: int = 8_192  # 생각하다 답이 잘린 뒤에만 여기까지 늘린다
    max_agent_model_calls: int = 12
    max_gui_model_calls: int = 20  # 무료 모델이 가상 데스크톱을 다룰 때만. 까닭은 docs/adr/0012
    max_tool_actions: int = 30
    max_gui_actions: int = 25
    max_task_seconds: int = 300
    max_gui_task_seconds: int = 480
    # 이 PC 에서는 커서를 눈에 보이게 옮기고, 계산기는 단추를 하나씩 눌러야 해서 더 걸린다.
    max_windows_actions: int = 40
    max_windows_task_seconds: int = 600

    enable_browser: bool = False
    enable_computer_use: bool = False
    enable_external_writes: bool = False
    enable_host_control: bool = False
    enable_scheduler: bool = False
    enable_remote_worker: bool = False
    # 글로 다루다 막히면 화면을 보는 Claude 로 넘기는 방식. 자리만 마련해 두었고 아직 켤 수 없다.
    enable_hybrid_desktop: bool = False
    execution_backend: str = "local_gram"

    data_dir: Path = ROOT / "data"
    workspace_dir: Path = ROOT / "workspace"
    browsers_dir: Path = ROOT / ".browsers"
    # 누적 지출의 최고 기록. DB 를 지워도 한도가 초기화되지 않도록 다른 위치에 둔다.
    budget_highwater_file: Path = Path.home() / ".personal-agent" / "budget-highwater"
    # 테스트용 로컬 사이트. APP_ENV=test 일 때만 효력이 있다. 예: 127.0.0.1:9100
    browser_test_hosts: list[str] = Field(default_factory=list)
    approval_ttl_seconds: int = 600
    screenshot_retention_days: int = 7

    @field_validator("enable_hybrid_desktop")
    @classmethod
    def _no_hybrid_yet(cls, v: bool) -> bool:
        if v:
            raise ValueError("K-EXAONE과 Claude를 섞어 쓰는 가상 데스크톱 방식은 아직 만들지 않았습니다.")
        return v

    @field_validator("app_bind_host")
    @classmethod
    def _local_only(cls, v: str) -> str:
        if v not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("이 버전은 이 PC(localhost)에서만 실행할 수 있습니다.")
        return v

    @field_validator("budget_mode")
    @classmethod
    def _lifetime_only(cls, v: str) -> str:
        if v != "lifetime":
            raise ValueError("예산은 일회성 누적(lifetime)만 지원합니다.")
        return v

    @field_validator("budget_limit_usd")
    @classmethod
    def _hard_cap(cls, v: Decimal) -> Decimal:
        if not 0 <= v <= 50:
            raise ValueError("누적 예산은 $50을 넘길 수 없습니다.")
        return v

    @property
    def db_path(self) -> Path:
        return self.data_dir / "agent.db"

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.app_timezone)

    @property
    def test_hosts(self) -> set[str]:
        return set(self.browser_test_hosts) if self.app_env == "test" else set()

    def has_key(self) -> bool:
        return bool(self.anthropic_api_key.get_secret_value().strip())


def micro(usd: Decimal) -> int:
    return int(usd * MICRO)


@lru_cache
def get_config() -> Config:
    return Config()
