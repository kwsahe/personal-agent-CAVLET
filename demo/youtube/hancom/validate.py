# ruff: noqa: E501 (보고 문구는 한 줄로 둔다)
"""만든 영상과 자막, 개인정보를 검사한다. 사용법: .venv\\Scripts\\python.exe demo\\youtube\\hancom\\validate.py [촬영 폴더]

1. 원본: 끝까지 재생되는지, 프레임이 빠졌는지, 행동마다 화면이 정말 바뀌었는지.
2. 완성 영상: 규격, 재생 오류, 검은 화면, 오래 멈춘 곳, 소리가 없는지.
3. 자막: 영상보다 길지 않은지, 서로 겹치지 않는지, 읽을 수 있는 빠르기인지.
4. 개인정보: 화면이 달라진 프레임을 모두 이 PC 안의 OCR 로 읽어 계정 이름, 이메일, 키, 개인 폴더가 있는지 찾는다.

자동으로 알 수 없는 것(사용자의 한글 이름, 얼굴, 말투)은 통과로 적지 않고 사람이 볼 것으로 남긴다.
"""

import json
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import timeline as T

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "exaone"))
import verify as V  # noqa: E402, N812

SIZES = {"Demo": (1920, 1080, 180, 300), "Shorts": (1080, 1920, 50, 60), "Portfolio": (1920, 1080, 60, 90)}
FAST = 7.5  # 한국어 해설이 따라갈 수 있는 빠르기. 1초에 읽는 글자 수(빈칸 제외)


def words() -> dict[str, re.Pattern[str]]:
    """화면에 나오면 안 되는 글. 값은 어디에도 적지 않고, 걸렸는지만 알린다."""

    def git(k: str) -> str:
        run = subprocess.run(["git", "config", k], capture_output=True, text=True, encoding="utf-8", cwd=T.ROOT)
        return run.stdout.strip()

    loose = lambda s: r"\s*".join(map(re.escape, s.replace(" ", "")))  # noqa: E731 OCR 은 글자 사이를 띄우기도 한다
    home, name, mail = Path.home().name, git("user.name"), git("user.email")
    out = {
        "Windows 계정 이름": loose(home),
        "이메일": r"[\w.+-]{2,}\s*@\s*[\w-]{2,}\s*\.\s*\w{2,}",
        "API 키": r"sk-ant-|flp_\w|api[_ ]?key\s*[=:]\s*\S{8}|Bearer\s+\S{8}",
    }
    if name:
        out["Git 이름"] = loose(name)
    if mail:
        out["내 이메일 앞부분"] = loose(mail.split("@")[0])
    out["개인 폴더"] = r"C:\s*[\\₩/]\s*Users|OneDrive|바탕\s?화면|다운로드|내\s?PC|즐겨찾기"
    out["한글의 최근 문서와 복구"] = r"최근\s?문서|문서\s?복구|복구할"
    return {k: re.compile(v, re.I) for k, v in out.items()}


def probe(p: Path) -> dict:
    ask = [
        "ffprobe",
        "-v",
        "error",
        "-of",
        "json",
        "-show_entries",
        "stream=codec_type,codec_name,width,height,avg_frame_rate,nb_frames:format=duration,size",
        str(p),
    ]
    return json.loads(subprocess.run(ask, capture_output=True, text=True, check=True).stdout)


def movie(p: Path) -> list[tuple[str, bool, str]]:
    kind = p.stem.rsplit("_", 1)[-1]
    w, h, low, high = SIZES[kind]
    info = probe(p)
    s, sec = info["streams"][0], float(info["format"]["duration"])
    told = V.film(p)
    return [
        (f"{kind}: 규격", (s["codec_name"], s["width"], s["height"], s["avg_frame_rate"]) == ("h264", w, h, "30/1"), f"{s['codec_name']} {s['width']}x{s['height']} {s['avg_frame_rate']}"),
        (f"{kind}: 길이", low <= sec <= high, f"{sec:.1f}초 (목표 {low}~{high}초)"),
        (f"{kind}: 소리 없음", len(info["streams"]) == 1, f"흐름 {len(info['streams'])}개"),
        (f"{kind}: 끝까지 재생", "끝까지 재생 됨" in told and "검은 화면 0곳" in told, told.split(": ", 1)[1]),
    ]  # fmt: skip


def source(folder: Path, stem: str) -> list[tuple[str, bool, str]]:
    """원본과 기록이 맞는지. 글을 쓰거나 누른 행동이라면 그동안 화면이 바뀌어야 한다."""
    T.use(folder)
    V.RAW = folder
    take = T.Take(stem)
    seen = [s for s, _ in V.changes(stem)]
    acts = [(a - take.start, b - take.start, what) for a, b, _, what in take.acts()]
    still = [what for a, b, what in acts if not any(a - 0.2 <= s <= b + 0.8 for s in seen)]
    log = (folder / f"{stem}_desktop.log").read_text("utf-8", "replace")
    lost = max([int(n) for n in re.findall(r"drop=\s*(\d+)", log)] or [0])
    twice = max([int(n) for n in re.findall(r"dup=\s*(\d+)", log)] or [0])
    rate = [float(x) for x in re.findall(r"fps=\s*([\d.]+)", log)]
    return [
        (f"{stem}: 행동과 화면", not still, f"행동 {len(acts)}개, 화면이 바뀌지 않은 것 {still or '없음'}"),
        (
            f"{stem}: 프레임",
            lost == 0 and bool(rate) and rate[-1] > 28,
            f"초당 {rate[-1] if rate else '?'}장, 빠짐 {lost}, 겹침 {twice}",
        ),
        (f"{stem}: 모르는 창", not take.log["strangers"], f"{len(take.log['strangers'])}개"),
    ]


def stamp(s: str) -> float:
    h, m, rest = s.split(":")
    return int(h) * 3600 + int(m) * 60 + float(rest.replace(",", "."))


def subtitles(srt: Path, seconds: float) -> list[tuple[str, bool, str]]:
    rows = re.findall(r"([\d:,]+) --> ([\d:,]+)\n(.+?)(?:\n\n|\Z)", srt.read_text("utf-8"), re.S)
    times = [(stamp(a), stamp(b), re.sub(r"\s", "", s)) for a, b, s in rows]
    clash = [i + 1 for i, (x, y) in enumerate(zip(times, times[1:], strict=False)) if x[1] > y[0] + 0.001]
    fast = [i + 1 for i, (a, b, s) in enumerate(times) if len(s) / max(0.1, b - a) > FAST]
    ok = bool(times) and times[-1][1] <= seconds + 0.05
    return [
        (f"{srt.stem}: 길이", ok, f"{len(times)}줄, 끝 {times[-1][1] if times else 0:.1f}초 / 영상 {seconds:.1f}초"),
        (f"{srt.stem}: 겹침", not clash, clash or "없음"),
        (f"{srt.stem}: 빠르기", not fast, f"1초에 {FAST}자를 넘는 줄 {fast or '없음'}"),
    ]


def read_text(pictures: Path) -> dict[str, str]:
    """폴더의 그림을 읽는다. 넷으로 나눠 동시에 돌린다."""
    files = sorted(pictures.glob("*.jpg"))

    def some(i: int) -> list[str]:
        part = pictures / f"part{i}"
        part.mkdir()
        for f in files[i::4]:
            f.rename(part / f.name)
        out = pictures / f"read{i}.txt"
        ps = [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(HERE / "ocr.ps1"),
            str(part),
            str(out),
        ]
        subprocess.run(ps, check=True, capture_output=True)
        return out.read_text("utf-8").splitlines()

    with ThreadPoolExecutor(4) as pool:
        return {n: s for rows in pool.map(some, range(4)) for n, _, s in (r.partition("\t") for r in rows)}


def private(p: Path, look: dict[str, re.Pattern[str]]) -> tuple[int, list[dict]]:
    """화면이 달라진 프레임을 모두 읽는다. 같은 그림이 이어지는 프레임은 첫 장이 대신한다."""
    with tempfile.TemporaryDirectory() as tmp:
        keep = "mpdecimate=hi=64*24:lo=64*8:frac=0.02,settb=1/1000"
        run = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(p), "-vf", f"{keep},showinfo", "-fps_mode", "passthrough", "-q:v", "2", f"{tmp}/%06d.jpg"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace")  # fmt: skip
        at = [float(x) for x in re.findall(r"pts_time:([\d.]+)", run.stderr)]
        said = read_text(Path(tmp))
    hits = []
    for name, text in sorted(said.items()):
        i = int(name[:6]) - 1
        hits += [
            {"video": p.name, "at": at[i] if i < len(at) else None, "what": k}
            for k, rx in look.items()
            if rx.search(text)
        ]
    return len(said), hits


def group(hits: list[dict]) -> list[str]:
    """이어진 시각을 한 구간으로."""
    out: list[list] = []
    for h in sorted(hits, key=lambda h: (h["video"], h["what"], h["at"] or 0)):
        if out and out[-1][:2] == [h["video"], h["what"]] and h["at"] - out[-1][3] < 1.5:
            out[-1][3] = h["at"]
        else:
            out.append([h["video"], h["what"], h["at"], h["at"]])
    return [f"{v} {a:.1f}~{b:.1f}초: {w}" for v, w, a, b in out]


def made(folder: Path) -> list[Path]:
    where = [T.OUT / d / folder.name for d in ("edited", "shorts", "portfolio")]
    return [p for d in where for p in sorted(d.glob("CAVLET_*.mp4"))]


def main(argv: list[str]) -> None:
    folder = Path(argv[0]).resolve() if argv else T.newest()
    look, movies, V.HERE = words(), made(folder), T.OUT
    rows: list[tuple[str, bool, str]] = []
    jobs: list[Callable[[], list]] = [lambda p=p: movie(p) for p in movies]
    with ThreadPoolExecutor(4) as pool:
        for r in pool.map(lambda j: j(), jobs):
            rows += r
    for s in T.stems(folder):
        rows += source(folder, s)
    for p in movies:
        srt = T.OUT / "subtitles" / folder.name / f"{p.stem}.srt"
        if srt.exists():
            rows += subtitles(srt, float(probe(p)["format"]["duration"]))
    hits: list[dict] = []
    for p in movies:
        n, found = private(p, look)
        hits += found
        rows.append(
            (f"{p.stem}: 개인정보 글자", not found, f"달라진 프레임 {n}장을 읽음, 걸린 것 {group(found) or '없음'}")
        )
    for name, ok, what in rows:
        print(f"{'통과' if ok else '확인 필요'}  {name}: {what}")
    left = [
        "사용자의 한글 이름처럼 이 도구가 모르는 글",
        "글자가 아닌 그림(사진, 아이콘)",
        "영상 전체를 사람이 한 번 끝까지 보기",
    ]
    print("자동으로 알 수 없어 사람이 볼 것:", ", ".join(left))
    out = T.OUT / "reports" / f"{folder.name}_검사_{datetime.now():%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps({"rows": rows, "hits": group(hits), "사람이 볼 것": left}, ensure_ascii=False, indent=1), "utf-8"
    )
    print("기록:", out)
    if not all(ok for _, ok, _ in rows):
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
