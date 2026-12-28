# ruff: noqa: E501 (안내 문구는 한 줄로 둔다)
"""한글 시연의 준비 상태와 진행 단계. scripts\\hwp-*.ps1 이 부른다. 사용법: steps.py check|status|resume|render [촬영 폴더]

어느 단계까지 했는지는 산출물이 실제로 있는지로 정한다. 따로 적어 둔 표시는 거짓이 될 수 있기 때문이다.
마우스와 키보드를 움직이는 단계(04, 05, 06)는 여기서 스스로 시작하지 않는다. 컴퓨터를 다시 켠 뒤에도 마찬가지다.
"""

import ctypes
import importlib.util
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import psutil
import timeline as T

ROOT, OUT, HERE = T.ROOT, T.OUT, T.HERE
MARKS = OUT / "checkpoints"
HANDS = {"04", "05", "06"}  # 실제 PC 조작이 필요한 단계
VIDEOS = {"08": ("edited", "Demo"), "09": ("shorts", "Shorts"), "10": ("portfolio", "Portfolio")}


def locked() -> bool:
    """화면이 잠겼는지. 잠긴 동안에는 Windows 가 입력을 받지 않는다."""
    return any(p.info["name"] == "LogonUI.exe" for p in psutil.process_iter(["name"]))


def check() -> list[tuple[str, bool, str]]:
    """설치와 조건만 본다. 한글을 켜지도, 무엇을 움직이지도 않는다."""
    from app.core.config import get_config
    from app.host.apps import APPS, hancom
    from app.host.win32 import hotkey_free

    exe = hancom()
    version = ""
    if exe:
        ask = f"(Get-Item '{exe}').VersionInfo.FileVersion"
        version = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ask], capture_output=True, text=True
        ).stdout.strip()
    key = bool(get_config().exaone_api_key.get_secret_value())
    u = ctypes.windll.user32
    u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    size = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    names = [p.info["name"] or "" for p in psutil.process_iter(["name"])]
    power = psutil.sensors_battery()
    free = shutil.disk_usage(ROOT).free / 2**30
    ocr = "[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]::AvailableRecognizerLanguages.LanguageTag -contains 'ko'"
    reads = subprocess.run(["powershell", "-NoProfile", "-Command", ocr], capture_output=True, text=True).stdout.strip()
    return [
        ("한컴오피스 한글", bool(exe) and "hancom" in APPS, f"설치됨, {version}" if exe else "설치된 한글을 찾지 못했습니다. 정식으로 설치한 뒤 다시 해 주세요."),
        ("켜져 있는 한글", "Hwp.exe" not in names, "없음" if "Hwp.exe" not in names else "한글이 켜져 있습니다. 쓰던 문서를 저장하고 한글을 닫아 주세요."),
        ("저절로 뜨는 창", "GoogleDriveFS.exe" not in names, "없음" if "GoogleDriveFS.exe" not in names else "구글 드라이브가 켜져 있습니다. 알림 창이 앞에 뜨면 비서가 멈추고 계정이 찍힐 수 있습니다. 촬영하는 동안 끝내 두세요."),
        ("화면 잠금", not locked(), "풀려 있음" if not locked() else "잠겨 있습니다. 잠금을 풀고 화면이 저절로 꺼지지 않게 해 주세요."),
        ("화면 크기", size[0] >= 1920 and size[1] >= 1440, f"{size[0]}x{size[1]} (1920x1440 이상 필요)"),
        ("K-EXAONE 키", key, "들어 있음(값은 보이지 않습니다)" if key else ".env 에 K-EXAONE 키를 직접 넣어 주세요."),
        ("비상 정지 단축키", hotkey_free(), "Ctrl+Alt+F10 을 쓸 수 있음" if hotkey_free() else "다른 프로그램이 Ctrl+Alt+F10 을 쓰고 있습니다. 그 프로그램을 닫아 주세요."),
        ("녹화 도구", bool(shutil.which("ffmpeg") and shutil.which("ffprobe")), "ffmpeg 있음" if shutil.which("ffmpeg") else "ffmpeg 이 없습니다."),
        ("비서 화면 녹화", importlib.util.find_spec("playwright") is not None and (ROOT / ".browsers").exists(), "있음" if (ROOT / ".browsers").exists() else "scripts\\setup.ps1 을 먼저 실행해 주세요."),
        ("영상 글꼴", Path(T.E.FONT).exists(), Path(T.E.FONT).name),
        ("개인정보 검사용 OCR", reads == "True", "한국어 있음" if reads == "True" else "Windows 설정의 언어에서 한국어 광학 문자 인식을 더해 주세요."),
        ("전원", power is None or power.power_plugged or power.percent > 60, "연결됨" if power is None or power.power_plugged else f"배터리 {power.percent}%. 충전기를 꽂아 주세요."),
        ("남은 저장 공간", free > 10, f"{free:.0f}GB"),
    ]  # fmt: skip


def shot() -> Path | None:
    try:
        return T.newest()
    except SystemExit:
        return None


def steps() -> list[tuple[str, str, bool, str]]:
    """(번호, 이름, 끝났는지, 산출물)"""
    folder = shot()
    done = T.stems(folder) if folder else []
    tag = folder.name if folder else "없음"
    mark = lambda n: json.loads(p.read_text("utf-8")) if (p := MARKS / f"{n}.json").exists() else {}  # noqa: E731
    drives = sorted((OUT / "reports").glob("driver_*.json"))
    passed: set[str] = set()
    for p in drives:
        passed |= {r["id"] for r in json.loads(p.read_text("utf-8")) if r["result"] == "성공"}
    tries = [json.loads(p.read_text("utf-8")) for p in (ROOT / "demo/windows/logs").glob("K[123]_visible_*.json")]
    good = {r["case"] for r in tries if r["ok"]}
    checked = sorted((OUT / "reports").glob(f"{tag}_검사_*.json"))
    seen = json.loads(checked[-1].read_text("utf-8")) if checked else {"rows": []}
    fine = lambda word: bool(rows := [r for r in seen["rows"] if word in r[0]]) and all(r[1] for r in rows)  # noqa: E731
    video = {n: OUT / d / tag / f"CAVLET_EXAONE_HWP_{t}.mp4" for n, (d, t) in VIDEOS.items()}
    srt = list((OUT / "subtitles" / tag).glob("*.srt"))
    return [
        ("01", "환경 분석", bool(mark("env")), "checkpoints/env.json"),
        ("02", "한글 제어 구현", (ROOT / "backend/app/host/hancom.py").exists(), "backend/app/host/hancom.py"),
        (
            "03",
            "모의 시험",
            bool(mark("tests").get("ok")),
            mark("tests").get("said", "scripts\\hwp-test.ps1 을 실행하면 기록됩니다"),
        ),
        ("04", "실제 한글 제어 시험", len(passed) >= 17, f"통과 {len(passed)}/17"),
        (
            "05",
            "EXAONE 문서 작성 시험",
            {"K1", "K2"} <= good,
            f"통과한 과제 {', '.join(sorted(good)) or '없음'} (시도 {len(tries)}번)",
        ),
        (
            "06",
            "최종 촬영",
            len(done) >= 2,
            f"{tag}: {', '.join(done) or '끝까지 마친 촬영 없음'}" if folder else "아직 없음",
        ),
        ("07", "원본 영상 검증", fine("행동과 화면") and fine("프레임"), checked[-1].name if checked else "없음"),
        *(
            (
                n,
                f"{t} 영상 만들기",
                video[n].exists(),
                str(video[n].relative_to(OUT)) if folder else "촬영한 뒤에 만듭니다",
            )
            for n, (_, t) in VIDEOS.items()
        ),
        ("11", "자막과 대본", len(srt) >= 2, f"subtitles/{tag}: {len(srt)}개" if folder else "촬영한 뒤에 만듭니다"),
        (
            "12",
            "개인정보 검사",
            fine("개인정보"),
            "자동 검사만 통과로 적습니다. 공개하기 전에 사람이 끝까지 봐야 합니다",
        ),
        ("13", "최종 보고", (ROOT / "docs/HANCOM_TEST_REPORT.md").exists(), "docs/HANCOM_TEST_REPORT.md"),
    ]


def status() -> str:
    rows = steps()
    for n, name, ok, what in rows:
        print(f"  {n} {'완료' if ok else '남음'}  {name}: {what}")
    left = next((n for n, _, ok, _ in rows if not ok), "")
    print(f"\n결과물 폴더: {OUT}")
    print(f"다음 단계: {left}" if left else "모든 단계를 마쳤습니다.")
    return left


def tool(name: str, *args: str) -> None:
    print(f"\n■ {name} {' '.join(args)}", flush=True)
    if subprocess.run([sys.executable, "-X", "utf8", str(HERE / name), *args]).returncode:
        raise SystemExit(
            f"{name}에서 멈췄습니다. 원본 녹화는 그대로 있습니다. 위의 안내를 보고 scripts\\hwp-resume.ps1 로 이어 가세요."
        )


def render(folder: Path) -> None:
    """남은 영상만 만든다. 이미 있는 것은 다시 만들지 않는다."""
    if not (folder / "CAVLET_EXAONE_HWP_Raw.mp4").exists():
        tool("render.py", "raw", str(folder))
    left = []
    for what, (d, t) in {"demo": VIDEOS["08"], "shorts": VIDEOS["09"], "portfolio": VIDEOS["10"]}.items():
        if (OUT / d / folder.name / f"CAVLET_EXAONE_HWP_{t}.mp4").exists():
            print(f"{t}: 이미 있어 그대로 둡니다.")
        else:
            left.append(what)
    if left:
        tool("render.py", ",".join(left), str(folder))
    tool("captions.py", str(folder))
    tool("validate.py", str(folder))


def resume() -> None:
    left = status()
    if not left:
        return
    if left in HANDS:
        script = {"04": "hwp-test.ps1 -Real", "05": "hwp-test.ps1 -Exaone", "06": "hwp-demo.ps1"}[left]
        print(
            f"\n{left} 단계는 실제 마우스와 키보드를 움직입니다. 스스로 시작하지 않으니, 준비되면 scripts\\{script} 을 실행해 주세요."
        )
    elif left in ("01", "03"):
        print(f"\nscripts\\hwp-{'check' if left == '01' else 'test'}.ps1 을 실행해 주세요.")
    elif left == "13":
        print("\n남은 것은 보고서뿐입니다.")
    elif folder := shot():
        render(folder)


def main(argv: list[str]) -> None:
    what = argv[0] if argv else "status"
    if what == "check":
        rows = check()
        for name, ok, said in rows:
            print(f"  {'준비됨' if ok else '필요함'}  {name}: {said}")
        ok = all(r[1] for r in rows)
        MARKS.mkdir(parents=True, exist_ok=True)
        (MARKS / "env.json").write_text(
            json.dumps(
                {"ok": ok, "at": datetime.now().isoformat(timespec="seconds"), "rows": rows},
                ensure_ascii=False,
                indent=1,
            ),
            "utf-8",
        )
        print("\n모두 준비됐습니다." if ok else "\n‘필요함’으로 나온 것을 먼저 해결해 주세요.")
        sys.exit(not ok)
    elif what == "tested":  # hwp-test.ps1 이 시험을 마친 뒤 결과를 적는다
        MARKS.mkdir(parents=True, exist_ok=True)
        mark = {"ok": argv[1] == "0", "said": argv[2], "at": datetime.now().isoformat(timespec="seconds")}
        (MARKS / "tests.json").write_text(json.dumps(mark, ensure_ascii=False), "utf-8")
    elif what == "render":
        render(Path(argv[1]).resolve() if len(argv) > 1 else T.newest())
    elif what == "resume":
        resume()
    else:
        status()


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "backend"))
    main(sys.argv[1:])
