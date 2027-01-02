# ruff: noqa: E501 (좌표 계산은 한 줄로 둔다)
"""3D 장면을 영상에 넣는다. 그림은 filmkit3d 가 미리 그려 두고, 여기서는 그 위에 문구만 얹는다.

실제 녹화가 나오는 장면과 헷갈리지 않게, 물체의 화면에 녹화를 넣은 장면에는 '3D 설명 장면'이라고 적는다.
"""

from PIL import Image

from .parts import COMPONENTS, Stage, TaskProgress

INSIDE, FADE = 34, 14  # 화면 속으로 들어가는 장면의 끝에서 머리글이 없는 프레임과, 사라지는 데 걸리는 프레임


class Scene3D(Stage):
    """Blender 가 그린 프레임. 화면을 꽉 채우고 글은 아래(세로는 위아래)의 어두운 자리에 놓인다."""

    def setup(self) -> None:
        from filmkit3d import render  # noqa: PLC0415  3D 를 쓰지 않는 영상은 이 도구가 없어도 된다

        self.job = None if self.blank else render.job(self.show, self.sheet.target, self.shot)
        if self.blank:
            render.job(self.show, self.sheet.target, self.shot)  # 카드의 글이 넘치는지 먼저 본다
        w, h = self.pen.layout.size
        self.shade = self._shade(w, h)

    def _shade(self, w: int, h: int) -> Image.Image:
        """글이 놓이는 가장자리만 바탕색으로 어둡게. 가운데의 물체는 그대로다."""
        tall = self.pen.layout.tall
        top, low = (0.34, 0.30) if tall else (0.11, 0.27)
        col = Image.new("L", (1, h))
        for y in range(h):
            up, down = max(0.0, 1 - y / (h * top)), max(0.0, 1 - (h - 1 - y) / (h * low))
            col.putpixel((0, y), round(235 * min(1.0, max(up * 0.8, down) * 1.5) ** 1.3))
        out = Image.new("RGBA", (w, h), self.pen.c.background)
        out.putalpha(col.resize((w, h)))
        return out

    def canvas(self, i: int) -> Image.Image:
        """장면의 글이 없는 그림. 장면이 바뀔 때 글만 사라졌다 나타난다."""
        size = self.pen.layout.size
        if not self.job:
            im = self.base.copy()
        else:
            p = self.job.path(min(i, self.shot.frames - 1))
            if not p.exists():  # 시안처럼 몇 장만 필요한 때. 모두 그리는 것은 make.py 가 미리 해 둔다
                from filmkit3d import render  # noqa: PLC0415

                render.draw(self.job, [min(i, self.shot.frames - 1)])
            with Image.open(p) as f:
                im = f.convert("RGB")
            im = im if im.size == size else im.resize(size, Image.Resampling.LANCZOS)
        left = self.shot.frames - INSIDE - i if self.spec.scene == "enter" and not self.spec.leave else FADE
        if left <= 0:  # 화면 속에 다 들어왔다. 실제 녹화 위에 머리글을 겹치지 않는다
            return im
        bare = im.copy() if left < FADE else None
        im.paste(self.shade, (0, 0), self.shade)
        self._brand(im)
        if self.pen.layout.progress.style == "bar":
            TaskProgress.draw(self.pen, im, [], "", (self.shot.start + i + 1) / self.sheet.shots[-1].end)
        else:
            TaskProgress.draw(self.pen, im, self.sheet.film.steps, self.spec.step, 0)
        if self.shot.runs:  # 물체의 화면에 실제 녹화가 나온다. 설명하려고 그린 장면이라는 것을 밝힌다
            look, c = self.pen.layout, self.pen.c
            y = look.brand.at[1] + look.brand.size / 2 + 4 if look.tall else look.title.box[1] + 34
            self.pen.chip(im, look.safe[2], y, "3D 설명 장면", 26, c.muted, c.panel, 600, right=True)
        if self.spec.small:
            look, c = self.pen.layout, self.pen.c
            if look.tall:  # 좁아서 여러 줄로 적는다. 더 아래는 유튜브의 채널 이름이 덮는다
                x, y, w, h = look.note.box
                lay = self.pen.rich(self.spec.small, w, 30, 500, 3, "center", boxed=False, color=c.muted, gap=1.4)
                e = lay.info["edge"]
                im.paste(lay, (x - e, y + (h - lay.height) // 2), lay)
            else:
                row = look.title if self.spec.note else look.note  # 안내 글이 있으면 그 줄을 피한다
                self.pen.text(im, (look.safe[2], row.box[1] + row.box[3] / 2), self.spec.small, 26, 500, c.muted, "rm")
        return Image.blend(bare, im, left / FADE) if bare else im


COMPONENTS[Scene3D.__name__] = Scene3D
