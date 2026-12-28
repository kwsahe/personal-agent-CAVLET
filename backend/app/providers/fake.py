"""무료 공급자. AI 가 아니라 정해진 규칙으로 도구 요청을 만든다. 도구 실행은 전부 진짜다.

- script 를 주면 시험용 각본대로 답한다.
- script 가 없으면 '연습 모드' 규칙으로 답한다. 상태를 갖지 않고 주고받은 메시지만 보고 정하므로
  프로그램이 중간에 꺼졌다 켜져도 같은 자리에서 이어진다.
"""

import json
import re
from collections.abc import Callable
from typing import Any

from app.agents.verifier import wanted_files
from app.providers.base import Block, ModelRequest, ModelResponse

Reply = list[Block] | str | Exception | ModelResponse
Script = list[Reply | Callable[[ModelRequest], Reply]]

_URL = re.compile(r"https?://[^\s<>()\[\]\"'`|,]+")
_TEXT_FILE = re.compile(r"\.(txt|md|csv|json)$", re.I)


def use(tool: str, /, **args: Any) -> Block:
    """도구 요청 블록. 가상 화면 동작이면 공식 형식대로 toolset_name 을 붙인다."""
    from app.tools import gui

    body = json.dumps([tool, args], ensure_ascii=False, sort_keys=True)
    # 숫자가 우연히 전화번호 모양이 되면 개인정보 검사가 전송을 막는다. 번호는 글자로만 만든다(exaone.py 와 같다).
    letters = str(abs(hash(body)) % 10**12).translate(str.maketrans("0123456789", "ghijklmnop"))
    block: Block = {"type": "tool_use", "id": f"toolu_{letters}", "name": tool, "input": args}
    if tool in gui.MEMBERS:
        block["toolset_name"] = "computer"
    return block


class FakeProvider:
    def __init__(self, script: Script | None = None, plays: str = "fake") -> None:
        """plays 로 다른 공급자인 척하면 예산 예약과 개인정보 가리기도 그 공급자와 똑같이 거친다."""
        self.name = plays
        self.billable = plays == "claude"
        self.restricted = plays == "exaone"
        self.script = script
        self.requests: list[ModelRequest] = []

    async def count_tokens(self, request: ModelRequest) -> int | None:
        return None

    async def invoke(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        if self.script is None:
            reply: Any = _practice(request)
        elif self.script:
            reply = self.script.pop(0)
            reply = reply(request) if callable(reply) else reply
        else:
            raise AssertionError("각본보다 많이 호출했습니다.")
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, ModelResponse):
            return reply
        blocks = [{"type": "text", "text": reply}] if isinstance(reply, str) else reply
        # 같은 요청을 되풀이해도 번호가 겹치지 않게 호출 순서를 붙인다.
        turn = sum(m["role"] == "assistant" for m in request.messages)
        blocks = [{**b, "id": f"{b['id']}_{turn}_{i}"} if b["type"] == "tool_use" else b for i, b in enumerate(blocks)]
        stop = "tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn"
        n = 1000 if self.billable else 0
        return ModelResponse(blocks, stop, {"input_tokens": n, "output_tokens": n // 10}, request.model)


# ── 연습 모드 규칙 ───────────────────────────────────────────


def _texts(request: ModelRequest) -> list[str]:
    out = []
    for m in request.messages:
        if m["role"] == "user":
            parts = [m["content"]] if isinstance(m["content"], str) else [b.get("text", "") for b in m["content"]]
            out += [p for p in parts if p]
    return out


def _history(request: ModelRequest) -> list[tuple[Block, dict[str, Any]]]:
    """지금까지의 (도구 요청, 결과) 목록."""
    results = {}
    for m in request.messages:
        if m["role"] == "user" and isinstance(m["content"], list):
            for b in m["content"]:
                if b.get("type") == "tool_result":
                    results[b["tool_use_id"]] = b
    out = []
    for m in request.messages:
        if m["role"] == "assistant" and isinstance(m["content"], list):
            for b in m["content"]:
                if b.get("type") == "tool_use":
                    r = results.get(b["id"], {})
                    text = next((c["text"] for c in r.get("content", []) if c["type"] == "text"), "{}")
                    try:
                        data = json.loads(text)
                    except ValueError:
                        data = {"message": text}
                    data = data if isinstance(data, dict) else {}
                    out.append((b, {**data, "ok": not r.get("is_error", False)}))
    return out


def _lines(text: str, n: int) -> list[str]:
    rows = [" ".join(x.split()) for x in text.splitlines()]
    good = [x for x in rows if len(x) >= 20] or [x for x in rows if x]
    return [x[:200] for x in good[:n]]


def _practice(request: ModelRequest) -> Reply:
    names = {t.get("name") for t in request.tools}
    return _chat(request) if "propose_task" in names else _work(request, names)


def _chat(request: ModelRequest) -> Reply:
    # 이번 질문은 날짜·기억 안내가 붙은 마지막 글이다.
    said = [t for t in _texts(request) if t.startswith("[지금]")][-1]
    head, _, body = said.partition("\n\n")
    body = body.strip()
    memories = [x[2:] for x in head.splitlines() if x.startswith("- ")]
    done = [
        (b, r)
        for b, r in _history(request)
        if b["name"] in ("memory_remember", "memory_search", "memory_forget", "propose_task")
    ]
    last = done[-1] if done else None
    forgetting = bool(re.search(r"잊어|지워|삭제", body)) and "기억" in body

    if last:
        b, r = last
        if not r["ok"]:
            return f"하지 못했어요. {r.get('message', '')}"
        if b["name"] == "memory_remember":
            return f"기억했어요. “{r['content']}” 기억 화면에서 언제든 고치거나 지울 수 있어요."
        if b["name"] == "memory_forget":
            return "그 기억을 지웠어요. 앞으로 쓰지 않을게요."
        if b["name"] == "propose_task":
            return "이렇게 해 볼게요. 내용을 확인하고 시작을 눌러 주세요."
        found = r.get("memories", [])
        if forgetting and found:
            return [use("memory_forget", memory_id=found[0]["id"])]
        if not found:
            return "관련해서 기억하고 있는 내용이 없어요."
        return "제가 기억하는 내용이에요.\n" + "\n".join(f"- {m['content']}" for m in found)

    if forgetting:
        return [use("memory_search", query=re.sub(r"잊어|지워|삭제|기억|해 ?줘|에서|줘", " ", body).strip())]
    if re.search(r"기억해|기억하|외워|잊지 ?마|알아 ?둬", body):
        content = re.sub(
            r"[,. ]*(꼭 ?)?(를|을|라고|고|도)? *(기억해|기억하|외워|잊지 ?마|알아 ?둬)\S*( ?(줘|주세요))?[.!]*",
            "",
            body,
        ).strip()
        kind = "preference" if re.search(r"좋아|싫어|선호|원해|편해|항상|주로|로 해|줄로|말투", body) else "semantic"
        return [use("memory_remember", content=content or body, type=kind)]
    urls = _URL.findall(body)
    web = bool(urls) or bool(re.search(r"조사|검색|웹|사이트|홈페이지|찾아 ?봐", body))
    desktop = bool(re.search(r"문서|파일|메모|편집기|데스크톱|적어|작성|저장", body))
    if web or desktop:
        title = re.sub(r"\s+", " ", _URL.sub("", body)).strip()[:40] or "웹페이지 확인"
        sites = list(dict.fromkeys(re.sub(r"^https?://([^/?#]+).*", r"\1", u) for u in urls))
        return [use("propose_task", title=title, goal=body, needs_web=web, needs_desktop=desktop, sites=sites)]
    if re.search(r"기억|알고 ?있|내가|나는|나한테|제가", body):
        return [use("memory_search", query="" if "기억" in body else body)]
    note = f"\n지금 떠오른 기억: {memories[0]}" if memories else ""
    return (
        "지금은 연습 모드라 자유로운 대화는 하지 못해요. 대신 이런 일은 실제로 할 수 있어요.\n"
        "- “나는 짧은 답을 좋아해. 기억해 줘”처럼 기억하기\n"
        "- “https://example.com 내용을 확인해 줘”처럼 웹페이지 열어 보기\n"
        "- “장보기 목록을 메모.txt 문서로 저장해 줘”처럼 가상 데스크톱에서 문서 만들기" + note
    )


def _work(request: ModelRequest, names: set[Any]) -> Reply:
    texts = _texts(request)
    first = texts[0]
    goal = first.split("[목표]\n", 1)[1].split("\n\n[허용된 사이트]")[0].strip()
    memories = [x[2:] for x in first.split("[목표]")[0].splitlines() if x.startswith("- ")]
    answers = [t for t in texts if t.startswith("[사용자의 답]")]
    past = _history(request)
    count = re.search(r"(\d+)\s*줄", goal + " " + " ".join(memories))
    n = min(10, max(1, int(count.group(1)))) if count else 3

    pages: list[dict[str, Any]] = []
    failed: list[str] = []
    if "browser_open_url" in names:
        urls = list(dict.fromkeys(_URL.findall(goal + " " + " ".join(answers))))
        if not urls:
            if any(b["name"] == "ask_user" for b, _ in past):
                return "열어 볼 주소를 받지 못해 웹 조사를 하지 못했습니다."
            return [
                use(
                    "ask_user",
                    question="연습 모드에서는 검색을 하지 못해요. 열어 볼 페이지 주소(https://…)를 알려 주세요.",
                )
            ]
        tried = {}
        for b, r in past:
            if b["name"] == "browser_open_url":
                tried[b["input"]["url"]] = r
        if todo := [u for u in urls[:5] if u not in tried]:
            return [use("browser_open_url", url=todo[0])]
        pages = [r for r in tried.values() if r["ok"]]
        failed = [f"{u}: {r.get('message', '열지 못함')}" for u, r in tried.items() if not r["ok"]]

    body: list[str] = []
    for p in pages:
        body += [f"■ {p['title'] or p['url']}", *(f"- {x}" for x in _lines(p["page_text"], n)), f"출처: {p['url']}", ""]
    wanted = next((f for f in wanted_files(goal) if _TEXT_FILE.search(f)), None)

    if "desktop_open_app" in names:
        opens = [r for b, r in past if b["name"] == "desktop_open_app"]
        typed = [(b, r) for b, r in past if b["name"] == "type"]
        name = wanted or "메모.txt"
        if not typed or not all(r["ok"] for _, r in typed[-2:]):
            if len(opens) >= 3:
                return "가상 데스크톱에서 문서를 만들지 못했습니다."
            if not opens or not opens[-1]["ok"] or typed:
                return [use("desktop_open_app", app="editor")]
            quoted = re.findall(r"[\"“‘']([^\"”’']{2,})[\"”’']", goal)
            text = "\n".join(body) or "\n".join(quoted) or goal
            return [
                use("type", text=text.strip() + "\n"),
                use("key", text="ctrl+shift+s"),
                use("wait", duration=1.5),
                use("type", text=f"/work/{name}"),
                use("key", text="Return"),
                use("wait", duration=1),
                use("screenshot"),
            ]
        saved = f"가상 데스크톱의 편집기에서 ‘{name}’ 문서를 만들어 저장했습니다."
    elif wanted and pages and not any(b["name"] == "files_write" for b, _ in past):
        return [use("files_write", name=wanted, content="\n".join(body))]
    else:
        saved = f"‘{wanted}’ 파일로 저장했습니다." if wanted and pages else ""

    out = [saved] if saved else []
    if pages:
        out += [
            "직접 열어 본 페이지의 앞부분을 그대로 옮겼습니다. (연습 모드라 요약이나 해석은 하지 않습니다)",
            "",
            *body,
        ]
    if failed:
        out += ["열지 못한 페이지:", *(f"- {x.split(': ', 1)[1]}" for x in failed)]
    if count and any(count.group(0) in m for m in memories):
        out.append(f"기억하신 취향대로 {n}줄씩 정리했습니다.")
    return "\n".join(out).strip() or "할 수 있는 일을 찾지 못했습니다."
