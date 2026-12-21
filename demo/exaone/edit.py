# ruff: noqa: E501 (화면 문구와 ffmpeg 옵션은 한 줄로 둔다)
"""녹화한 원본과 실행 기록으로 시연 영상을 만든다. 사용법: .venv\\Scripts\\python.exe demo\\exaone\\edit.py [demo|shorts|raw]

화면에 적히는 시각, 호출 수, 비용, 자막은 모두 logs/ 의 실행 기록에서 읽는다. 손으로 적은 측정값은 없다.
행동이 일어나는 순간은 실제 속도로, 모델이 생각하거나 서버를 기다리는 동안은 배속으로 보여 주고 배속을 표시한다.
"""

import json
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
RAW, LOGS = HERE / "raw", HERE / "logs"
FPS = 30
SRC = (1024, 768)
FONT = r"C:\Windows\Fonts\NotoSansKR-VF.ttf"  # SIL OFL. 영상에 써도 된다
INK, DEEP, DESK, PAPER, SOFT, SEAL, JADE = "#15302d", "#0a2421", "#dbe7e2", "#ffffff", "#a9c2ba", "#b3261e", "#0e5e57"
TITLES = {
    "A": "한국어 문서 작성",
    "B": "계산기 조작",
    "C": "기존 문서 수정",
    "D": "파일 확인",
    "E": "오류 복구",
}
LOOKS = {
    f"desktop_{x}"
    for x in ("list_applications", "get_active_window", "get_ui_tree", "find_element", "read_text", "refresh_state")
}
THINK = "K-EXAONE이 화면을 글로 읽고\n다음 행동을 정하는 중"
LAST = "작업이 끝나 데스크톱이 꺼짐, 마지막 화면"
BUSY = "K-EXAONE 서버가 붐벼 기다리는 중"
MODEL, BADGES = "K-EXAONE", ("Computer Use", "Accessibility Mode")
EMPTY = "가상 데스크톱은 첫 행동 때 켜집니다"
HEAD = "K-EXAONE이 가상 PC의\n프로그램을 스스로 다룹니다"
SUB = "화면 그림 대신 접근성 정보를 글로 읽습니다.\n조작 순서는 미리 정해 주지 않았습니다."


def ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


@lru_cache
def font(size: int, weight: int = 400) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(FONT, size)
    f.set_variation_by_axes([weight])
    return f


def fit(text: str, f: ImageFont.FreeTypeFont, width: int) -> str:
    text = " ".join(text.split())
    if f.getlength(text) <= width:
        return text
    while text and f.getlength(text + "…") > width:
        text = text[:-1]
    return text + "…"


def wrap(text: str, f: ImageFont.FreeTypeFont, width: int) -> list[str]:
    """어절 단위로 줄을 나눈다. 한 어절이 너무 길 때만 글자에서 자른다."""
    out = []
    for para in text.split("\n"):
        line = ""
        for word in para.split(" "):
            if line and f.getlength(f"{line} {word}") > width:
                out.append(line)
                line = word
            else:
                line = f"{line} {word}" if line else word
            while f.getlength(line) > width:
                n = next(i for i in range(len(line), 0, -1) if f.getlength(line[:i]) <= width)
                out.append(line[:n])
                line = line[n:]
        out.append(line)
    return out


class Take:
    def __init__(self, stem: str) -> None:
        o = json.loads((LOGS / f"{stem}.json").read_text("utf-8"))
        self.stem, self.key, self.log = stem, o["scenario"], o
        self.goal: str = o["goal"]
        self.start: float = o["desktop_start"]
        self.asked: float = o["asked_at"]
        self.end = ts(o["finished_at"])
        self.ui = [(t, RAW / f"{stem}_assistant" / n) for t, n in o["assistant_frames"]]
        self.events = [(ts(e["created_at"]), e["type"], e["payload"]) for e in o["events"]]
        self.calls = [(ts(c["created_at"]), c["status"], c["actual_micro"] or 0) for c in o["calls"]]
        # 마지막 답을 받은 순간까지는 데스크톱이 켜져 있다. 그 뒤에는 이 화면을 '마지막 화면'으로 보여 준다.
        self.last_live = max(ts(c["updated_at"]) for c in o["calls"])
        self.trouble = o["trouble"]["at"] if o["trouble"] else None
        self.clicks = o["user_clicks"]

    def ui_at(self, t: float) -> Path:
        got = self.ui[0][1]
        for at, p in self.ui:
            if at > t:
                break
            got = p
        return got

    def stats(self, t: float) -> tuple[str, str, str]:
        s = max(0, int(min(t, self.end) - self.asked))
        n = [c for c in self.calls if c[0] <= t]
        cost = sum(c[2] for c in n) / 1_000_000
        return f"{s // 60}:{s % 60:02}", f"{len(n)}번", f"${cost:g}"

    def caption(self, t: float) -> tuple[str, str]:
        """(종류, 글). 행동은 2.4초 동안 보여 주고 그 뒤에는 기다리는 까닭을 보여 준다."""
        if t < self.asked:
            return "wait", "사용자가 할 일을 적어 맡깁니다"
        if self.trouble and 0 <= t - self.trouble < 4:
            return "trouble", "시험을 위해 글을 쓰는 도중에\n편집기를 일부러 강제 종료함"
        if t >= self.end:
            return "done", "작업을 마쳤습니다" if self.log["status"] == "COMPLETED" else "작업을 끝내지 못했습니다"
        for c in self.clicks:
            if 0 <= t - c["at"] < 1.6:
                return "ask", f"사용자가 승인했습니다: {c['target']}"
        kind, text = "wait", THINK
        for at, ty, p in self.events:
            if at > t:
                break
            if ty == "action":
                kind, text, hold = "act", p.get("text") or "", at
            elif ty in ("action_failed", "blocked"):
                kind, text, hold = "miss", p.get("text") or p.get("reason") or "", at
            elif ty == "approval_requested":
                kind, text, hold = "ask", "덮어쓰기 전에 사용자에게 승인을 구합니다", t
            elif ty == "verified":
                kind, text, hold = "act", "저장된 파일과 마지막 창을 앱이 다시 확인함", at
            elif ty == "status" and p.get("code") == "BUSY":
                kind, text, hold = "wait", BUSY, t
            elif ty == "model_call" and (kind == "wait" or t - hold > 2.4):
                kind, text = "wait", THINK
        return (kind, text) if kind in ("wait", "ask") or t - hold <= 2.4 else ("wait", THINK)

    def plan(self, fast: int, lead: float = 4.5, tail: float = 3.0) -> list[tuple[float, float, int]]:
        """(시작, 끝, 배속). 행동과 사고, 승인 앞뒤는 실제 속도로 두고 나머지 기다림만 배속으로 줄인다."""
        slow = [(self.asked - lead, self.asked + 0.8)]
        for at, ty, p in self.events:
            if ty == "action" and p.get("tool") in LOOKS:
                slow.append((at - 0.1, at + 0.9))  # 화면을 읽기만 하는 행동은 보이는 것이 없어 짧게
            elif ty in ("action", "blocked"):
                slow.append((at - 0.3, at + 1.7))
            elif ty == "approval_requested":
                slow.append((at - 0.2, at + 2.0))
        slow += [(c["at"] - 0.8, c["at"] + 1.4) for c in self.clicks]
        if self.trouble:
            slow.append((self.trouble - 0.6, self.trouble + 3.6))
        slow.append((self.end - 0.6, self.end + tail))
        merged: list[list[float]] = []
        for a, b in sorted(slow):
            if merged and a <= merged[-1][1] + 0.7:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        out = []
        for i, (a, b) in enumerate(merged):
            if i:
                out.append((merged[i - 1][1], a, fast))
            out.append((a, b, 1))
        return out


class Desktop:
    """원본 영상을 앞에서부터 읽어 원하는 시각의 화면을 준다. 시각은 앞으로만 간다."""

    def __init__(self, take: Take, size: tuple[int, int]) -> None:
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(RAW / f"{take.stem}_desktop.mkv"),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ]
        self.p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
        self.take, self.size, self.n, self.raw, self.img = take, size, -1, b"", None

    def at(self, t: float) -> Image.Image | None:
        want = int((min(t, self.take.last_live) - self.take.start) * FPS)
        if want < 0:
            return None
        before = self.raw
        while self.n < want:
            buf = self.p.stdout.read(SRC[0] * SRC[1] * 3)
            if len(buf) < SRC[0] * SRC[1] * 3:
                break
            self.n, self.raw = self.n + 1, buf
        if self.raw and (self.img is None or self.raw != before):
            self.img = Image.frombuffer("RGB", SRC, self.raw).resize(self.size, Image.Resampling.LANCZOS)
        return self.img


def encoder(out: Path, size: tuple[int, int]) -> subprocess.Popen:
    out.parent.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{size[0]}x{size[1]}",
            "-r",
            str(FPS),
            "-i",
            "-",
        ]
        + "-vf scale=out_color_matrix=bt709:out_range=tv,format=yuv420p -c:v libx264 -preset medium -crf 16 -g 60".split()
        + "-colorspace bt709 -color_primaries bt709 -color_trc bt709 -movflags +faststart".split()
        + [str(out)],
        stdin=subprocess.PIPE,
    )


def pill(d: ImageDraw.ImageDraw, right: int, y: int, text: str, f: ImageFont.FreeTypeFont, bg: str, fg: str) -> None:
    w = int(f.getlength(text)) + 32
    h = f.size + 20
    d.rounded_rectangle((right - w, y, right, y + h), 8, fill=bg)
    d.text((right - w / 2, y + h / 2), text, font=f, fill=fg, anchor="mm")


COLORS = {"act": PAPER, "miss": "#f3c9a5", "wait": SOFT, "ask": "#f3c9a5", "trouble": PAPER, "done": PAPER}


# ── 가로 시연 영상 ─────────────────────────────────────────────

WIDE = (1920, 1080)
DT = (24, 84, 1200, 900)  # 가상 데스크톱 자리 (x, y, w, h). 4:3 그대로 키운다
UI = (1248, 84, 648, 900)


def request_card(take: Take, size: tuple[int, int], big: int) -> Image.Image:
    im = Image.new("RGB", size, DESK)
    d = ImageDraw.Draw(im)
    x, w = 72, size[0] - 144
    lines = wrap(take.goal, font(big, 500), w)
    y = (size[1] - len(lines) * int(big * 1.6) - 200) // 2
    d.text((x, y), f"시나리오 {take.key}", font=font(34, 500), fill=JADE)
    d.text((x, y + 50), TITLES[take.key], font=font(56, 700), fill=INK)
    for i, s in enumerate(lines):
        d.text((x, y + 170 + i * int(big * 1.6)), s, font=font(big, 500), fill=INK)
    return im


def result_card(take: Take, size: tuple[int, int], body: int) -> Image.Image:
    """저장된 파일의 내용을 그대로 옮긴다. 파일이 없는 작업은 K-EXAONE의 답을 옮긴다."""
    im = Image.new("RGB", size, PAPER)
    d = ImageDraw.Draw(im)
    files = [f for f in take.log["files"] if "made_by" not in (f["meta"] or "")]
    x, w = 60, size[0] - 120
    if files:
        f = files[0]
        head, sub = f["name"], f"실제로 저장된 파일, {f['size']:,}바이트"
        text = (LOGS / "results" / f"{take.stem}_{f['name']}").read_text("utf-8")
    else:
        head, sub = "K-EXAONE의 답", "비서 화면에 나온 글을 그대로 옮김"
        text = (take.log["result"] or {}).get("text", "").replace("**", "").replace("`", "")
    d.text((x, 44), fit(head, font(44, 700), w), font=font(44, 700), fill=JADE)
    d.text((x, 108), sub, font=font(24), fill="#4a605c")
    d.line((x, 156, x + w, 156), fill="#c9d7d2", width=2)
    step = int(body * 1.55)
    room = (size[1] - 190 - 30) // step
    lines = wrap(text.strip(), font(body), w)
    if len(lines) > room:
        lines = [*lines[: room - 1], "(아래 줄은 생략)"]
    for i, s in enumerate(lines):
        d.text((x, 184 + i * step), s, font=font(body), fill=INK)
    return im


def wide_scene(job: tuple[str, int]) -> Path:
    stem, fast = job
    take = Take(stem)
    out = HERE / "edited" / "parts" / f"{stem}.mp4"
    enc, desk = encoder(out, WIDE), Desktop(take, DT[2:])
    card, result = request_card(take, DT[2:], 44), result_card(take, DT[2:], 25)
    key, buf = None, b""
    ui_img: dict[Path, Image.Image] = {}

    def put(t: float, speed: int, left: Image.Image, note: str) -> None:
        nonlocal key, buf
        p = take.ui_at(t)
        kind, text = take.caption(t)
        now = (id(left), p, kind, text, take.stats(t), speed, note)
        if now != key:
            key = now
            if p not in ui_img:
                ui_img.clear()
                ui_img[p] = Image.open(p).convert("RGB").resize(UI[2:])
            im = Image.new("RGB", WIDE, DEEP)
            im.paste(left, DT[:2])
            im.paste(ui_img[p], UI[:2])
            d = ImageDraw.Draw(im)
            d.text((24, 42), "CAVLET", font=font(38, 800), fill=PAPER, anchor="lm")
            x = 24 + font(38, 800).getlength("CAVLET") + 36
            for s in (MODEL, *BADGES):
                d.text((x, 43), s, font=font(26, 500), fill=SOFT, anchor="lm")
                x += font(26, 500).getlength(s) + 32
            if speed:
                pill(
                    d,
                    1896,
                    21,
                    "실제 속도" if speed == 1 else f"{speed}배속",
                    font(24, 700),
                    DESK if speed == 1 else "#f3eb72",
                    INK,
                )
            if note:
                pill(d, DT[0] + DT[2] - 16, DT[1] + 16, note, font(24, 500), INK, PAPER)
            if kind == "trouble":
                d.rectangle((0, 984, 1920, 1080), fill=SEAL)
                d.text(
                    (24, 1058),
                    "K-EXAONE에는 알리지 않았고, 다음 행동은 K-EXAONE이 정합니다",
                    font=font(24),
                    fill=PAPER,
                    anchor="lm",
                )
            d.text(
                (24, 1032 if kind != "trouble" else 1016),
                fit(text, font(34, 700 if kind != "wait" else 400), 1200),
                font=font(34, 700 if kind != "wait" else 400),
                fill=COLORS[kind],
                anchor="lm",
            )
            x = 1896
            for label, v in zip(("API 비용", "모델 호출", "요청 뒤"), reversed(take.stats(t)), strict=True):
                d.text((x, 1032), v, font=font(32, 700), fill=PAPER, anchor="rm")
                x -= font(32, 700).getlength(v) + 10
                d.text((x, 1033), label, font=font(24), fill=PAPER if kind == "trouble" else SOFT, anchor="rm")
                x -= font(24).getlength(label) + 34
            buf = im.tobytes()
        enc.stdin.write(buf)

    lead = min(5.5, take.asked - take.ui[0][0])
    for t0, t1, speed in take.plan(fast, lead=lead, tail=1.6):
        for i in range(max(1, round((t1 - t0) * FPS / speed))):
            t = t0 + i * speed / FPS
            img = desk.at(t)
            note = LAST if t >= take.end else ""
            put(t, speed, img if img is not None else card, note)
    for _ in range(int(3.4 * FPS)):
        put(take.ui[-1][0], 0, result, "")
    desk.p.kill()
    enc.stdin.close()
    enc.wait()
    return out


def still(im: Image.Image, seconds: float, out: Path) -> Path:
    enc = encoder(out, im.size)
    for _ in range(int(seconds * FPS)):
        enc.stdin.write(im.tobytes())
    enc.stdin.close()
    enc.wait()
    return out


NOTICE = (
    "걸린 시간에는 서버를 기다린 시간이 들어 있습니다.\n"
    "모델 호출에는 서버가 붐벼 거절된 호출이 들어 있습니다.\n"
    "개인이 만든 비상업 시연이며 LG AI연구원의 공식 영상이 아닙니다.\n"
    "문서와 답은 K-EXAONE이 쓴 글입니다.\n"
    "요청 입력과 승인 단추는 시연 스크립트가 사용자 대신 눌렀습니다."
)


def table(takes: list[Take]) -> list[tuple[str, str, str, str, str]]:
    word = {"COMPLETED": "완료"}
    return [
        (f"{t.key}  {TITLES[t.key]}", *t.stats(t.end + 1), word.get(t.log["status"], "실패"))
        for t in sorted(takes, key=lambda t: t.key)
    ]


def intro(size: tuple[int, int]) -> Image.Image:
    im = Image.new("RGB", size, DEEP)
    d = ImageDraw.Draw(im)
    x = 160 if size == WIDE else 72
    y = 300 if size == WIDE else 560
    d.text((x, y), "CAVLET", font=font(64, 800), fill=SOFT)
    d.multiline_text((x, y + 110), HEAD, font=font(88 if size == WIDE else 72, 800), fill=PAPER, spacing=24)
    lines = wrap(SUB, font(38), size[0] - 2 * x)
    for i, s in enumerate(lines):
        d.text((x, y + 400 + i * 60), s, font=font(38), fill=SOFT)
    return im


def outro(size: tuple[int, int], takes: list[Take]) -> Image.Image:
    im = Image.new("RGB", size, DEEP)
    d = ImageDraw.Draw(im)
    wide = size == WIDE
    x, y = (160, 130) if wide else (72, 330)
    d.text((x, y), "측정한 결과", font=font(60, 800), fill=PAPER)
    cols = (0, 800, 1060, 1320, 1600) if wide else (0, 470, 640, 790, 936)
    body = 38 if wide else 32
    for c, s in zip(cols, ("시나리오", "걸린 시간", "모델 호출", "API 비용", "결과"), strict=True):
        d.text((x + c, y + 130), s, font=font(28 if wide else 24), fill=SOFT, anchor="la" if c == 0 else "ra")
    for i, row in enumerate(table(takes)):
        yy = y + 200 + i * 84
        d.line((x, yy - 16, x + cols[-1], yy - 16), fill="#2f5650", width=2)
        for c, s in zip(cols, row, strict=True):
            d.text((x + c, yy), s, font=font(body, 500), fill=PAPER, anchor="la" if c == 0 else "ra")
    yy = y + 200 + len(takes) * 84 + 30
    for s in wrap(NOTICE, font(28), size[0] - 2 * x):
        d.text((x, yy), s, font=font(28), fill=SOFT)
        yy += 46
    return im


def join(parts: list[Path], out: Path) -> None:
    lst = out.parent / "parts" / f"{out.stem}.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), "utf-8")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(lst),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(out),
        ],
        check=True,
    )


# ── 세로 쇼츠 ──────────────────────────────────────────────────

TALL = (1080, 1920)
TOP = 520  # 데스크톱 윗변. 1024x768 을 1080x810 으로 자르지 않고 넣는다


def tall_scene(job: tuple[str, int, list[tuple[float, float, int]]]) -> Path:
    stem, _, cuts = job
    take = Take(stem)
    out = HERE / "shorts" / "parts" / f"{stem}.mp4"
    enc, desk = encoder(out, TALL), Desktop(take, (1080, 810))
    result = result_card(take, (1080, 810), 36)
    key, buf = None, b""
    empty = Image.new("RGB", (1080, 810), DESK)
    ImageDraw.Draw(empty).text(
        (540, 405), EMPTY, font=font(40, 500), fill=INK, anchor="mm"
    )
    end = cuts[-1][1]
    for t0, t1, speed in [*cuts, (end, end + 2.2, 0)]:  # 마지막은 결과를 보여 주는 정지 장면
        for i in range(max(1, round((t1 - t0) * FPS / (speed or 1)))):
            t = t0 + i * (speed or 1) / FPS
            left = result if not speed else desk.at(t) or empty
            kind, text = take.caption(t)
            now = (id(left), kind, text, take.stats(t), speed, t >= take.end)
            if now != key:
                key = now
                im = Image.new("RGB", TALL, DEEP)
                im.paste(left, (0, TOP))
                d = ImageDraw.Draw(im)
                d.text((48, 132), "CAVLET", font=font(52, 800), fill=PAPER, anchor="lm")
                d.text(
                    (48, 196), "  ".join((MODEL, *BADGES)), font=font(30, 500), fill=SOFT, anchor="lm"
                )
                if speed:
                    pill(
                        d,
                        1032,
                        106,
                        "실제 속도" if speed == 1 else f"{speed}배속",
                        font(30, 700),
                        DESK if speed == 1 else "#f3eb72",
                        INK,
                    )
                if speed and t >= take.end:
                    pill(d, 1064, TOP + 16, LAST, font(28, 500), INK, PAPER)
                lines = wrap(take.goal, font(42, 700), 984)
                for j, s in enumerate(lines):
                    d.text((48, 490 - (len(lines) - j) * 60), s, font=font(42, 700), fill=PAPER)
                if kind == "trouble":
                    d.rectangle((0, TOP + 810, 1080, TOP + 1010), fill=SEAL)
                f = font(46, 700 if kind != "wait" else 400)
                lines = wrap(text, f, 984)
                if len(lines) > 2:
                    lines = [lines[0], fit(" ".join(lines[1:]), f, 984)]
                for j, s in enumerate(lines):
                    d.text((48, TOP + 850 + j * 66), s, font=f, fill=COLORS[kind])
                for c, label, v in zip(
                    (48, 420, 760), ("요청 뒤", "모델 호출", "API 비용"), take.stats(t), strict=True
                ):
                    d.text((c, TOP + 1040), label, font=font(30), fill=SOFT)
                    d.text((c, TOP + 1080), v, font=font(52, 700), fill=PAPER)
                buf = im.tobytes()
            enc.stdin.write(buf)
    desk.p.kill()
    enc.stdin.close()
    enc.wait()
    return out


# ── 원본을 재생하기 쉬운 MP4 로 ────────────────────────────────


def playable(stem: str) -> None:
    """편집 없이 형식만 바꾼다. 실제 속도이고 기다린 시간도 그대로다."""
    enc = "-c:v libx264 -preset medium -crf 14 -pix_fmt yuv420p -movflags +faststart".split()
    src = RAW / f"{stem}_desktop.mkv"
    if src.exists():
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), *enc, str(src.with_suffix(".mp4"))], check=True)
    frames = json.loads((LOGS / f"{stem}.json").read_text("utf-8"))["assistant_frames"]
    lst = RAW / f"{stem}_assistant" / "list.txt"
    with open(lst, "w", encoding="utf-8") as f:
        for (t, n), (t2, _) in zip(frames, [*frames[1:], (frames[-1][0] + 1, "")], strict=True):
            f.write(f"file '{n}'\nduration {max(0.001, t2 - t):.4f}\n")
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-f",
        "concat",
        "-i",
        str(lst),
        "-r",
        "30",
        *enc,
        str(RAW / f"{stem}_assistant.mp4"),
    ]
    subprocess.run(cmd, check=True)


def main(what: str) -> None:
    pick = json.loads((HERE / "cuts.json").read_text("utf-8"))
    with ProcessPoolExecutor(4) as pool:
        if what == "raw":
            list(pool.map(playable, [p.stem for p in sorted(LOGS.glob("?_take*.json"))]))
        elif what == "demo":
            takes = [Take(s) for s, _ in pick["demo"]]
            parts = list(pool.map(wide_scene, [tuple(j) for j in pick["demo"]]))
            a = still(intro(WIDE), 5, HERE / "edited/parts/intro.mp4")
            z = still(outro(WIDE, takes), 8, HERE / "edited/parts/outro.mp4")
            join([a, *parts, z], HERE / "edited/CAVLET_EXAONE_Demo.mp4")
        else:
            takes = [Take(s) for s, _ in pick["demo"]]
            jobs = []
            for stem, fast in pick["shorts"]:
                jobs.append((stem, fast, list(shorts_cuts(Take(stem), fast))))
            parts = list(pool.map(tall_scene, jobs))
            a = still(intro(TALL), 2.5, HERE / "shorts/parts/intro.mp4")
            z = still(outro(TALL, takes), 5, HERE / "shorts/parts/outro.mp4")
            join([a, *parts, z], HERE / "shorts/CAVLET_EXAONE_Shorts.mp4")


def shorts_cuts(take: Take, fast: int) -> Iterator[tuple[float, float, int]]:
    yield from take.plan(fast, lead=0.6, tail=1.6)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "demo")
