# ruff: noqa: E501 (안내 문구는 한 줄로 둔다)
"""3D 장면을 Blender 로 그려 프레임으로 둔다. 한 번 그린 것은 다시 그리지 않고, 끊기면 그다음 프레임부터 잇는다.

.venv\\Scripts\\python.exe demo\\youtube\\filmkit3d\\render.py excel_ai_battle [--target demo] [--scene models] [--draft] [--still]

--draft  크기를 절반으로, 표본을 적게 해서 움직임만 빠르게 본다.
--still  장면마다 대표 프레임 하나씩만 그려 stills 폴더에 모은다.
--thumbs 설정의 thumbs 를 3840×2160 으로 그린다. 문구가 없는 것, 있는 것, 유튜브에 올릴 크기를 함께 만든다.
Blender 는 .tools\\blender 에 풀어 둔 것, CAVLET_BLENDER 에 적은 것, PATH 에 있는 것의 차례로 찾는다.
"""

import argparse
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [p for p in (str(HERE.parent),) if p not in sys.path]
from filmkit.board import FPS, Sheet, Shot  # noqa: E402
from filmkit.settings import Bad, Show, fill  # noqa: E402
from PIL import Image  # noqa: E402

INSIDE = HERE / "blender"
SAMPLES = 16  # 32 와 눈으로 구별되지 않고 시간은 거의 절반이다
SCREEN = (1600, 955)  # 물체의 화면에 넣는 녹화의 크기
FONT = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "seguibl.ttf"  # 입체 글자. 로고에만 쓴다


def blender() -> Path:
    found = sorted((ROOT / ".tools/blender").glob("*/blender.exe"))
    for p in (os.environ.get("CAVLET_BLENDER"), *reversed(found), shutil.which("blender")):
        if p and Path(p).exists():
            return Path(p)
    raise Bad("Blender 를 찾지 못했습니다. docs/FILMKIT_RENDER_GUIDE.md 의 '준비'를 봐 주세요.")


def code(scene: str) -> bytes:
    """이 장면을 그리는 코드의 지문. 다른 장면의 코드를 고쳐도 이 장면은 다시 그리지 않는다."""
    h = hashlib.sha256()
    names = ["materials", "objects", "cameras", "stage"] + (["charts"] if scene == "bars" else [])
    for p in (INSIDE / f"{n}.py" for n in names):
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    text = (INSIDE / "scenes.py").read_text("utf-8")
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef | ast.ClassDef) and node.name in ("Kit", "stage", scene):
            h.update((ast.get_source_segment(text, node) or "").encode())
    return h.digest()


@dataclass
class Job:
    """3D 장면 하나의 일감."""

    shot: Shot
    folder: Path  # 프레임이 쌓이는 곳. 이름에 지문이 들어 있다
    body: dict[str, Any]
    screens: Callable[[Path], list[str]] | None  # 화면에 넣을 녹화를 꺼낸다

    def have(self, n: int) -> bool:
        return (self.folder / f"{n:05}.png").exists()

    def path(self, n: int) -> Path:
        return self.folder / f"{n:05}.png"


def _screens(show: Show, shot: Shot) -> Callable[[Path], list[str]]:
    def take(where: Path) -> list[str]:
        """가린 뒤의 녹화를 프레임마다 그림으로. 다 꺼낸 뒤에만 제 이름을 갖는다."""
        run = shot.runs[0]
        names = [f"{n:05}.jpg" for n in range(shot.frames)]
        if not where.exists():
            half = where.with_name(where.name + ".half")
            shutil.rmtree(half, ignore_errors=True)
            half.mkdir(parents=True)
            rec = show.material.takes[run.take]
            src, last = rec.open(run.a), None
            try:
                for n, name in enumerate(names):
                    im = src.at(run.at(n))
                    last = im.convert("RGB").resize(SCREEN) if im else last
                    if last is None:
                        raise Bad(f"{shot.id}: 화면에 넣을 녹화를 읽지 못했습니다.")
                    last.save(half / name, quality=94)
            finally:
                src.close()
            half.replace(where)
        return [str(where / n) for n in names]

    return take


def room(show: Show, target: str, shot: Shot) -> tuple[int, int, int, int]:
    """장면의 글과 겹치지 않는 자리. 물체는 모두 이 안에 들어온다."""
    look = show.layouts[target]
    (x0, _, x1, _), (_, ty, _, th), (_, ny, _, nh) = look.safe, look.title.box, look.note.box
    if look.tall:
        return x0, ty + th + 40, x1, ny - 30 if shot.spec.note or shot.spec.small else ny + nh - 10
    top = -(-(look.brand.at[1] + look.brand.size + 44) // 20) * 20  # 본편과 포트폴리오가 같은 그림을 쓰도록 눈금에 맞춘다
    return x0, top, x1, ty - 30


def clear(box: tuple[int, int, int, int], size: tuple[int, int]) -> tuple[int, int, int, int]:
    """썸네일의 문구가 놓이지 않는 자리. 문구의 오른쪽과 아래 가운데 넓은 쪽이다."""
    (x, y, w, h), (wide, high) = box, size
    sides = (x + w + 40, 50, wide - 60, high - 50), (60, y + h + 30, wide - 60, high - 50)
    return max(sides, key=lambda s: max(0, s[2] - s[0]) * max(0, s[3] - s[1]))


def job(show: Show, target: str, shot: Shot, draft: bool = False, free: tuple[int, int, int, int] | None = None) -> Job:
    """free 는 썸네일에서 물체가 들어갈 자리다. 적으면 두 배 크기로 곱게 그린다."""
    from .look import Look  # noqa: PLC0415

    store = show.out / "3d"
    look = Look(show, target, shot, store / "pictures")
    data = look.data()
    body: dict[str, Any] = {
        "scene": shot.spec.scene, "size": show.layouts[target].size, "room": free or room(show, target, shot), "fps": FPS, "seconds": shot.frames / FPS,
        "colors": show.theme.colors.model_dump(), "data": data, "samples": 12 if draft else 64 if free else SAMPLES, "percent": 50 if draft else 200 if free else 100,
    }  # fmt: skip
    sig = [json.dumps(body, ensure_ascii=False, sort_keys=True), *sorted(look.marks), code(shot.spec.scene).hex()]
    screens = None
    if shot.runs:
        r = shot.runs[0]
        mark = hashlib.sha256(repr((show.material.seal, r.take, round(r.a, 3), r.speed, shot.frames, SCREEN)).encode()).hexdigest()[:20]
        sig.append(mark)
        body["data"]["ratio"] = SCREEN[0] / SCREEN[1]
        take = _screens(show, shot)
        screens = lambda _w: take(store / "screens" / mark)  # noqa: E731
    name = hashlib.sha256("\n".join(sig).encode()).hexdigest()[:16]
    body |= {"pictures": look.pictures, "font": str(FONT)}
    return Job(shot, store / "frames" / f"{shot.spec.scene}-{name}", body, screens)


def jobs(show: Show, sheets: Iterable[Sheet], draft: bool = False, only: str = "") -> list[Job]:
    """같은 그림이 나오는 장면은 한 번만 그린다. 본편과 포트폴리오가 함께 쓰는 장면이 있다."""
    out: dict[Path, Job] = {}
    for sh in sheets:
        for s in sh.shots:
            if s.component == "Scene3D" and only in ("", s.id, s.spec.scene):
                j = job(show, sh.target, s, draft)
                if j.folder not in out:
                    out[j.folder] = j
    return list(out.values())


def draw(j: Job, frames: list[int], tell: Callable[[int, float], None] = lambda n, sec: None) -> float:
    """없는 프레임만 그린다. 걸린 초를 돌려준다."""
    todo = [n for n in frames if not j.have(n)]
    if not todo:
        return 0.0
    j.folder.mkdir(parents=True, exist_ok=True)
    body = j.body
    if j.screens:
        seq = j.screens(j.folder)
        body = body | {"sequence": seq, "pictures": body["pictures"] | {"screen": seq[0]}}
    plan, log = j.folder / "job.json", j.folder / "blender.log"
    began = time.time()
    for last in (False, True):  # 그래픽 드라이버가 가끔 멈춘다. 한 번은 이어서 다시 해 본다
        todo = [n for n in frames if not j.have(n)]
        if not todo:
            break
        plan.write_text(json.dumps(body | {"out": str(j.folder), "frames": todo}, ensure_ascii=False), "utf-8")
        with log.open("a", encoding="utf-8") as f:
            p = subprocess.Popen([str(blender()), "-b", "--factory-startup", "--python-exit-code", "3", "-P", str(INSIDE / "stage.py"), "--", str(plan)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
            assert p.stdout
            for line in p.stdout:
                f.write(line)
                if line.startswith("FRAME "):
                    _, n, sec = line.split()
                    tell(int(n), float(sec))
            p.wait()
        if last and (lost := [n for n in frames if not j.have(n)]):
            tail = "\n".join(log.read_text("utf-8").splitlines()[-12:])
            raise Bad(f"{j.shot.id}: 3D 프레임 {len(lost)}장을 그리지 못했습니다. 기록: {log}\n{tail}")
    return time.time() - began


def ready(show: Show, sheets: Iterable[Sheet], draft: bool = False, only: str = "") -> None:
    """3D 장면의 프레임을 모두 준비한다. 이미 있으면 바로 지나간다."""
    mine = jobs(show, sheets, draft, only)
    left = sum(not j.have(n) for j in mine for n in range(j.shot.frames))
    if not mine or not left:
        if mine:
            print(f"3D 장면 {len(mine)}개는 그려 둔 것을 그대로 씁니다.", flush=True)
        return
    free = shutil.disk_usage(show.out.anchor).free
    if free < left * 4e6 + 5e9:
        raise Bad(f"저장 공간이 모자랍니다. 3D 프레임 {left}장에 {left * 4 / 1000:.1f}GB 가 필요합니다.")
    print(f"3D 장면 {len(mine)}개, 그릴 프레임 {left}장", flush=True)
    began, done = time.time(), 0
    for j in mine:
        here = time.time()

        def tell(n: int, sec: float, j: Job = j) -> None:
            nonlocal done
            done += 1
            if not done % 60:
                each = (time.time() - began) / done
                print(f"  3D {j.shot.id} {n + 1}/{j.shot.frames}, 한 장에 {sec:.1f}초, 남은 시간 약 {(left - done) * each / 60:.0f}분", flush=True)

        if draw(j, list(range(j.shot.frames)), tell):
            print(f"3D {j.shot.id} ({j.body['scene']}) {j.shot.frames}장  {time.time() - here:.0f}초 걸림", flush=True)


def thumbs(show: Show) -> None:
    """썸네일. 한 장만 크게 그리고, 문구는 영상과 같은 붓으로 얹는다."""
    from filmkit import board as B  # noqa: PLC0415, N812
    from filmkit.pen import Pen, biggest  # noqa: PLC0415

    where = show.out / "thumbs"
    where.mkdir(parents=True, exist_ok=True)
    for n, t in enumerate(fill(show.episode.thumbs, show.material.fields), 1):
        shot = next((s for s in B.sheet(show, t.film).shots if s.id == t.scene and s.component == "Scene3D"), None)
        if not shot:
            raise Bad(f"thumbs {n}: {t.film} 에 없는 3D 장면입니다: {t.scene}")
        j, frame = job(show, t.film, shot, free=clear(t.box, show.layouts[t.film].size)), min(shot.frames - 1, round(t.at * FPS))
        draw(j, [frame])
        plain = where / f"썸네일_{n}_문구없음.png"
        shutil.copyfile(j.path(frame), plain)
        pen = Pen(show.theme, show.layouts[t.film])
        with Image.open(plain) as f:
            im = f.convert("RGBA")
        k = im.width / show.layouts[t.film].size[0]
        x, y, w, h = (round(v * k) for v in t.box)

        def fit(size: int, t: Any = t, w: int = w, h: int = h, pen: Any = pen) -> Image.Image:
            lay = pen.rich(t.words, w, size, 900, 3, "left", boxed=False, gap=1.16)
            if lay.height - 2 * lay.info["edge"] > h:
                raise Bad(f"썸네일의 문구가 자리보다 깁니다: {t.words}")
            return lay

        lay = biggest(range(round(190 * k), round(70 * k), -4), fit)
        im.alpha_composite(lay, (max(0, x - lay.info["edge"]), max(0, y - lay.info["edge"])))
        im.convert("RGB").save(where / f"썸네일_{n}.png")
        im.convert("RGB").resize((1280, 720), Image.Resampling.LANCZOS).save(where / f"썸네일_{n}_유튜브.jpg", quality=92)
        print("썸네일:", where / f"썸네일_{n}.png", flush=True)


def main(argv: list[str]) -> None:
    from filmkit import board as B  # noqa: PLC0415, N812
    from filmkit.make import best  # noqa: PLC0415
    from filmkit.settings import TARGETS  # noqa: PLC0415

    ap = argparse.ArgumentParser(description="3D 장면만 그립니다.")
    ap.add_argument("episode")
    ap.add_argument("--target", default="all", choices=("all", *TARGETS))
    ap.add_argument("--scene", default="", help="장면의 id 나 종류 하나만")
    ap.add_argument("--draft", action="store_true")
    ap.add_argument("--still", action="store_true")
    ap.add_argument("--thumbs", action="store_true")
    ap.add_argument("--rehearse", action="store_true")
    a = ap.parse_args(argv)
    show = Show(a.episode, None, a.rehearse)
    if a.thumbs:
        thumbs(show)
        return
    wanted = [t for t in TARGETS if t in show.episode.films] if a.target == "all" else [a.target]
    sheets = [B.sheet(show, t) for t in wanted]
    if not a.still:
        ready(show, sheets, a.draft, a.scene)
        return
    where = show.out / "3d" / "stills"
    where.mkdir(parents=True, exist_ok=True)
    for sh in sheets:
        for s in sh.shots:
            if s.component == "Scene3D" and a.scene in ("", s.id, s.spec.scene):
                j, n = job(show, sh.target, s, a.draft), best(s)
                draw(j, [n])
                shutil.copyfile(j.path(n), where / f"{sh.target}_{s.id}.png")
                print("그림:", where / f"{sh.target}_{s.id}.png", flush=True)


if __name__ == "__main__":
    sys.path[:0] = [str(HERE.parent)]
    try:
        from filmkit3d import render as me  # 묶음으로 불러야 look 을 찾는다

        me.main(sys.argv[1:])
    except Bad as e:
        sys.exit(str(e))
