# ruff: noqa: E501 (보고 문구는 한 줄로 둔다)
"""시연 영상과 실행 기록을 검사한다. 사용법: .venv\\Scripts\\python.exe demo\\exaone\\verify.py

1. 영상과 기록의 시각: 기록된 행동마다 그 시각에 화면이 바뀌었는지, 기록에 없는 화면 변화는 없는지 본다.
2. 완성 영상: 규격, 끝까지 재생, 검은 화면, 멈춘 화면.
3. 호출과 비용: 공급자별 호출 수와 금액, 결과 파일의 지문.
4. 개인정보: 키, 이메일, 사용자 폴더 이름이 기록과 영상 파일에 있는지. 값은 화면에 적지 않는다.
"""

import hashlib
import json
import re
import sqlite3
import subprocess
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from edit import FPS, HERE, LOGS, RAW, Take, ts
from PIL import Image, ImageChops

ROOT = HERE.parents[1]
W, H = 512, 384
PANEL = 367  # 이 아래는 작업 표시줄(시계)이라 비교에서 뺀다


def changes(stem: str) -> list[tuple[float, int]]:
    """앞 프레임과 달라진 때와 달라진 점의 수. 글자 커서가 깜박이는 정도는 뺀다."""
    cmd = ["ffmpeg", "-v", "error", "-i", str(RAW / f"{stem}_desktop.mkv"), "-vf", f"scale={W}:{H}:flags=area"]
    p = subprocess.Popen([*cmd, "-f", "rawvideo", "-pix_fmt", "gray", "-"], stdout=subprocess.PIPE)
    out, before, n = [], None, 0
    while len(buf := p.stdout.read(W * H)) == W * H:
        im = Image.frombuffer("L", (W, H), buf).crop((0, 0, W, PANEL))
        if before is not None:
            moved = ImageChops.difference(im, before).point(lambda v: 255 if v > 24 else 0).histogram()[255]
            if moved > 40:
                out.append((n / FPS, moved))
        before, n = im, n + 1
    return out


def match(stem: str) -> dict:
    """행동을 기록한 때부터 바뀐 화면을 읽은 때까지를 한 구간으로 본다. 화면 변화는 모두 이 구간 안에 있어야 한다."""
    t = Take(stem)
    seen = changes(stem)
    spans, silent = [], []
    acts = [e for e in t.events if e[1] == "action" and e[0] >= t.start - 3]
    for at, _, p in acts:
        nxt = [e[0] for e in t.events if e[0] > at and e[1] in ("screen", "action_failed", "model_call")]
        end = min(nxt) if nxt else at + 3
        spans.append((at - t.start, end - t.start, p.get("text", "")))
        if not any(at - t.start - 0.1 <= s <= end - t.start + 0.6 for s, _ in seen):
            silent.append(p.get("text", ""))
    if t.trouble:
        spans.append((t.trouble - t.start, t.trouble - t.start + 2, "일부러 일으킨 사고"))
    last = t.last_live - t.start
    stray = [
        (round(s, 2), n)
        for s, n in seen
        if s < last and s > 1.5 and not any(a - 0.1 <= s <= b + 1.2 for a, b, _ in spans)
    ]
    return {
        "stem": stem, "acts": len(acts), "silent": silent, "stray": stray,
        "gap": t.log["clock_gap"], "head": round(t.start - acts[0][0], 2) if acts else None,
    }  # fmt: skip


def film(p: Path) -> str:
    probe = ["ffprobe", "-v", "error", "-select_streams", "v", "-of", "json", "-show_entries"]
    info = json.loads(
        subprocess.run(
            [*probe, "stream=codec_name,width,height,avg_frame_rate,pix_fmt:format=duration,size", str(p)],
            capture_output=True,
            text=True,
        ).stdout
    )
    s, f = info["streams"][0], info["format"]
    run = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(p), "-vf", "blackdetect=d=0.2:pic_th=0.98,freezedetect=n=-60dB:d=6", "-an", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )  # fmt: skip
    black = len(re.findall(r"black_start", run.stderr))
    starts = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", run.stderr)]
    lasts = [float(x) for x in re.findall(r"freeze_duration: ([\d.]+)", run.stderr)]
    lasts += [float(f["duration"]) - a for a in starts[len(lasts) :]]  # 끝까지 멈춰 있으면 길이가 나오지 않는다
    still = [f"{a:.0f}초부터 {b:.0f}초" for a, b in zip(starts, lasts, strict=True)]
    errors = len(re.findall(r"(?i)error|invalid|corrupt", run.stderr))
    return (
        f"{p.relative_to(HERE).as_posix()}: {s['codec_name']} {s['width']}x{s['height']} {s['avg_frame_rate']} {s['pix_fmt']} "
        f"{float(f['duration']):.1f}초 {int(f['size']) / 1e6:.1f}MB, 끝까지 재생 {'됨' if run.returncode == 0 and not errors else '안 됨'}, "
        f"검은 화면 {black}곳, 6초 넘게 멈춘 곳 {still or '없음'}"
    )


def secrets() -> None:
    env = dict(re.findall(r"^[ \t]*([A-Z_]*KEY)[ \t]*=[ \t]*(\S{8,})[ \t]*$", (ROOT / ".env").read_text("utf-8"), re.M))
    look = {f".env의 {k}": v.strip("\"'") for k, v in env.items()}
    look |= {
        "사용자 폴더 이름": f"Users\\{Path.home().name}",
        "사용자 폴더 이름(/)": f"Users/{Path.home().name}",
        "인증 헤더": "Bearer ",
    }
    mail = subprocess.run(["git", "config", "user.email"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    look["이메일"] = mail or "@"
    files = [p for d in ("raw", "edited", "shorts", "logs") for p in (HERE / d).rglob("*") if p.is_file()]
    for name, v in look.items():
        forms = {v.encode(), v.replace("\\", "\\\\").encode()}
        hit = [p.relative_to(HERE).as_posix() for p in files if any(x in p.read_bytes() for x in forms)]
        print(f"  {name}: {'없음' if not hit else f'있음 {hit[:5]}'}")
    print(f"  검사한 파일 {len(files)}개")


def main() -> None:
    stems = [p.stem for p in sorted(LOGS.glob("?_take*.json"))]
    movies = [
        *sorted((HERE / "edited").glob("*.mp4")),
        *sorted((HERE / "shorts").glob("*.mp4")),
        *sorted(RAW.glob("*.mp4")),
    ]
    with ProcessPoolExecutor(6) as pool:
        a, b = pool.map(match, stems), pool.map(film, movies)
        print("영상과 기록의 시각")
        for r in a:
            print(f"  {r['stem']}: 행동 {r['acts']}개, 화면이 바뀌지 않은 행동 {r['silent'] or '없음'}, 기록에 없는 변화 {r['stray'] or '없음'}, "
                  f"시계 차이 {r['gap']}초, 첫 행동보다 {r['head']}초 뒤 녹화 시작")  # fmt: skip
        print("영상 파일")
        for r in b:
            print(" ", r)
    print("호출과 비용")
    for s in stems:
        o = json.loads((LOGS / f"{s}.json").read_text("utf-8"))
        who = sorted({c["provider"] for c in o["calls"]})
        bad = sum(c["status"] == "FAILED" for c in o["calls"])
        cost = sum(c["actual_micro"] or 0 for c in o["calls"])
        use = [json.loads(c["usage"] or "{}") for c in o["calls"]]
        tok = [sum(u.get(k, 0) or 0 for u in use) for k in ("input_tokens", "cache_read_input_tokens", "output_tokens")]
        same = all(
            hashlib.sha256((LOGS / "results" / f"{s}_{f['name']}").read_bytes()).hexdigest() == f["sha256"]
            for f in o["files"]
        )
        print(f"  {s}: {o['status']}, 요청부터 {ts(o['finished_at']) - o['asked_at']:.0f}초, 실행 {o['elapsed_ms'] / 1000:.0f}초, 호출 {len(o['calls'])}(실패 {bad}) {who}, "
              f"토큰 {tok[0] + tok[1]:,} + {tok[2]:,}, 행동 {len(o['tools'])}, ${cost / 1e6:g}, 결과 파일 지문 {'일치' if same else '불일치'}")  # fmt: skip
    for db in [*HERE.glob("studio*/data/agent.db"), ROOT / "data/agent.db"]:
        with sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True) as d:
            rows = d.execute(
                "select provider,count(*),coalesce(sum(actual_micro),0) from model_calls group by provider"
            ).fetchall()
        print(f"  {db.relative_to(ROOT).as_posix()}: {rows}")
    print("개인정보")
    secrets()


if __name__ == "__main__":
    main()
