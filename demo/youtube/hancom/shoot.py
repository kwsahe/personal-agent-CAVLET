# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""K-EXAONE 이 계산기와 한글로 기획안을 만드는 과정을 녹화한다.
사용법: .venv\\Scripts\\python.exe demo\\youtube\\hancom\\shoot.py --agreed [K1] [K2]
        K2 만 적으면 마지막 촬영의 첫 요청에 이어서 두 번째 요청만 다시 찍는다.

**사용자가 녹화를 허락한 때에만 `--agreed` 를 붙여 돌린다.** 실제 마우스와 키보드가 움직이고 화면 일부가 녹화된다.
찍는 방법은 demo/windows/film.py 그대로다. 여기서는 한글에서 가릴 자리와 글자 커서 자리를 더한다.

- 저장 창은 파일 이름 칸과 단추만 보이게 하고 나머지(폴더 목록, 주소, 만든 이)는 모두 가린다.
- 한글의 시작 화면에는 최근 문서가 있을 수 있어 통째로 가린다.
- 두 요청 사이에 한글을 닫는다. 두 번째 요청은 저장된 파일을 다시 여는 일부터 시작한다.
"""

import ctypes
import json
import sys
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT / "demo/windows"), str(ROOT / "backend")]
import film as F  # noqa: E402, N812
import grade as G  # noqa: E402, N812
import trial as T  # noqa: E402, N812
from app.host import win32  # noqa: E402

OUT = ROOT / "demo/youtube/exaone-hwp"
NAMES, SAVE = {1001, 1148}, {1}  # 파일 이름 칸과 저장(열기) 단추
user32 = ctypes.windll.user32


class Camera(F.Camera):
    def hide(self, hwnd: int, cls: str, app: str, box: tuple, over: list) -> list[list]:
        if cls == "#32770":  # 보여도 되는 것만 고른다. 막 뜨는 중이라 아무것도 없으면 통째로 가려진다
            parts = [(c, user32.GetDlgCtrlID(ctypes.c_void_p(c)), win32.class_name(c)) for c in win32.children(hwnd)]
            fine = [win32.box(c) for c, n, k in parts if (n in NAMES and k == "Edit") or (n in SAVE and k == "Button")]
            return [[box, [*over, *fine]]]
        if app == "hancom" and not win32.owner(hwnd) and " - " not in win32.title(hwnd):
            return [[box, list(over)]]
        if app == "excel" and not win32.owner(hwnd):
            # 뜨는 그림과 빈 창에는 계정과 최근 문서가 있을 수 있어 통째로 가린다
            x, y, w, _ = box
            named = cls == "XLMAIN" and " - " in win32.title(hwnd)
            # 제목 표시줄은 파일 이름만 보인다. 그 오른쪽의 찾기 칸과 계정 이름, 사진은 가린다(2560 화면, 150% 에서 잼)
            return [[(x + w * 2 // 5, y, w - w * 2 // 5, 84) if named else box, list(over)]]
        return super().hide(hwnd, cls, app, box, over)

    def caret(self) -> list[int] | None:
        """앞 창의 글자 커서 자리. 한글이 알려 주지 않으면 없다."""
        info = win32._Focus(size=ctypes.sizeof(win32._Focus))
        if not win32._gui(0, ctypes.byref(info)) or not info.caret or info.at.bottom <= info.at.top:
            return None
        p = wintypes.POINT(info.at.left, info.at.top)
        user32.ClientToScreen(ctypes.c_void_p(info.caret), ctypes.byref(p))
        return [p.x, p.y, info.at.bottom - info.at.top]


def frame(app: str = "hancom") -> None:
    """문서와 계산기 창을 두는 자리와 찍는 자리. 어느 촬영에서나 같다."""
    F.SPOT = F.SPOT | {"calculator": (600, 260, 720, 850)}
    if app == "hancom":
        F.SPOT, F.OURS = F.SPOT | {"hancom": (60, 40, 1800, 1360)}, F.OURS | {"hwp.exe"}
        return
    # Excel 은 리본의 단추가 접히지 않게 비서가 최대화해 둔다. 옮기지 않고 작업 표시줄을 뺀 화면 전체를 찍는다.
    # 그러면 오른쪽 아래에 있는 비서의 상태 표시창(python.exe)도 함께 찍힌다
    work = wintypes.RECT()
    user32.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)
    F.AREA, F.OURS = (work.right // 2 * 2, work.bottom // 2 * 2), F.OURS | {"excel.exe", "python.exe"}


def judge(folder: Path) -> dict:
    """찍은 결과물을 채점한다. 원본과 수정본은 시험 폴더의 실제 파일이다."""
    a, b, rows = T.FOLDER / G.FIRST, T.FOLDER / G.SECOND, {}
    if a.exists():
        rows["원본"] = G.grade(a, G.order(30))
    if b.exists():
        rows["수정본"] = G.grade(b, G.order(50, 30), survey=a)
    kept = sorted((folder / "results").glob("film_K1_take*" + G.FIRST))
    if kept and a.exists():
        rows["원본 보존"] = [("첫 요청 뒤의 파일과 같음", G.sha(kept[-1]) == G.sha(a), G.sha(a)[:16])]
    for name, r in rows.items():
        print(f"{name}\n{G.show(r)}")
    return rows


def again() -> Path:
    """첫 요청을 찍은 마지막 폴더. 그 파일이 그대로 있어야 이어서 찍을 수 있고, 앞서 만든 수정본은 옆으로 옮긴다."""
    kept = sorted((OUT / "raw").glob("*/results/film_K1_take*" + G.FIRST))
    if not kept or not (T.FOLDER / G.FIRST).exists() or G.sha(kept[-1]) != G.sha(T.FOLDER / G.FIRST):
        raise SystemExit("첫 요청의 파일이 그대로 있지 않아 이어서 찍을 수 없습니다. 처음부터 다시 찍어 주세요.")
    now = datetime.now().strftime("%m%d_%H%M%S")
    if (T.FOLDER / G.SECOND).exists():
        old = F.STUDIO / "kept" / now
        old.mkdir(parents=True)
        (T.FOLDER / G.SECOND).rename(old / G.SECOND)
    folder = kept[-1].parents[1]
    if (folder / "grade.json").exists():
        (folder / "grade.json").rename(folder / f"grade_{now}.json")
    return folder


def main(argv: list[str]) -> None:
    keys = [a for a in argv if not a.startswith("--")] or ["K1", "K2"]
    if "--agreed" not in argv:
        raise SystemExit("녹화는 사용자가 허락한 때에만 합니다. scripts\\hwp-demo.ps1 로 시작해 주세요.")
    folder = OUT / "raw" / datetime.now().strftime("%Y-%m-%d_%H%M%S") if "K1" in keys else again()
    folder.mkdir(parents=True, exist_ok="K1" not in keys)
    F.RAW = F.NOTES = folder
    F.GOALS = {"K1": T.ASK_1, "K2": T.ASK_2}
    frame()
    F.FRESH, F.NEEDED, F.CLOSES = {"K1"}, {"K1"}, {"K1"}
    F.Camera = Camera
    F.main(keys, "--release-stop" in argv)
    (folder / "grade.json").write_text(json.dumps(judge(folder), ensure_ascii=False, indent=1), "utf-8")
    print("녹화한 곳:", folder)


if __name__ == "__main__":
    main(sys.argv[1:])
