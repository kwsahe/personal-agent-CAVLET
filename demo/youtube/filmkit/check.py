# ruff: noqa: E501 (보고 문구는 한 줄로 둔다)
"""만든 영상을 검사하고 검수표를 남긴다. PC를 움직이지 않고 모델도 부르지 않는다.

.venv\\Scripts\\python.exe demo\\youtube\\filmkit\\check.py exaone_hwp [--target shorts] [--style cavalier]

규격과 길이, 빈 화면과 멈춘 구간 후보, 자막, 편집표와 맞는지, 글자로 보이는 개인정보를 본다.
도구가 알 수 없는 것은 통과로 적지 않고 ‘미확인’으로 남겨 사람이 보게 한다.
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "hancom")]
import validate as O  # noqa: E402, N812  규격, 자막, 개인정보 검사를 그대로 쓴다
from PIL import Image, ImageChops  # noqa: E402

from filmkit import board as B  # noqa: E402, N812
from filmkit import make as M  # noqa: E402, N812
from filmkit.settings import TARGETS, Bad, Show  # noqa: E402
from filmkit.voice import picture  # noqa: E402

Row = tuple[str, str, str]  # 결과(통과, 확인 필요, 미확인, 해당 없음), 항목, 본 것
LOOK = 10  # 빈 화면과 멈춤을 볼 때 1초에 읽는 장 수
EMPTY = 0.995  # 한 가지 색이 이만큼을 넘으면 빈 화면 후보
NOISE = 24  # 키프레임마다 생기는 압축 잡음은 15쯤이다. 글자 하나가 늘면 60을 넘는다
STILL = 3.0  # 화면 카드가 이만큼(초) 그대로이면 멈춘 구간 후보
OUTSIDE = {
    "이 PC의 경로": r"[A-Za-z]:\\|/Users/",
    "비공개 저장소": r"github\.com|personal-agent",
}
BY_EYE = (
    "사진이나 얼굴",
    "Windows 알림",
    "사용자 이름과 계정 그림",
    "다른 창의 제목과 창 목록",
    "최근 문서 이름",
)


BY_HAND = "## 사람이 볼 것"


def ok(good: bool) -> str:
    return "통과" if good else "확인 필요"


def spec(p: Path, show: Show, sheet: B.Sheet) -> list[Row]:
    look = show.layouts[sheet.target]
    ask = ["ffprobe", "-v", "error", "-of", "json", "-show_entries", "stream=codec_type,codec_name,width,height,avg_frame_rate,pix_fmt,nb_frames:format=format_name,duration", str(p)]  # fmt: skip
    info = json.loads(subprocess.run(ask, capture_output=True, text=True, check=True).stdout)
    s, sec = info["streams"][0], float(info["format"]["duration"])
    want = ("h264", *look.size, "30/1", "yuv420p")
    got = (s["codec_name"], s["width"], s["height"], s["avg_frame_rate"], s["pix_fmt"])
    O.V.HERE = show.out
    told = O.V.film(p)
    low, high = show.length(sheet.target)
    return [
        (ok(got == want and "mp4" in info["format"]["format_name"]), "규격", " ".join(map(str, got)) + " mp4"),
        (
            "해당 없음" if show.material.mark else ok(low <= sec <= high),  # 가상 자료는 길이를 맞추지 않는다
            "길이",
            f"{sec:.1f}초 (목표 {low:g}~{high:g}초)",
        ),
        (ok(len(info["streams"]) == 1), "소리 없음", f"흐름 {len(info['streams'])}개"),
        (
            ok(int(s["nb_frames"]) == sheet.shots[-1].end),
            "편집표와 프레임 수",
            f"{s['nb_frames']} / {sheet.shots[-1].end}",
        ),
        (
            ok("끝까지 재생 됨" in told and "검은 화면 0곳" in told),
            "끝까지 재생, 검은 화면",
            told.split("MB, ", 1)[1].split(", 6초")[0].split(", 소리")[0],
        ),
    ]


def quiet(p: Path, show: Show, shot: B.Shot, target: str) -> tuple[list[str], list[str], list[str]]:
    """장면의 화면 자리만 보아 빈 구간, 멈춘 구간, 읽으라고 멈춰 둔 구간을 찾는다. 움직이는 진행 막대는 넣지 않는다.

    글과 표만 있는 장면, 그리고 조작이 끝난 뒤 결과를 읽을 시간(hold)은 멈춰 있는 것이 맞다.
    """
    look = show.layouts[target]
    x, y, w, h = look.screen if shot.runs else look.body
    if shot.component == "Scene3D":  # 화면을 꽉 채운다. 위아래의 글과 진행 막대만 뺀다
        x, y, w, h = 0, round(look.size[1] * 0.13), look.size[0], round(look.size[1] * 0.58)
    wide = 480
    high = round(h * wide / w / 2) * 2
    start = shot.start / B.FPS
    crop = f"crop={w - 40}:{h - 40}:{x + 20}:{y + 20},fps={LOOK},scale={wide}:{high}:flags=area,format=gray"
    run = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{shot.frames / B.FPS:.3f}", "-i", str(p), "-vf", crop, "-f", "rawvideo", "-"], capture_output=True)  # fmt: skip
    size, blank, still, read, was, same = wide * high, [], [], [], None, 0
    long = max if shot.component == "SplitScreen" else sum  # 나눈 화면의 조각들은 함께 돈다
    moving = long([r.frames for r in shot.runs if r.kind not in ("still", "hold")] or [0]) / B.FPS
    count = len(run.stdout) // size
    for i in range(count + 1):
        im = Image.frombytes("L", (wide, high), run.stdout[i * size : (i + 1) * size]) if i < count else None
        if im:
            hist = im.histogram()
            top = max(range(256), key=hist.__getitem__)
            if sum(hist[max(0, top - 8) : top + 9]) / size >= EMPTY:
                blank.append(i)
        if im and was and ImageChops.difference(im, was).getextrema()[1] <= NOISE:
            same += 1
        else:
            if same / LOOK >= STILL:
                since = (i - same - 1) / LOOK
                (still if since < moving - 0.2 else read).append(
                    f"{shot.id} {start + since:.1f}초부터 {same / LOOK:.1f}초"
                )
            same = 0
        was = im
    runs, spans = [], []
    for i in blank:  # 이어진 것끼리 묶는다
        if runs and i - runs[-1][-1] == 1:
            runs[-1].append(i)
        else:
            runs.append([i])
    spans = [f"{shot.id} {start + r[0] / LOOK:.1f}초부터 {len(r) / LOOK:.1f}초" for r in runs if len(r) >= 3]
    return spans, still, read


def leaks(texts: dict[str, str], look: dict[str, re.Pattern[str]]) -> list[str]:
    """설명란, 자막, 대본에 밖으로 나가면 안 되는 글이 있는지. 값은 적지 않는다."""
    all_ = look | {k: re.compile(v, re.I) for k, v in OUTSIDE.items()}
    return [f"{name}: {what}" for name, s in texts.items() for what, rx in all_.items() if rx.search(s)]


def eyes(show: Show, sheet: B.Sheet, look: dict[str, re.Pattern[str]]) -> tuple[int, list[dict]]:
    """화면의 글자에서 개인정보를 찾는다. 장면의 조각마다 본 결과를 적어 두고, 새로 만든 조각만 다시 읽는다.

    영상이 지금의 조각들을 이어 붙인 것이 아니면 앞서 본 결과를 믿지 않고 영상 전체를 읽는다.
    """
    p, files = M.names(show, sheet), M.pieces(show, sheet)
    made = M._note(p.with_name(p.stem + "_조각.json"))
    if made != {"film": hashlib.sha256(p.read_bytes()).hexdigest(), "pieces": [f.name for f in files]}:
        return O.private(p, look)
    words = hashlib.sha256(repr(sorted((k, r.pattern, r.flags) for k, r in look.items())).encode()).hexdigest()[:12]
    where = show.store / "글자_확인.json"
    book, key = M._note(where), lambda f: f"{f.stem}:{words}"
    todo = [f for f in files if key(f) not in book and f.exists()]
    with ThreadPoolExecutor(3) as pool:
        for f, (n, hits) in zip(todo, pool.map(lambda f: O.private(f, look), todo), strict=True):
            book[key(f)] = [n, [[h["at"], h["what"]] for h in hits]]
            M._keep(where, book)  # 끊겨도 본 것까지는 남는다
    seen = [(s, *book[key(f)]) for s, f in zip(sheet.shots, files, strict=True)]
    hits = [{"video": p.name, "at": round(s.start / B.FPS + (at or 0), 3), "what": what} for s, _, hs in seen for at, what in hs]  # fmt: skip
    return sum(n for _, n, _ in seen), hits


def fresh(show: Show, sheet: B.Sheet) -> Row:
    """지금의 결과와 설정으로 만든 영상인지. 그래프의 숫자만 바뀐 것도 조각의 지문이 달라서 안다."""
    p, files = M.names(show, sheet), M.pieces(show, sheet)
    made = M._note(p.with_name(p.stem + "_조각.json"))
    old = [f.name for f in files if f.name not in made.get("pieces", [])]
    if not old and made.get("film") != hashlib.sha256(p.read_bytes()).hexdigest():
        old = ["영상 파일이 만든 뒤에 바뀌었습니다"]
    return ok(not old), "지금의 결과로 만든 영상", f"낡은 장면: {', '.join(old)}" if old else f"장면 {len(files)}개가 모두 같음"


def upload(show: Show, sheet: B.Sheet) -> list[Row]:
    """올릴 완성본(final)이 방금 본 영상과 같은 화면이고, 자막이 지금의 해설과 같은지."""
    if not (name := sheet.film.final):
        return []
    out = show.out / "final" / f"{name}.mp4"
    if not out.exists():
        return [("미확인", "올릴 완성본", "아직 내보내지 않았습니다. 해설을 얹으면 생깁니다.")]
    rows = [(ok(picture(out) == picture(M.names(show, sheet))), "올릴 완성본의 화면", f"{out.name}, 검사한 영상과 견줌")]
    if said := "".join(t for s in sheet.shots for _, _, t in s.lines):
        srt = out.with_suffix(".srt")
        told = re.sub(r"^\d+\n.*-->.*$", "", srt.read_text("utf-8"), flags=re.M) if srt.exists() else ""
        bare = lambda s: re.sub(r"\s", "", s)  # noqa: E731
        rows.append((ok(bare(told) == bare(said)), "올릴 자막과 지금의 해설", "글자를 모두 견줌"))
    return rows


def film(show: Show, sheet: B.Sheet, look: dict[str, re.Pattern[str]], ocr: bool = True) -> list[Row]:
    p = M.names(show, sheet)
    base = p.with_suffix("")
    side = {t: base.with_name(base.name + t) for t in (".srt", "_내레이션.md", "_타임라인.md", "_설명란.txt", "_편집표.json")}  # fmt: skip
    words = B.srt(sheet, B.width(show, sheet))
    if not words.strip():  # 해설이 없는 영상은 자막 파일을 만들지 않는다
        side.pop(".srt")
    if lost := [q.name for q in (p, *side.values()) if not q.exists()]:
        raise Bad(f"아직 만들지 않은 파일이 있습니다: {', '.join(lost)}")
    texts = {t: q.read_text("utf-8") for t, q in side.items()}
    rows = spec(p, show, sheet)
    starts = {k: r.start for k, r in show.material.takes.items()}
    now = texts.get(".srt", words) == words and texts["_편집표.json"] == B.save(sheet, starts)
    rows.append(
        (ok(now), "지금 설정의 편집표로 만든 것", "같음" if now else "설정이 바뀌었습니다. 다시 만들어 주세요.")
    )
    rows += [fresh(show, sheet), *upload(show, sheet)]
    if show.material.unlike:
        why = show.material.unlike()
        rows.append((ok(not why), "공개한 보고서와 같은 결과", why or "같음"))
    if any(s.lines for s in sheet.shots):
        for name, good, seen in O.subtitles(side[".srt"], sheet.seconds):
            rows.append((ok(good), "자막" + name.split(":")[1], str(seen)))
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(lambda s: quiet(p, show, s, sheet.target), sheet.shots))
    blank, still, read = ([x for one in part for x in one] for part in zip(*got, strict=True))
    rows.append((ok(not blank), "빈 화면 후보", ", ".join(blank) or "없음"))
    rows.append((ok(not still), f"실제 화면이 {STILL:g}초 넘게 멈춘 구간 후보", ", ".join(still) or "없음"))
    if read:
        rows.append(("해당 없음", "읽을 시간으로 멈춰 둔 곳", ", ".join(read)))
    public = {t: s for t, s in texts.items() if t != "_편집표.json"}
    bad = leaks(public, look)
    rows.append((ok(not bad), "설명란, 자막, 대본의 개인정보", ", ".join(bad) or "없음"))
    if ocr:
        n, hits = eyes(show, sheet, look)
        rows.append(
            (
                ok(not hits),
                "화면 글자의 개인정보(OCR)",
                f"달라진 프레임 {n}장을 읽음, 걸린 것 {O.group(hits) or '없음'}",
            )
        )
    else:
        rows.append(("미확인", "화면 글자의 개인정보(OCR)", "이번에는 읽지 않았습니다."))
    return rows


def masks(show: Show) -> Row:
    what = "원본의 가림을 모든 프레임에서 확인"
    if left := M.uncovered(show):
        return "미확인", what, f"지금의 원본과 가림 코드로 아직 보지 않은 녹화가 {len(left)}개 있습니다."
    d = M._note(M.masks(show))
    return "통과", what, " / ".join(d[n]["line"] for n in show.material.veils) or "가릴 것이 없는 자료"


def report(show: Show, sheet: B.Sheet, rows: list[Row]) -> str:
    """검수표. 도구가 본 것과 사람이 볼 것을 나눠 적는다."""
    clean = lambda s: s.replace("|", "\\|")  # noqa: E731
    out = [
        f"# {show.episode.name} {sheet.film.suffix} 검수표",
        "",
        f"검사한 때: {datetime.now():%Y-%m-%d %H:%M}",
        "",
        "## 도구가 본 것",
        "",
        "| 결과 | 항목 | 본 것 |",
        "|---|---|---|",
        *(f"| {a} | {b} | {clean(c)} |" for a, b, c in rows),
        "",
        BY_HAND,
        "",
        "도구는 글자만 읽습니다. 아래는 영상을 보고 결과를 적어 주세요. 적기 전까지는 미확인입니다.",
        "",
        "| 영상 시각 | 장면 | 원본 | " + " | ".join(BY_EYE) + " |",
        "|---|---|---|" + "---|" * len(BY_EYE),
    ]
    starts = {k: r.start for k, r in show.material.takes.items()}
    for s in sheet.shots:
        if s.runs:
            src = ", ".join(f"{t} {min(r.a for r in rs) - starts[t]:.1f}~{max(r.b for r in rs) - starts[t]:.1f}초" for t in dict.fromkeys(r.take for r in s.runs) for rs in [[r for r in s.runs if r.take == t]])  # fmt: skip
            out.append(f"| {B.clock(s.start / B.FPS)}~{B.clock(s.end / B.FPS)} | {s.id} | {src} |" + " 미확인 |" * len(BY_EYE))  # fmt: skip
    out += [
        "",
        "- [ ] 영상 전체를 처음부터 끝까지 한 번 봄 (미확인)",
        "- [ ] 휴대전화에서 글자가 읽히는지 봄 (미확인)",
        "",
    ]
    return "\n".join(out)


def put(p: Path, text: str) -> None:
    """사람이 적은 결과가 있으면 지우지 않고 archive 로 옮긴 뒤 새로 쓴다."""
    if p.exists() and p.read_text("utf-8").partition(BY_HAND)[2] != text.partition(BY_HAND)[2]:
        M.keep(p)
    p.write_text(text, "utf-8")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="만든 영상을 검사합니다.")
    ap.add_argument("episode")
    ap.add_argument("--style")
    ap.add_argument("--target", default="all", choices=("all", *TARGETS))
    ap.add_argument("--rehearse", action="store_true", help="가상 자료로 만든 것을 본다")
    ap.add_argument("--no-ocr", action="store_true", help="화면 글자를 읽지 않는다. 검수표에 미확인으로 남는다")
    a = ap.parse_args(argv)
    show, look = Show(a.episode, a.style, a.rehearse), O.words()
    wanted = [t for t in TARGETS if t in show.episode.films] if a.target == "all" else [a.target]
    total: Counter[str] = Counter()
    for t in wanted:
        sheet = B.sheet(show, t)
        print(f"{t}: {sheet.seconds:.0f}초 영상을 검사하는 중입니다.", flush=True)
        rows = [*film(show, sheet, look, not a.no_ocr), masks(show)]
        base = M.names(show, sheet).with_suffix("")
        put(base.with_name(base.name + "_검수.md"), report(show, sheet, rows))
        print(f"\n{base.name}")
        for r in rows:
            total[r[0]] += 1
            print("  ", "  ".join(r), flush=True)
    print("\n" + ", ".join(f"{k} {v}개" for k, v in total.items()) + ". 사람이 볼 것은 검수표에 미확인으로 남겼습니다.")
    return 1 if total["확인 필요"] else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Bad as e:
        sys.exit(str(e))
