"""이 PC 에서 비서가 쓸 수 있는 프로그램. 여기에 없는 것은 열지도 만지지도 않는다."""

import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class App:
    name: str  # 모델과 사용자에게 보이는 이름
    about: str
    image: str  # 실행 파일 전체 경로의 정규식
    window: tuple[str, ...]  # 본 창의 클래스 이름
    command: Callable[[Path], list[str]]  # 시험 폴더를 받아 실행할 명령을 만든다. 셸을 거치지 않는다


def _system(name: str) -> str:
    return str(Path(os.environ["SYSTEMROOT"]) / name)


def chrome() -> str:
    return str(Path(os.environ["PROGRAMFILES"]) / r"Google\Chrome\Application\chrome.exe")


def hancom() -> str:
    """설치된 한글 가운데 가장 새 판. 없으면 빈 글."""
    base = Path(os.environ.get("PROGRAMFILES(X86)", os.environ["PROGRAMFILES"])) / "HNC"
    found = sorted(base.glob(r"Office */HOffice*/Bin/Hwp.exe"))
    return str(found[-1]) if found else ""


def excel() -> str:
    """설치된 Microsoft Excel. .xlsx 가 다른 프로그램에 묶여 있을 수 있어 늘 이 경로로 연다. 없으면 빈 글."""
    path = Path(os.environ["PROGRAMFILES"]) / r"Microsoft Office\root\Office16\EXCEL.EXE"
    return str(path) if path.is_file() else ""


APPS = {
    "calculator": App(
        "계산기",
        "Windows 계산기. 숫자와 기호 단추를 차례로 누른다. 식을 한꺼번에 적는 칸은 없다. "
        "표준 계산기는 누른 순서대로 계산한다(곱하기가 먼저가 아니다). "
        "단추 이름은 Windows 가 붙인 그대로다: 곱=곱하기, 일치=등호(=), 공=숫자 0(번호는 s3-0 모양). "
        "entering 은 적는 중인 수, display 는 등호를 누른 뒤의 결과다.",
        r"%PF%\\windowsapps\\microsoft\.windowscalculator_[^\\]+\\calculatorapp\.exe",
        ("ApplicationFrameWindow", "WinUIDesktopWin32WindowClass"),
        lambda _: [_system(r"System32\calc.exe")],
    ),
    "editor": App(
        "메모장",
        "Windows 메모장. .txt .md .csv .json 같은 글 파일을 쓰고 고친다.",
        r"(%PF%\\windowsapps\\microsoft\.windowsnotepad_[^\\]+\\notepad\\notepad\.exe"
        r"|%WIN%\\(system32\\)?notepad\.exe)",
        ("Notepad",),
        lambda _: [_system(r"System32\notepad.exe")],
    ),
    "files": App(
        "파일 탐색기",
        "시험 폴더의 파일과 폴더를 본다. 새 폴더를 만들 수 있다. 다른 폴더로는 가지 않는다.",
        r"%WIN%\\explorer\.exe",
        ("CabinetWClass",),
        lambda folder: [_system("explorer.exe"), str(folder)],
    ),
    "browser": App(
        "Chrome(시험용)",
        "로그인하지 않은 시험용 브라우저. 주소 칸에 https:// 로 시작하는 주소를 쓰고 Return 을 누른다.",
        r"%PF%\\google\\chrome\\application\\chrome\.exe",
        ("Chrome_WidgetWin_1",),
        lambda _: [chrome()],
    ),
}
if hancom():  # 설치된 PC 에서만 보인다. 한컴오피스의 다른 프로그램은 넣지 않는다
    APPS["hancom"] = App(
        "한컴오피스 한글",
        "한글 문서(.hwpx)를 쓰고 고친다. 새 빈 문서로 열린다. 내용은 hancom_ 으로 시작하는 도구로 다룬다.",
        r"%PF86%\\hnc\\office \d{4}\\hoffice\d+\\bin\\hwp\.exe",
        ("HwndWrapper[Hwp.exe",),
        lambda _: [hancom()],
    )
if excel():  # Office 의 다른 프로그램은 넣지 않는다
    APPS["excel"] = App(
        "Microsoft Excel",
        "통합 문서(.xlsx)를 만들고 고친다. 새 빈 통합 문서로 열린다. 내용은 excel_ 로 시작하는 도구로 다룬다.",
        r"%PF%\\microsoft office\\root\\office\d+\\excel\.exe",
        ("XLMAIN",),
        lambda _: [excel(), "/x"],  # 이미 떠 있는 Excel 에 얹히지 않고 따로 켠다
    )
PAPERS = ("hancom", "excel")  # 화면의 단추 대신 문서를 읽어 주는 프로그램. 저마다의 도구로만 쓴다
BY_NAME = {a.name: alias for alias, a in APPS.items()}


def app_of(image: str, window_class: str) -> str | None:
    """실행 파일 경로와 창 클래스로 본 프로그램. 허용 목록에 없으면 None."""
    for alias, a in APPS.items():
        pattern = a.image.replace("%PF%", re.escape(os.environ["PROGRAMFILES"]))
        pattern = pattern.replace("%PF86%", re.escape(os.environ.get("PROGRAMFILES(X86)", os.environ["PROGRAMFILES"])))
        pattern = pattern.replace("%WIN%", re.escape(os.environ["SYSTEMROOT"]))
        if window_class.partition(";")[0] in a.window and re.fullmatch(pattern, image, re.I):
            return alias
    return None
