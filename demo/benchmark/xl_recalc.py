# ruff: noqa: E501, S603 (문구는 한 줄로 둔다. 부르는 것은 이 파일 자신이다)
"""저장된 통합 문서를 진짜 Excel 로 다시 셈한다. 채점에만 쓴다(검증 경로).

모델이 일하는 경로와 떨어져 있다. 모델의 시험이 끝난 뒤에 **사본**을 임시 폴더에 두고, 숨긴 Excel 을 따로 하나 켜서 연다.
모델이 저장한 파일은 고치지 않는다. 입력을 바꿔 보는 것도 사본에서만 한다. 끝나면 켠 Excel 을 끈다.

Excel 이 답하지 않아도 채점이 멈추지 않게 따로 띄운 프로세스에서 하고, 시간이 지나면 그 Excel 만 끈다.
"""

import contextlib
import datetime as dt
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import psutil

ROOT = Path(__file__).resolve().parents[2]
SECONDS = 120
Cells = dict[str, dict[tuple[int, int], Any]]


class NoAnswer(RuntimeError):
    """Excel 로 다시 셈하지 못했다."""


def recalc(path: Path, edits: list[tuple[str, str, Any]]) -> Cells:
    with tempfile.TemporaryDirectory(prefix="xl-check-", ignore_cleanup_errors=True) as tmp:
        copy, out = Path(tmp) / "사본.xlsx", Path(tmp) / "값.json"
        shutil.copyfile(path, copy)
        p = subprocess.Popen([sys.executable, "-X", "utf8", __file__, str(copy), str(out), json.dumps(edits)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        try:
            said, wrong = p.communicate(timeout=SECONDS)
        except subprocess.TimeoutExpired:
            p.kill()
            said, wrong = p.communicate()
        for line in said.splitlines():  # 첫 줄은 켠 Excel 의 프로세스 번호다. 남아 있으면 그것만 끈다
            with contextlib.suppress(psutil.Error, ValueError):
                left = psutil.Process(int(line))
                if left.name().lower() == "excel.exe":
                    try:
                        left.wait(10)
                    except psutil.TimeoutExpired:
                        left.kill()
                        left.wait(10)
        if not out.is_file():
            raise NoAnswer(f"Excel 로 다시 셈하지 못했습니다: {(wrong or '').strip()[-300:]}")
        found = json.loads(out.read_text("utf-8"))
    return {s: {(r, c): dt.date.fromisoformat(v["day"]) if isinstance(v, dict) else v for r, c, v in cells} for s, cells in found.items()}


def _work(copy: str, out: str, edits: list[list[Any]]) -> None:
    import ctypes

    import comtypes
    import comtypes.client

    sys.path.insert(0, str(ROOT / "backend"))
    from app.host.xl import Book

    app = comtypes.client.CreateObject("Excel.Application", clsctx=comtypes.CLSCTX_LOCAL_SERVER, dynamic=True)
    pid = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(app.Hwnd), ctypes.byref(pid))
    print(pid.value, flush=True)
    book = opened = None
    try:
        # 이렇게 켠 Excel 은 처음부터 숨어 있다. Visible 을 또 끄면 끝낼 때 꺼지지 않고 멈춘다(16.0.20625 에서 잰 것)
        app.DisplayAlerts = app.AskToUpdateLinks = False
        app.AutomationSecurity = 3  # 매크로를 돌리지 않는다
        opened = app.Workbooks.Open(copy, 0)
        for sheet, at, v in edits:
            opened.Worksheets.Item(sheet).Range(at).Value2 = v
        app.CalculateFullRebuild()
        book = Book(opened.Windows.Item(1))
        found = {}
        for name in book.sheets():
            area = book.used(name)
            found[name] = [
                [area.top + i, area.left + j, {"day": v.isoformat()[:10]} if isinstance(v, dt.date) else v]
                for i, row in enumerate(book.values(name, area)) for j, v in enumerate(row) if v is not None
            ]  # fmt: skip
        opened.Close(False)
        Path(out).write_text(json.dumps(found, ensure_ascii=False), "utf-8")
    finally:
        book = opened = None
        app.Quit()


if __name__ == "__main__":
    _work(sys.argv[1], sys.argv[2], json.loads(sys.argv[3]))
