# ruff: noqa: E501 (좌표 계산은 한 줄로 둔다)
"""장면에 놓는 물체. 모두 코드로 만들어 밖에서 받은 모델이나 그림이 없다. 길이는 1이 노트북 폭의 1/3쯤이다."""

import math
from dataclasses import dataclass, field
from typing import Any

import bmesh
import bpy
import materials as M  # noqa: N812
from mathutils import Vector


def _add(name: str, data: Any, parent: Any = None) -> Any:
    it = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(it)
    it.parent = parent
    return it


def empty(name: str, parent: Any = None) -> Any:
    return _add(name, None, parent)


def slab(name: str, w: float, d: float, h: float, r: float, mat: Any, edge: float = 0.012, parent: Any = None) -> Any:
    """모서리가 둥근 판. XY 에 눕고 두께는 Z 다. 가장자리를 조금 깎아 빛이 걸리게 한다."""
    bm, pts = bmesh.new(), []
    for x, y, start in ((1, 1, 0), (-1, 1, 90), (-1, -1, 180), (1, -1, 270)):
        for n in range(11):
            a = math.radians(start + 9 * n)
            pts.append((x * (w / 2 - r) + r * math.cos(a), y * (d / 2 - r) + r * math.sin(a)))
    low = bm.faces.new([bm.verts.new((x, y, -h / 2)) for x, y in pts])
    up = bmesh.ops.extrude_face_region(bm, geom=[low])["geom"]
    bmesh.ops.translate(bm, vec=(0, 0, h), verts=[v for v in up if isinstance(v, bmesh.types.BMVert)])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    it = _add(name, me, parent)
    if edge:
        cut = it.modifiers.new("깎기", "BEVEL")
        cut.width, cut.segments, cut.limit_method, cut.angle_limit, cut.harden_normals = min(edge, h * 0.45), 4, "ANGLE", math.radians(60), True  # fmt: skip
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(40))
    return it


def quad(name: str, corners: list[tuple[float, float, float]], mat: Any, parent: Any = None) -> Any:
    """그림을 붙이는 면. 그림의 왼쪽 아래, 오른쪽 아래, 오른쪽 위, 왼쪽 위 차례다."""
    me = bpy.data.meshes.new(name)
    me.from_pydata(corners, [], [(0, 1, 2, 3)])
    uv = me.uv_layers.new()
    for n, at in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
        uv.data[n].uv = at
    me.materials.append(mat)
    it = _add(name, me, parent)
    it.visible_shadow = False
    return it


def flat(name: str, w: float, h: float, mat: Any, parent: Any = None, z: float = 0.0, at: tuple[float, float] = (0, 0)) -> Any:  # fmt: skip
    """XY 에 눕고 위를 보는 그림."""
    x, y = at
    return quad(name, [(x - w / 2, y - h / 2, z), (x + w / 2, y - h / 2, z), (x + w / 2, y + h / 2, z), (x - w / 2, y + h / 2, z)], mat, parent)  # fmt: skip


def lamp(name: str, at: tuple[float, float, float], to: tuple[float, float, float], size: tuple[float, float], power: float, color: str) -> Any:  # fmt: skip
    """네모난 조명. 제품을 찍을 때 쓰는 넓은 조명처럼 부드러운 그림자와 반사를 만든다."""
    d = bpy.data.lights.new(name, "AREA")
    d.shape, d.size, d.size_y, d.energy, d.color = "RECTANGLE", *size, power, M.linear(color)[:3]
    it = _add(name, d)
    it.location = at
    it.rotation_euler = (Vector(to) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    return it


def skip(light: Any, *things: Any) -> None:
    """이 물체들만 이 조명을 받지 않는다."""
    group = bpy.data.collections.new("받지 않는 것")
    for it in things:
        group.objects.link(it)
    for row in group.collection_objects:
        row.light_linking.link_state = "EXCLUDE"
    light.light_linking.receiver_collection = group


@dataclass
class Device:
    """화면이 있는 물건."""

    root: Any
    screen: M.Picture
    face: Any  # 화면의 면. 카메라가 들어갈 자리를 여기서 잰다
    size: tuple[float, float]
    lid: Any = None
    glow: Any = None  # 화면이 앞을 비추는 빛

    def open(self, angle: float) -> None:
        if self.lid:
            self.lid.rotation_euler.x = -math.radians(angle)

    def light(self, a: float) -> None:
        self.screen.light(a)
        if self.glow:
            self.glow.data.energy = 14 * a

    def middle(self) -> tuple[Vector, Vector]:
        """(화면의 가운데, 화면이 보는 쪽)."""
        bpy.context.view_layer.update()
        m = self.face.matrix_world
        spots = [m @ v.co for v in self.face.data.vertices]
        a, b, c, d = spots
        return (a + b + c + d) / 4, (b - a).cross(d - a).normalized()


def _metal() -> Any:
    return M.solid("알루미늄", "#8593B5", rough=0.34, metal=1.0)


def laptop(picture: str, ratio: float = 1.6) -> Device:
    """노트북. 화면의 비율은 보일 그림에 맞춘다."""
    w, d, h = 3.3, 2.25, 0.1
    shell, dark, key = _metal(), M.solid("자판 둘레", "#1B2338", rough=0.6), M.solid("자판", "#0E1424", rough=0.45, coat=0.25)
    root = empty("노트북")
    base = slab("몸체", w, d, h, 0.12, shell, 0.02, root)
    base.location.z = h / 2 + 0.03
    top = h + 0.03
    well = slab("자판 자리", 2.9, 1.06, 0.006, 0.05, dark, 0, root)
    well.location = (0, 0.33, top + 0.001)
    across, gap, tall = 14, 0.022, 0.165
    each = (2.84 - gap * (across - 1)) / across
    for row in range(5):
        for n in range(across):
            k = slab("글쇠", each, tall, 0.03, 0.022, key, 0.008, root)
            k.location = (-1.42 + each / 2 + n * (each + gap), 0.76 - row * (tall + gap), top + 0.012)
    for x, wide in ((-1.05, 0.7), (0, 1.35), (1.05, 0.7)):
        k = slab("글쇠", wide, tall, 0.03, 0.022, key, 0.008, root)
        k.location = (x, 0.76 - 5 * (tall + gap), top + 0.012)
    pad = slab("터치패드", 1.15, 0.66, 0.006, 0.05, M.solid("터치패드", "#76839F", rough=0.28, metal=0.9), 0.003, root)
    pad.location = (0, -0.66, top + 0.001)

    lid = empty("덮개", root)
    lid.location = (0, d / 2 - 0.05, top + 0.02)
    sw = w - 0.16
    sh = sw / ratio
    deep, thick = sh + 0.19, 0.055
    back = slab("덮개 판", w, deep, thick, 0.12, shell, 0.016, lid)
    back.location = (0, -deep / 2, 0)
    rim = slab("화면 둘레", w - 0.03, deep - 0.03, 0.01, 0.11, M.solid("화면 둘레", "#05080F", rough=0.25, coat=0.6), 0.003, lid)
    rim.location = (0, -deep / 2, -thick / 2)
    pic, z, low = M.Picture(picture, clear=False), -thick / 2 - 0.0075, -0.12
    face = quad("화면", [(-sw / 2, low, z), (sw / 2, low, z), (sw / 2, low - sh, z), (-sw / 2, low - sh, z)], pic.m, lid)
    shine = lamp("화면 빛", (0, -deep / 2, z - 0.05), (0, -deep / 2, z - 2), (sw, sh), 0, "#BFD4FF")
    shine.parent = lid
    hinge = slab("경첩", 2.3, 0.07, 0.07, 0.03, dark, 0.01, root)
    hinge.location = (0, d / 2 - 0.05, top + 0.01)
    return Device(root, pic, face, (sw, sh), lid, shine)


def monitor(picture: str, ratio: float = 1.6, w: float = 2.6) -> Device:
    """책상에 놓는 모니터. 화면은 -Y 쪽을 본다."""
    shell, root = _metal(), empty("모니터")
    h = w / ratio
    foot = slab("받침", 0.95, 0.62, 0.035, 0.1, shell, 0.012, root)
    foot.location = (0, 0.15, 0.02)
    neck = slab("목", 0.2, 0.05, 0.95, 0.02, shell, 0.008, root)
    neck.location = (0, 0.3, 0.48)
    head = empty("머리", root)
    head.location = (0, 0.1, 0.62 + h / 2)
    head.rotation_euler.x = math.radians(90)
    slab("모니터 판", w + 0.08, h + 0.08, 0.07, 0.05, shell, 0.014, head)
    rim = slab("모니터 둘레", w + 0.05, h + 0.05, 0.01, 0.045, M.solid("모니터 둘레", "#05080F", rough=0.25, coat=0.6), 0.003, head)
    rim.location.z = 0.035
    pic = M.Picture(picture, clear=False)
    face = flat("모니터 화면", w, h, pic.m, head, 0.043)
    shine = lamp("모니터 빛", (0, 0, 0.1), (0, 0, 3), (w, h), 0, "#BFD4FF")
    shine.parent = head
    return Device(root, pic, face, (w, h), None, shine)


@dataclass
class Card:
    """짙은 유리 카드. 세우면 앞(-Y)을 본다."""

    root: Any
    picture: M.Picture
    body: Any
    band: Any
    parts: list[Any] = field(default_factory=list)

    def alpha(self, a: float) -> None:
        self.picture.alpha(a)
        for it in (self.body, *self.parts):
            it.hide_render = a < 0.01


def card(picture: str, w: float, h: float, color: str, tint: str, thick: float = 0.07, stand: bool = True, strong: float = 2.2) -> Card:  # fmt: skip
    """그림은 비치는 배경이어야 한다. 위쪽에 모델이나 항목의 색 띠가 있다."""
    root = empty("카드")
    tilt = empty("세움", root)
    if stand:
        tilt.rotation_euler.x = math.radians(90)
    body = slab("유리", w, h, thick, 0.1, M.glass("유리", tint, 0.9), 0.02, tilt)
    band = M.solid("색 띠", color, rough=0.4, glow=color, strength=strong)
    line = slab("색 띠", w * 0.84, 0.035, 0.02, 0.0175, band, 0.004, tilt)
    line.location = (0, h / 2 - 0.12, thick / 2 + 0.008)
    pic = M.Picture(picture)
    face = flat("카드 글", w, h, pic.m, tilt, thick / 2 + 0.02)
    return Card(root, pic, body, band, [line, face])


def paper(picture: str, w: float, h: float, thick: float = 0.03) -> tuple[Any, M.Picture]:
    """시트 한 장. 앞(-Y)을 보고 선다."""
    root = empty("시트")
    tilt = empty("세움", root)
    tilt.rotation_euler.x = math.radians(90)
    slab("종이", w + 0.05, h + 0.05, thick, 0.05, M.solid("종이", "#E9EEF8", rough=0.5, coat=0.2), 0.008, tilt)
    pic = M.Picture(picture, clear=False)
    flat("시트 그림", w, h, pic.m, tilt, thick / 2 + 0.004)
    return root, pic


def folder(color: str) -> tuple[Any, Any]:
    """폴더. (뿌리, 앞판). 앞판을 눕히면 열린다."""
    root, mat = empty("폴더"), M.solid("폴더", color, rough=0.38, coat=0.5, glow=color, strength=0.18)
    back = slab("뒤판", 2.5, 1.7, 0.05, 0.12, mat, 0.015, root)
    back.rotation_euler.x = math.radians(90)
    back.location = (0, 0.16, 0.88)
    ear = slab("이름표", 0.9, 0.34, 0.05, 0.1, mat, 0.015, root)
    ear.rotation_euler.x = math.radians(90)
    ear.location = (-0.72, 0.16, 1.76)
    door = empty("앞판 축", root)
    door.location = (0, -0.1, 0.03)
    front = slab("앞판", 2.5, 1.45, 0.05, 0.12, mat, 0.015, door)
    front.rotation_euler.x = math.radians(90)
    front.location = (0, 0, 0.74)
    return root, door


def tube(points: list[tuple[float, float, float]], thick: float, mat: Any) -> tuple[Any, list[Vector]]:
    """휘어진 길. 길 위의 점들도 돌려줘 구슬이 따라가게 한다."""
    c = bpy.data.curves.new("길", "CURVE")
    c.dimensions, c.bevel_depth, c.bevel_resolution, c.resolution_u = "3D", thick, 4, 24
    line = c.splines.new("BEZIER")
    line.bezier_points.add(len(points) - 1)
    for p, at in zip(line.bezier_points, points, strict=True):
        p.co, p.handle_left_type, p.handle_right_type = at, "AUTO", "AUTO"
    c.materials.append(mat)
    it = _add("길", c)
    from mathutils.geometry import interpolate_bezier  # noqa: PLC0415

    bpy.context.view_layer.update()
    way: list[Vector] = []
    for a, b in zip(line.bezier_points, line.bezier_points[1:], strict=False):
        way += interpolate_bezier(a.co, a.handle_right, b.handle_left, b.co, 40)[bool(way) :]
    return it, way


def ball(r: float, mat: Any) -> Any:
    me = bpy.data.meshes.new("구슬")
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=3, radius=r)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    me.shade_smooth()
    return _add("구슬", me)


def spot_on(way: list[Vector], k: float) -> Vector:
    """길의 어디쯤(0~1)."""
    at = min(1.0, max(0.0, k)) * (len(way) - 1)
    n = min(int(at), len(way) - 2)
    return way[n].lerp(way[n + 1], at - n)


def letters(text: str, font: str, size: float, deep: float, face: Any, side: Any) -> Any:
    """두께가 있는 글자. 앞(-Y)을 보고 선다. 가운데가 원점이다."""
    c = bpy.data.curves.new("글자", "FONT")
    c.body, c.size, c.extrude, c.bevel_depth, c.bevel_resolution = text, size, deep, 0.012, 3
    c.align_x, c.align_y, c.space_character = "CENTER", "CENTER", 1.06
    c.font = bpy.data.fonts.load(font, check_existing=True)
    made = bpy.data.objects.new("글자", c)
    bpy.context.scene.collection.objects.link(made)
    bpy.context.view_layer.update()
    me = bpy.data.meshes.new_from_object(made.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(made)
    me.materials.clear()
    me.materials.append(side)
    me.materials.append(face)
    for p in me.polygons:  # 앞면만 밝은 재질
        p.material_index = int(p.normal.z > 0.9)
    it = _add("글자", me)
    it.rotation_euler.x = math.radians(90)
    return it
