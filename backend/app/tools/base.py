"""도구 공통 계약. 모든 도구는 입력 검증 → 정책 판정 → 실행 → 같은 모양의 결과를 따른다."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from app.core.policy import ALLOW, Decision


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


SideEffect = Literal["none", "done", "unknown"]


@dataclass
class ToolResult:
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    error_code: str | None = None
    retryable: bool = False
    side_effect_status: SideEffect = "none"
    # 모델에 보낼 화면. base64 PNG 와 크기.
    image: tuple[str, int, int] | None = None
    # 사용자가 직접 해야 하는 일이 생겼을 때의 안내
    needs_user: str | None = None
    # 같은 행동이 되풀이되는지 볼 때 쓸 값. 비우면 입력과 결과 전체로 본다.
    signature: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "data": self.data,
            "evidence": self.evidence,
            "error_code": self.error_code,
            "retryable": self.retryable,
            "side_effect_status": self.side_effect_status,
        }


def fail(code: str, message: str, *, retryable: bool = False, **kw: Any) -> ToolResult:
    return ToolResult(False, {"message": message}, error_code=code, retryable=retryable, **kw)


@dataclass
class ToolContext:
    task_id: str
    conversation_id: str | None
    domains: list[str]
    backend: Any  # ExecutionBackend. 순환 참조를 피하려고 느슨하게 둔다.
    turn: int = 0  # 몇 번째 모델 호출이 부탁한 일인지
    last: bool = True  # 한 차례에 묶어 부탁한 일 가운데 마지막인지
    memo: dict[str, Any] = field(default_factory=dict)  # 판정(assess)이 알아낸 것을 실행(execute)에 넘긴다


async def _always(_a: Any, _c: ToolContext) -> Decision:
    return ALLOW


def _plain(schema: Any, defs: dict[str, Any]) -> Any:
    """안쪽 모양을 가리키는 $ref 를 그 자리에 풀어 적는다. 모델마다 $ref 를 다르게 읽는다.

    비워도 되는 칸은 required 에 없는 것으로 알린다. 칸마다 null 을 적으면 도구 정의가 1할쯤 길어진다.
    null 로 보내도 그대로 받는다.
    """
    if isinstance(schema, list):
        return [_plain(x, defs) for x in schema]
    if not isinstance(schema, dict):
        return schema
    if "$ref" in schema:
        return _plain(defs[schema["$ref"].rpartition("/")[2]], defs)
    if {"type": "null"} in (many := schema.get("anyOf", [])):
        kinds = [x for x in many if x != {"type": "null"}]
        schema = {
            **(kinds[0] if len(kinds) == 1 else {"anyOf": kinds}),
            **{k: v for k, v in schema.items() if k != "anyOf" and (k, v) != ("default", None)},
        }
    return {k: _plain(v, defs) for k, v in schema.items() if k != "$defs" and not (k == "title" and isinstance(v, str))}


@dataclass
class Tool:
    name: str
    description: str
    args: type[Args]
    execute: Callable[[Any, ToolContext], Awaitable[ToolResult]]
    capability: str  # chat | work | web | gui
    risk_level: str = "LOW"
    # True 면 실행 중 끊겼을 때 자동으로 다시 실행하지 않는다.
    side_effect: bool = False
    assess: Callable[[Any, ToolContext], Awaitable[Decision]] = _always
    toolset: str | None = None

    @property
    def input_schema(self) -> dict[str, Any]:
        schema = self.args.model_json_schema()
        schema.pop("title", None)
        return _plain(schema, schema.get("$defs", {}))  # type: ignore[no-any-return]

    def definition(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}
