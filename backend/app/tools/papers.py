"""문서 프로그램의 도구(한글, Excel)가 함께 쓰는 위험 판정. 이름, 자리, 덮어쓰기, 비밀 값."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.policy import ALLOW, Decision
from app.host.apps import APPS
from app.memory.store import SensitiveContent, check_sensitive
from app.tools import desktop, files, windows
from app.tools.base import ToolContext
from app.tools.ui_driver import UiError


@dataclass(frozen=True)
class Kind:
    app: str  # apps.APPS 의 이름. 시험 폴더 안의 자리와 제어 프로세스의 일 이름도 같다
    ext: str
    noun: str

    def place(self, task_id: str) -> Path:
        """이 작업이 그 문서를 두는 폴더."""
        d = windows.folder(task_id) / self.app
        d.mkdir(exist_ok=True)
        return d

    def known(self, c: ToolContext) -> None:
        """상태 표시창과 기록에 어느 프로그램의 일인지 남긴다."""
        c.memo["look"] = {"application": APPS[self.app].name}

    def judge_words(self, words: list[str], c: ToolContext) -> Decision:
        self.known(c)
        try:
            check_sensitive("\n".join(words), inferred=False)
        except SensitiveContent:
            return windows._block("비밀번호나 카드 번호로 보이는 내용은 입력하지 않습니다.", "SECRET_TEXT")
        return ALLOW

    def judge_name(self, name: str, c: ToolContext) -> tuple[Path, Decision]:
        self.known(c)
        path = self.place(c.task_id) / name
        try:
            files.check_name(name)
        except files.UnsafePath as e:
            return path, windows._block(str(e), "BAD_NAME")
        if path.suffix.lower() != self.ext:
            return path, windows._block(f"{self.noun}는 {self.ext} 로만 다룹니다.", "FILE_TYPE")
        if windows.inside(str(path), windows.folder(c.task_id)) is None:  # 밖을 가리키는 링크
            return path, windows._outside(c)
        return path, ALLOW

    async def judge_save(self, name: str, c: ToolContext) -> Decision:
        path, d = self.judge_name(name, c)
        if d.action != "allow" or not path.exists():
            return d
        if not windows.ours(path, c):
            why = f"{path.name}은(는) 비서가 만든 파일이 아니라 고치지 않습니다. {windows.SAVE_FIRST}"
            return windows._block(why, "NOT_OURS")
        try:
            driver: Any = await desktop._driver(c)
            now = await getattr(driver, self.app)(c.turn, "status")
        except UiError as e:
            c.memo["error"] = e
            return ALLOW  # 실행할 때 움직이지 않고 그 이유를 돌려준다
        if now["file"].lower() != path.name.lower():
            return windows._block(f"{path.name}은(는) 이미 있습니다. {windows.SAVE_FIRST}", "FILE_EXISTS")
        c.memo["again"] = True
        size = {"새 길이": f"{now['characters']:,}자"} if "characters" in now else {"시트": ", ".join(now["sheets"])}
        return Decision(
            "ask",
            "MEDIUM",
            f"이 PC 에 비서가 만든 {self.noun}를 새 내용으로 바꿉니다.",
            params={"files": [f"{self.app}/{path.name}"], "new": now["document"]},
            summary={
                "title": f"{self.noun}를 고쳐 저장할까요?",
                "target": path.name,
                "details": {"폴더": str(path.parent), **size},
            },
        )

    def judge_open(self, name: str, c: ToolContext) -> Decision:
        path, d = self.judge_name(name, c)
        if d.action == "allow" and not path.is_file():
            there = ", ".join(sorted(p.name for p in path.parent.glob(f"*{self.ext}"))[:20]) or "없음"
            return windows._block(f"{path.name}은(는) 시험 폴더에 없습니다. 있는 문서: {there}", "NOT_FOUND")
        return d
