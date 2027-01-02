# ruff: noqa: E501 (명령과 안내 문구는 한 줄로 둔다)
"""해설 음성을 영상에 얹는다. 음성은 여기서 만들지 않는다.

python voice.py exaone_hwp --target all --voice 내목소리 --write    아직 음성이 없는 문장만 script.json 에 적는다
(밖의 음성 도구로 그 폴더의 audio/<이름>.wav 또는 .flac 을 만든다)
python voice.py exaone_hwp --target demo --voice 내목소리           영상에 얹고 자막을 음성에 맞춘다

음성의 이름은 차례가 아니라 읽는 말과 목소리 설정의 지문이다. 문장을 끼워 넣거나 옮겨도 나머지를 다시 만들지 않고,
문장이 바뀌면 이름이 달라져 옛 음성이 섞이지 않는다. 같은 문장은 모든 영상이 함께 쓴다.
"""

import argparse
import filecmp
import hashlib
import json
import re
import subprocess
import sys
import wave
from array import array
from itertools import groupby
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from filmkit import board as B  # noqa: E402
from filmkit import make as M  # noqa: E402
from filmkit import sound as S  # noqa: E402
from filmkit.settings import Bad, Show  # noqa: E402

ONES, TENS = ("", "한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉"), ("", "열", "스물")
COUNT = "개|명|군데|번|가지|장|시간"  # 스물까지는 하나, 둘로 세는 말


def sino(n: int) -> str:
    """일, 이, 삼으로 읽기."""
    if n >= 10_000:
        return (sino(n // 10_000) if n >= 20_000 else "") + "만" + (" " + sino(n % 10_000) if n % 10_000 else "")
    out = ""
    for size, name in ((1000, "천"), (100, "백"), (10, "십"), (1, "")):
        k, n = divmod(n, size)
        out += ("" if k == 1 and name else "영일이삼사오육칠팔구"[k]) + name if k else ""
    return out or "영"


def numbers(text: str) -> str:
    """남은 숫자를 한글로. 음성 도구가 숫자를 영어나 엉뚱한 단위로 읽는 일이 있다. 3D, E2A 같은 이름은 두어 둔다."""

    def one(m: re.Match[str]) -> str:
        n, low, unit = int(m[1].replace(",", "")), m[2], m[3] or ""
        if low:
            said = f"{sino(n)} 점 {''.join('영일이삼사오육칠팔구'[int(c)] for c in low)}"
        elif re.fullmatch(COUNT, unit) and 0 < n <= 20:
            said = "스무" if n == 20 else TENS[n // 10] + ONES[n % 10]
        else:
            said = sino(n)
        return said + (unit if unit == "만" else f" {unit}" if unit else "")

    return re.sub(rf"(?<![A-Za-z\d.])(\d[\d,]*)(?:\.(\d+))?(?![A-Za-z\d])\s?({COUNT}|줄|건|분|초|달러|센트|원|만)?", one, text)


def aloud(show: Show, text: str) -> str:
    """소리 내어 읽을 글. 긴 말부터 바꾸고, 남은 숫자는 한글로 적는다."""
    for word in sorted(show.episode.aloud, key=len, reverse=True):
        text = text.replace(word, show.episode.aloud[word])
    return numbers(text)


def folder(show: Show, voice: str) -> Path:
    if voice not in show.episode.voices:
        raise Bad(f"voices 에 없는 목소리입니다: {voice} (있는 것: {', '.join(show.episode.voices) or '없음'})")
    return show.store / "voice" / voice


def called(show: Show, text: str, voice: str) -> str:
    """음성 파일의 이름. 읽는 말과 목소리 설정이 같으면 같다."""
    tool = json.dumps(show.episode.voices[voice].tool, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(f"{aloud(show, text)}\n{tool}".encode()).hexdigest()[:12]


def sound(show: Show, text: str, voice: str) -> Path | None:
    where = folder(show, voice) / "audio"
    return next((p for e in ("wav", "flac") if (p := where / f"{called(show, text, voice)}.{e}").exists()), None)


def missing(show: Show, sheet: B.Sheet, voice: str) -> list[str]:
    """아직 음성이 없는 문장."""
    return list(dict.fromkeys(t for s in sheet.shots for _, _, t in s.lines if not sound(show, t, voice)))


def write(show: Show, sheets: list[B.Sheet], voice: str) -> Path:
    where = folder(show, voice)
    where.mkdir(parents=True, exist_ok=True)
    need = dict.fromkeys(t for sh in sheets for t in missing(show, sh, voice))
    rows = [{"id": called(show, t, voice), "text": aloud(show, t), "caption": t} for t in need]
    p = where / "script.json"
    p.write_text(json.dumps(show.episode.voices[voice].tool | {"lines": rows}, ensure_ascii=False, indent=1), "utf-8")
    for sh in sheets:  # 직접 읽어 녹음할 때. 읽는 소리대로 적혀 있고, 앞의 이름으로 저장한다
        plain = [f"[{s.id}] {s.start / B.FPS:.1f}초부터 {s.frames / B.FPS:.1f}초\n" + "".join(f"{called(show, t, voice)}.wav  {aloud(show, t)}\n" for _, _, t in s.lines) for s in sh.shots if s.lines]  # fmt: skip
        (where / f"녹음용_대본_{sh.target}.txt").write_text("\n".join(plain), "utf-8")
    return p


Placed = tuple[float, float, float, str]  # 시작, 끝, 빠르기, 자막
PAUSE = 0.22  # 한 장면 안에서 문장 사이의 쉼
SPILL = 0.1  # 마지막 말끝이 다음 장면으로 넘어가도 되는 만큼


def place(sheet: B.Sheet, long: list[float], fastest: float) -> list[Placed]:
    """실제 음성의 길이로 문장마다 읽을 때를 정한다. 넘치는 장면만 조금 빠르게 읽고, 그래도 넘치면 알린다."""
    out: list[Placed] = []
    for s in sheet.shots:
        begin, end = s.start / B.FPS, s.end / B.FPS + SPILL + s.spec.spill
        late = out[-1][1] if out else 0.0
        first = late + PAUSE if late > begin + SPILL else begin + 0.15  # 앞 장면의 말이 정말 넘어온 때에만 늦춘다
        took = long[len(out) : len(out) + len(s.lines)]
        rows: list[Placed] = []
        for step in range(round((fastest - 1) * 50) + 1):
            tempo, t, rows = 1 + step / 50, first, []
            for said, d, (_, _, text) in zip(s.spec.say, took, s.lines, strict=True):
                t = max(t, begin + (0 if isinstance(said, str) else said[0]))
                rows.append((round(t, 3), round(t + d / tempo, 3), round(tempo, 2), text))
                t += d / tempo + PAUSE
            if not rows or rows[-1][1] <= end:
                break
        else:
            need = rows[-1][1] - begin - SPILL
            raise Bad(
                f"{sheet.target} {s.id}: 음성이 장면보다 {rows[-1][1] - end:.1f}초 깁니다. seconds 를 {need:.1f} 이상으로 늘리거나 문장을 줄여 주세요."
            )
        out += rows
    return out


REST = 0.2  # 이보다 짧은 틈은 ㅌ, ㅋ 앞의 막힘일 수 있어 두고, 긴 쉼만 조용하게 한다


def hush(x: array, rate: int) -> list[tuple[float, float]]:
    """문장 안의 쉼에 남은 숨소리와 튀는 소리를 지운다. 말의 앞뒤 0.05초는 건드리지 않는다. 지운 자리(초)를 돌려준다."""
    n = rate // 100
    level = [sum(v * v for v in x[i : i + n]) for i in range(0, len(x) - n + 1, n)]
    if not level:
        return []
    talk = sorted(level)[len(level) * 95 // 100] / 1600  # 말보다 32dB 작으면 쉼으로 본다
    runs = [[k, len(list(g))] for k, g in groupby(v > talk for v in level)]
    for a, b, c in zip(runs, runs[1:], runs[2:]):  # noqa: B905
        if b[0] and b[1] <= 6 and min(a[1], c[1]) >= 5:  # 쉼 가운데 혼자 튀는 0.06초 이하는 말이 아니다
            b[0] = False
    out, at = [], 0
    for on, g in groupby(runs, lambda r: r[0]):
        size = sum(r[1] for r in g)
        if not on and size >= REST * 100 and at and at + size < len(level):
            a, b = (at + 5) * n, (at + size - 6) * n
            for i in range(n):  # 뚝 끊기지 않게 0.01초 동안 줄이고 늘린다
                x[a + i], x[b - 1 - i] = round(x[a + i] * (1 - i / n)), round(x[b - 1 - i] * (1 - i / n))
            x[a + n : b - n] = array("h", bytes(2 * (b - a - 2 * n)))
            out.append((a / rate, b / rate))
        at += size
    return out


def ff(*args: object, cwd: Path | None = None) -> str:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-y", *map(str, args)], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")  # fmt: skip
    if r.returncode:
        raise Bad("음성을 다루다 멈췄습니다: " + r.stderr.strip()[-300:])
    return r.stderr


def loud(p: Path, extra: str = "") -> dict[str, float]:
    log = ff("-i", p, "-af", f"loudnorm=I=-14:TP=-1.5:LRA=11{extra}:print_format=json", "-f", "null", "-")
    return {k: float(v) for k, v in json.loads(log[log.rindex("{") : log.rindex("}") + 1]).items() if k != "normalization_type"}  # fmt: skip


def picture(p: Path) -> str:
    """그림 흐름의 지문. 음성을 얹어도 그림이 그대로인지 본다."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-map", "0:v", "-c", "copy", "-f", "md5", "-"], check=True, capture_output=True, text=True)  # fmt: skip
    return r.stdout.strip()


def build(show: Show, sheet: B.Sheet, voice: str) -> tuple[Path, list[tuple[str, str, str]]]:
    film, where = M.names(show, sheet), folder(show, voice)
    lines = [t for s in sheet.shots for _, _, t in s.lines]
    if not film.exists():
        raise Bad(f"먼저 영상을 만들어 주세요: {film.name}")
    if left := missing(show, sheet, voice):
        raise Bad(f"음성이 없는 문장이 {len(left)}개 있습니다. --write 로 적고 음성을 만들어 주세요. 첫 문장: {left[0]}")
    cut, mix = where / "cut", f"mix_{sheet.target}.wav"
    cut.mkdir(exist_ok=True)
    long, rests = [], []
    quiet = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.03"
    for t in lines:
        raw, out = sound(show, t, voice), cut / f"{called(show, t, voice)}.wav"
        ff("-i", raw, "-af", f"{quiet},areverse,{quiet},areverse,aresample=48000", "-ac", "1", out)
        with wave.open(str(out)) as w:
            said, rate = array("h", w.readframes(w.getnframes())), w.getframerate()
        rests.append([(a + b) / 2 for a, b in hush(said, rate)])
        with wave.open(str(out), "wb") as w:
            w.setparams((1, 2, rate, 0, "NONE", ""))
            w.writeframes(said.tobytes())
        long.append(len(said) / rate)
    rows = place(sheet, long, show.episode.voices[voice].fastest)
    parts = [f"[{i}]atempo={k},adelay={round(a * 1000)}:all=1[a{i}]" for i, (a, _, k, _) in enumerate(rows)]
    cues = S.cues(show, sheet) if show.episode.sounds else []
    parts += [
        f"[{i}]aresample=48000,volume={S.LEVEL[c[1]]}dB,adelay={round(S.start(c) * 1000)}:all=1[a{i}]"
        for i, c in enumerate(cues, len(rows))
    ]
    many = len(rows) + len(cues)
    names = "".join(f"[a{i}]" for i in range(many))
    graph = ";".join([*parts, f"{names}amix=inputs={many}:normalize=0,apad,atrim=end={sheet.seconds}"])
    ff(
        *(x for t in lines for x in ("-i", f"{called(show, t, voice)}.wav")),
        *(x for _, name in cues for x in ("-i", S.sound(name))),
        "-filter_complex",
        graph,
        f"../{mix}",
        cwd=cut,
    )
    m = loud(where / mix)
    even = "loudnorm=I=-14:TP=-1.5:LRA=11:linear=true:" + ":".join(f"measured_{k}={m[f'input_{v}']}" for k, v in (("I", "i"), ("TP", "tp"), ("LRA", "lra"), ("thresh", "thresh"))) + f":offset={m['target_offset']}"  # fmt: skip
    out = film.with_name(f"{film.stem}_{voice}.mp4")
    tmp = out.with_name(out.stem + ".part.mp4")
    ff("-i", film, "-i", where / mix, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", f"{even},aresample=48000", "-ac", "2", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", tmp)  # fmt: skip
    if not (out.exists() and filecmp.cmp(tmp, out, shallow=False)):  # 똑같으면 보관본을 늘리지 않는다
        M.keep(out)
    tmp.replace(out)
    wide = B.width(show, sheet)
    said = [c for (a, b, k, t), stops in zip(rows, rests, strict=True) for c in B.captions(a, b, t, wide, [a + r / k for r in stops], lambda x: aloud(show, x))]
    out.with_suffix(".srt").write_text(B.numbered(said), "utf-8")
    about = B.description(show, sheet).replace(
        "알려 드립니다\n", f"알려 드립니다\n- {show.episode.voices[voice].notice}\n", 1
    )
    out.with_name(out.stem + "_설명란.txt").write_text(about, "utf-8")
    M.export(show, sheet, out)
    return out, look(film, out, sheet, rows)


LULL = 7.0  # 말이 이만큼(초) 넘게 비면 보는 사람이 소리가 끊긴 줄 안다


def lulls(rows: list[Placed], seconds: float) -> list[tuple[float, float]]:
    """말이 오래 비는 곳(시작, 길이). 처음과 끝도 본다."""
    ends, starts = [0.0, *(r[1] for r in rows)], [*(r[0] for r in rows), seconds]
    return [(round(a, 1), round(b - a, 1)) for a, b in zip(ends, starts, strict=True) if b - a > LULL]


def look(film: Path, out: Path, sheet: B.Sheet, rows: list[Placed]) -> list[tuple[str, str, str]]:
    ok = lambda good: "통과" if good else "확인 필요"  # noqa: E731
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,duration", "-of", "json", str(out)], check=True, capture_output=True, text=True)  # fmt: skip
    kinds = {s["codec_name"]: float(s["duration"]) for s in json.loads(r.stdout)["streams"]}
    level = loud(out)
    over = [a for a, b in zip(rows, rows[1:]) if a[1] > b[0] + 0.001]  # noqa: B905
    fast = max(k for _, _, k, _ in rows)
    return [
        (ok(picture(film) == picture(out)), "그림이 소리 없는 영상과 같음", "그림 흐름의 지문을 견줌"),
        (ok("aac" in kinds and abs(kinds["aac"] - sheet.seconds) < 0.1), "음성의 길이", f"{kinds.get('aac', 0):.1f}초 / 영상 {sheet.seconds:.1f}초"),
        (ok(abs(level["input_i"] + 14) <= 1.5 and level["input_tp"] <= -0.9), "소리 크기", f"{level['input_i']:.1f} LUFS, 가장 큰 곳 {level['input_tp']:.1f} dB"),
        (ok(not over), "문장끼리 겹치지 않음", f"{len(rows)}문장, 겹친 곳 {len(over)}"),
        (ok(not (gaps := lulls(rows, sheet.seconds))), f"{LULL:g}초 넘게 말이 비는 곳", ", ".join(f"{a}초부터 {b}초" for a, b in gaps) or "없음"),
        ("통과", "빠르게 읽은 정도", f"가장 빠른 곳 {fast:g}배"),
    ]  # fmt: skip


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="해설 음성을 영상에 얹습니다.")
    ap.add_argument("episode")
    ap.add_argument("--target", required=True, choices=("all", *M.TARGETS))
    ap.add_argument("--voice", required=True)
    ap.add_argument("--write", action="store_true", help="아직 음성이 없는 문장만 적습니다")
    a = ap.parse_args(argv)
    show = Show(a.episode)
    sheets = [B.sheet(show, t) for t in show.episode.films if a.target in ("all", t)]
    sheets = [sh for sh in sheets if any(s.lines for s in sh.shots)]
    if a.write:
        p = write(show, sheets, a.voice)
        every = {t for sh in sheets for s in sh.shots for _, _, t in s.lines}
        new = len(json.loads(p.read_text("utf-8"))["lines"])
        print(f"새로 만들 문장 {new}개, 있는 음성을 다시 쓰는 문장 {len(every) - new}개: {p}")
        return 0
    good = True
    for sheet in sheets:
        out, rows = build(show, sheet, a.voice)
        print("완성:", out)
        for r in rows:
            print("  ", "  ".join(r))
        good = good and all(r[0] == "통과" for r in rows)
    return 0 if good else 1


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Bad as e:
        sys.exit(str(e))
