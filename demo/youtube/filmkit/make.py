# ruff: noqa: E501 (안내 문구는 한 줄로 둔다)
"""에피소드 설정으로 영상을 만든다. PC를 움직이지 않고 모델도 부르지 않는다.

.venv\\Scripts\\python.exe demo\\youtube\\filmkit\\make.py exaone_hwp --target shorts [--style cavalier] [--preview] [--resume] [--jobs 1]

--preview  세 편의 시안과 쇼츠 10초 샘플만 만든다.
--resume   원본, 설정, 코드, 가림이 그대로인 장면은 다시 만들지 않는다. 만들다 만 조각은 쓰지 않는다.
"""

import argparse
import filecmp
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "exaone")]
import edit as E  # noqa: E402, N812  인코더와 이어 붙이기를 그대로 쓴다
from filmkit3d import render as R  # noqa: E402, N812
from PIL import Image, ImageDraw  # noqa: E402

from filmkit import board as B  # noqa: E402, N812
from filmkit import parts as P  # noqa: E402, N812
from filmkit.pen import Pen, _found  # noqa: E402
from filmkit.settings import TARGETS, Bad, Show  # noqa: E402

CODE = [HERE / f"{n}.py" for n in ("record", "settings", "board", "pen", "parts", "versus", "space")] + [Path(E.__file__)]
SAMPLE = 10  # 쇼츠 샘플의 초


def count(p: Path) -> int:
    """영상에 실제로 들어 있는 프레임 수. 열리지 않으면 0."""
    ask = "ffprobe -v error -select_streams v:0 -show_entries stream=nb_frames -of csv=p=0".split()
    out = subprocess.run([*ask, str(p)], capture_output=True, text=True).stdout.strip().strip(",")
    return int(out) if out.isdigit() else 0


def marks(show: Show, sheet: B.Sheet) -> list[str]:
    """장면마다의 지문. 앞 장면의 끝에서 이어지므로 앞 장면도 들어간다."""
    theme = show.theme
    h = hashlib.sha256(show.material.stamp.encode())
    for p in [*CODE, *(p for p in _found(tuple((f.regular, f.bold) for f in theme.fonts)) if p)]:
        h.update(hashlib.sha256(p.read_bytes()).digest())
    e = show.episode
    same = [theme.model_dump_json(), show.layouts[sheet.target].model_dump_json(), e.project, e.brand, e.model]
    h.update(json.dumps([*same, {k: t.model_dump() for k, t in e.tech.items()}, sheet.film.steps, show.material.mark], ensure_ascii=False).encode())  # fmt: skip
    end, out, before = sheet.shots[-1].end, [], ""
    for s in sheet.shots:
        look = s.spec.model_dump_json(exclude={"say", "chapter"})  # 해설과 챕터는 그림에 나오지 않는다
        mine = repr((s.start, s.frames, end, s.runs, round(s.skipped, 3), s.cells, s.tables)) + look
        if s.component == "Scene3D":  # 3D 를 그리는 코드나 재료가 바뀌면 이름이 달라진다
            mine += R.job(show, sheet.target, s).folder.name
        out.append(hashlib.sha256(h.digest() + before.encode() + mine.encode()).hexdigest()[:16])
        before = mine
    return out


SHOW: Show | None = None


def _open(episode: str, style: str | None, rehearse: bool) -> None:
    global SHOW  # noqa: PLW0603 일꾼 프로세스마다 한 번만 읽는다
    SHOW = Show(episode, style, rehearse)


def piece(job: tuple[B.Sheet, int, Path]) -> tuple[str, float]:
    """장면 하나를 조각 파일로. 다 쓴 뒤에만 제 이름을 갖는다."""
    sheet, n, out = job
    assert SHOW
    began, tmp = time.time(), out.with_name(out.stem + ".part.mp4")
    enc = E.encoder(tmp, SHOW.layouts[sheet.target].size)
    try:
        for im in P.frames(SHOW, sheet, n):
            enc.stdin.write(im.tobytes())
        enc.stdin.close()
        code = enc.wait()
    except BaseException:
        enc.kill()
        raise
    want = sheet.shots[n].frames
    if code or count(tmp) != want:
        raise Bad(f"{sheet.target}.{sheet.shots[n].id}: 조각을 끝까지 만들지 못했습니다({count(tmp)}/{want} 프레임).")
    os.replace(tmp, out)
    return f"{sheet.target} {n + 1:02}/{len(sheet.shots)} {sheet.shots[n].id}", time.time() - began


def rehearse(show: Show, sheets: list[B.Sheet]) -> None:
    """원본을 읽기 전에 모든 장면의 글을 그려 본다. 넘치는 문구를 한꺼번에 알린다."""
    wrong = []
    for sh in sheets:
        for n, s in enumerate(sh.shots):
            try:
                P.still(show, sh, n, s.frames - 1, blank=True)
            except Bad as e:
                wrong.append(str(e))
    if wrong:
        raise Bad("문구를 고쳐 주세요.\n" + "\n".join(wrong))


def names(show: Show, sheet: B.Sheet) -> Path:
    return show.out / f"{show.episode.output}_{sheet.film.suffix}_{show.episode.version}.mp4"


def pieces(show: Show, sheet: B.Sheet, upto: float = 1e9) -> list[Path]:
    where = show.out / "parts" / sheet.target
    where.mkdir(parents=True, exist_ok=True)
    return [
        where / f"{n:02}-{s.id}-{m}.mp4"
        for n, (s, m) in enumerate(zip(sheet.shots, marks(show, sheet), strict=True))
        if s.start < upto * B.FPS
    ]


def build(show: Show, jobs: list[tuple[B.Sheet, int, Path]], workers: int, resume: bool, style: str | None) -> None:
    todo = [j for j in jobs if not (resume and count(j[2]) == j[0].shots[j[1]].frames)]
    if resume:
        print(f"그대로 쓰는 장면 {len(jobs) - len(todo)}개, 새로 만드는 장면 {len(todo)}개", flush=True)
    left, began = sum(j[0].shots[j[1]].frames for j in todo), time.time()
    total = left
    args = (str(show.path), style, show.rehearse)
    if workers == 1:
        _open(*args)
        done: Iterator = map(piece, todo)
        pool = None
    else:
        pool = ProcessPoolExecutor(workers, initializer=_open, initargs=args)
        done = pool.map(piece, todo)
    try:
        for (sheet, n, _), (name, took) in zip(todo, done, strict=True):
            left -= sheet.shots[n].frames
            rate = (total - left) / (time.time() - began)
            print(f"{name}  {took:.0f}초 걸림, 남은 시간 약 {left / rate / 60:.1f}분", flush=True)
    finally:
        if pool:
            pool.shutdown(cancel_futures=True)


def keep(p: Path) -> None:
    """앞서 만든 완성본은 지우지 않고 옮겨 둔다."""
    if p.exists():
        old = p.parent / "archive" / f"{datetime.fromtimestamp(p.stat().st_mtime):%Y%m%d_%H%M%S}_{p.name}"
        old.parent.mkdir(exist_ok=True)
        os.replace(p, old)


def export(show: Show, sheet: B.Sheet, done: Path) -> Path | None:
    """설정에 적은 이름(final)으로 완성본과 자막을 내보낸다. 해설이 있는 영상은 음성을 얹은 것만 내보낸다."""
    if not (name := sheet.film.final):
        return None
    out = show.out / "final" / f"{name}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    for a, b in ((done, out), (done.with_suffix(".srt"), out.with_suffix(".srt"))):
        if a.exists() and not (b.exists() and filecmp.cmp(a, b, shallow=False)):
            keep(b)
            shutil.copyfile(a, b)
    return out


def write(show: Show, sheet: B.Sheet) -> None:
    """자막, 대본, 타임라인, 설명란, 편집표. 모두 같은 표에서 나온다."""
    base, starts = names(show, sheet).with_suffix(""), {k: r.start for k, r in show.material.takes.items()}
    title = f"{show.episode.name} {sheet.film.suffix}"
    for tail, text in {
        ".srt": B.srt(sheet), "_내레이션.md": B.script(sheet, title), "_타임라인.md": B.timeline(sheet, title, starts),
        "_설명란.txt": B.description(show, sheet), "_편집표.json": B.save(sheet, starts),
    }.items():  # fmt: skip
        if text.strip():
            base.with_name(base.name + tail).write_text(text, "utf-8")


def best(s: B.Shot) -> int:
    """장면을 대표하는 프레임. 하는 일이 거의 끝난 때, 글 장면은 다 나타난 때."""
    acts = [r for r in s.runs if r.kind != "hold"]
    n = sum(r.frames for r in acts) if acts and acts[-1].kind == "act" else s.frames
    return min(s.frames - 1, max(0, n - 4))


def pictures(show: Show, sheet: B.Sheet) -> None:
    """완성된 영상에서 뽑은 대표 프레임."""
    movie, where = names(show, sheet), show.out / "frames" / sheet.target
    where.mkdir(parents=True, exist_ok=True)
    for n, s in enumerate(sheet.shots):
        at = (s.start + best(s)) / B.FPS
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{at:.3f}", "-i", str(movie), "-frames:v", "1", "-q:v", "2", str(where / f"{n + 1:02}_{s.id}.jpg")], check=True)  # fmt: skip


def finish(show: Show, sheet: B.Sheet, files: list[Path]) -> Path:
    out = names(show, sheet)
    tmp = out.with_name(out.stem + ".part.mp4")
    E.join(files, tmp)
    want = sheet.shots[-1].end
    if count(tmp) != want:
        raise Bad(f"{out.name}: 이어 붙인 영상의 프레임이 모자랍니다({count(tmp)}/{want}).")
    if not (out.exists() and filecmp.cmp(tmp, out, shallow=False)):  # 똑같으면 보관본을 늘리지 않는다
        keep(out)
    os.replace(tmp, out)
    write(show, sheet)
    pictures(show, sheet)
    for p in files[0].parent.glob("*.mp4"):  # 설정이 바뀌어 더 쓰이지 않는 조각
        if p not in files:
            p.unlink()
    if not any(s.lines for s in sheet.shots):
        export(show, sheet, out)
    return out


def covered(show: Show) -> None:
    """가림이 정말 되었는지 원본의 모든 프레임에서 본다. 원본과 가림 코드가 그대로면 앞서 본 결과를 쓴다."""
    f = show.out / "가림_확인.json"
    d = json.loads(f.read_text("utf-8")) if f.exists() else {}
    if d.get("stamp") != show.material.seal:
        print("가림을 원본의 모든 프레임에서 확인하는 중입니다.", flush=True)
        d = {"stamp": show.material.seal, "lines": show.material.check()}
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(d, ensure_ascii=False, indent=1), "utf-8")
    for line in d["lines"]:
        print("가림:", line, flush=True)


# ── 시안 ─────────────────────────────────────────────────────


def guide(im: Image.Image, show: Show) -> Image.Image:
    """휴대전화에서 보이는 크기로 줄이고 유튜브의 자막, 단추, 채널 이름이 가리는 자리를 겹친다. 확인용이다.

    유튜브 자막은 맨 위에 나온다. 2026-12-29에 모바일 웹의 재생 화면에서 재니 두 줄일 때 위 125픽셀까지 왔다.
    """
    small = im.resize((360, 640), Image.Resampling.LANCZOS).convert("RGBA")
    over = Image.new("RGBA", small.size)
    d, f = ImageDraw.Draw(over), Pen(show.theme, show.layouts["shorts"]).font(12, 500)
    d.rectangle((0, 500, 360, 640), fill=(255, 0, 80, 60))
    d.rectangle((302, 250, 360, 500), fill=(255, 0, 80, 60))
    d.rectangle((0, 0, 360, 42), fill=(255, 0, 80, 60))
    d.text((180, 21), "유튜브 자막이 놓이는 자리입니다", font=f, fill="white", anchor="mm")
    for i, name in enumerate(("좋아요", "싫어요", "댓글", "공유")):
        d.ellipse((316, 262 + i * 58, 346, 292 + i * 58), fill=(255, 255, 255, 150))
        d.text((331, 300 + i * 58), name, font=f, fill="white", anchor="mm")
    d.ellipse((12, 540, 40, 568), fill=(255, 255, 255, 150))
    d.text((48, 554), "@채널 이름  구독", font=f, fill="white", anchor="lm")
    d.text((12, 588), "영상 제목이 놓이는 자리입니다", font=f, fill="white", anchor="lm")
    return Image.alpha_composite(small, over).convert("RGB")


def contact(show: Show, pics: list[tuple[str, Image.Image]], cols: int, wide: int) -> Image.Image:
    """그림들을 한 장에 모은다."""
    high = round(wide * pics[0][1].height / pics[0][1].width)
    lines = -(-len(pics) // cols)
    out = Image.new("RGB", (cols * (wide + 12) + 12, lines * (high + 40) + 12), "#22262f")
    d, f = ImageDraw.Draw(out), E.font(20, 500)
    for i, (name, im) in enumerate(pics):
        x, y = 12 + i % cols * (wide + 12), 12 + i // cols * (high + 40)
        out.paste(im.resize((wide, high), Image.Resampling.LANCZOS), (x, y))
        d.text((x + 4, y + high + 16), name, font=f, fill="#dfe4ee", anchor="lm")
    return out


def preview(show: Show, sheets: list[B.Sheet], workers: int, style: str | None) -> None:
    where = show.out / "preview"
    where.mkdir(parents=True, exist_ok=True)
    for sh in sheets:
        tall = show.layouts[sh.target].tall
        pics = [(f"{n + 1:02} {s.id}", P.still(show, sh, n, best(s))) for n, s in enumerate(sh.shots)]
        for name, im in pics:
            im.save(where / f"{sh.target}_{name.replace(' ', '_')}.png")
        contact(show, pics, 7 if tall else 4, 300 if tall else 620).save(where / f"{sh.target}_시안.jpg", quality=90)
        if tall:
            small = [(name, guide(im, show)) for name, im in pics]
            contact(show, small, 7, 360).save(where / f"{sh.target}_휴대전화_가이드.jpg", quality=92)
        print(f"{sh.target} 시안 {len(pics)}장", flush=True)
    if sh := next((s for s in sheets if show.layouts[s.target].tall), None):
        files = pieces(show, sh, SAMPLE)
        build(show, [(sh, n, p) for n, p in enumerate(files)], workers, True, style)
        whole, cut = where / "이어붙임.mp4", where / f"{show.episode.output}_{sh.film.suffix}_샘플{SAMPLE}초.mp4"
        (where / "parts").mkdir(exist_ok=True)  # 이어 붙이는 도구가 목록 파일을 여기에 적는다
        E.join(files, whole)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(whole), "-t", str(SAMPLE), "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(cut)], check=True)  # fmt: skip
        whole.unlink()
        print("샘플:", cut)
    print("시안 폴더:", where)


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(description="에피소드 설정으로 영상을 만듭니다.")
    ap.add_argument("episode")
    ap.add_argument("--style")
    ap.add_argument("--target", default="all", choices=("all", *TARGETS))
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--rehearse", action="store_true", help="녹화 대신 도형으로 그린 가상 자료로 자리와 문구를 본다")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--jobs", type=int, default=1, choices=range(1, 5))
    a = ap.parse_args(argv)
    show = Show(a.episode, a.style, a.rehearse)
    wanted = [t for t in TARGETS if t in show.episode.films] if a.target == "all" else [a.target]
    print(f"{show.episode.name}: 편집표를 만드는 중입니다.", flush=True)
    sheets = [B.sheet(show, t) for t in wanted]
    for sh in sheets:
        print(f"  {sh.target}: {sh.seconds:.1f}초, 장면 {len(sh.shots)}개")
    rehearse(show, sheets)
    if a.preview:
        preview(show, sheets, a.jobs, a.style)
        return
    covered(show)
    R.ready(show, sheets)
    todo = {sh.target: pieces(show, sh) for sh in sheets}
    build(show, [(sh, n, p) for sh in sheets for n, p in enumerate(todo[sh.target])], a.jobs, a.resume, a.style)
    for sh in sheets:
        print("완성:", finish(show, sh, todo[sh.target]), flush=True)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Bad as e:
        sys.exit(str(e))
