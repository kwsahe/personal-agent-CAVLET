# ruff: noqa: E501 (좌표 계산은 한 줄로 둔다)
"""재질과 그림. 색은 모두 테마에서 온다. Blender 안에서만 쓴다."""

from collections.abc import Callable
from typing import Any

import bpy


def linear(color: str, alpha: float = 1.0) -> tuple[float, float, float, float]:
    """#RRGGBB 를 Blender 가 쓰는 선형 색으로."""
    one = lambda v: v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4  # noqa: E731
    r, g, b = (one(int(color[i : i + 2], 16) / 255) for i in (1, 3, 5))
    return r, g, b, alpha


def _blank(name: str) -> tuple[Any, Any, Callable[..., Any]]:
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    tree = m.node_tree
    tree.nodes.clear()
    return m, tree, lambda kind, **v: _node(tree, kind, v)


def _node(tree: Any, kind: str, values: dict[str, Any]) -> Any:
    n = tree.nodes.new(f"ShaderNode{kind}")
    for k, v in values.items():
        setattr(n, k, v)
    return n


def solid(name: str, color: str, rough: float = 0.5, metal: float = 0.0, coat: float = 0.0, glow: str = "", strength: float = 0.0) -> Any:  # fmt: skip
    """보통 재질. glow 가 있으면 스스로 빛난다."""
    m, tree, node = _blank(name)
    p, out = node("BsdfPrincipled"), node("OutputMaterial")
    for k, v in {"Base Color": linear(color), "Roughness": rough, "Metallic": metal, "Coat Weight": coat, "Coat Roughness": 0.08}.items():  # fmt: skip
        p.inputs[k].default_value = v
    if glow:
        p.inputs["Emission Color"].default_value = linear(glow)
        p.inputs["Emission Strength"].default_value = strength
    tree.links.new(p.outputs[0], out.inputs[0])
    return m


def brightness(m: Any, strength: float) -> None:
    """스스로 빛나는 세기를 프레임마다 바꾼다."""
    p = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    p.inputs["Emission Strength"].default_value = strength


def glass(name: str, color: str, alpha: float = 0.42, glow: str = "", strength: float = 0.0) -> Any:
    """뒤가 비치는 짙은 유리. 굴절 대신 비침과 매끈한 반사로 나타내 가벼운 PC 에서도 깨끗하게 나온다."""
    m = solid(name, color, rough=0.12, coat=1.0, glow=glow, strength=strength)
    next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Alpha"].default_value = alpha
    m.surface_render_method = "BLENDED"
    m.use_transparency_overlap = False
    return m


class Picture:
    """그림을 그대로 보이는 면의 재질. 조명을 받지 않아 글자와 실제 화면의 색이 바뀌지 않는다."""

    def __init__(self, path: str, strength: float = 1.0, clear: bool = True) -> None:
        self.m, tree, node = _blank("그림")
        self.strength = strength
        self.tex = node("TexImage", interpolation="Cubic", extension="EXTEND")
        self.glow, hole, self.fade = node("Emission"), node("BsdfTransparent"), node("Math", operation="MULTIPLY")
        mix, out = node("MixShader"), node("OutputMaterial")
        self.fade.inputs[1].default_value = 1.0
        self.glow.inputs["Strength"].default_value = strength
        link = tree.links.new
        link(self.tex.outputs["Color"], self.glow.inputs["Color"])
        if clear:
            link(self.tex.outputs["Alpha"], self.fade.inputs[0])
        else:
            self.fade.inputs[0].default_value = 1.0
        link(self.fade.outputs[0], mix.inputs[0])
        link(hole.outputs[0], mix.inputs[1])
        link(self.glow.outputs[0], mix.inputs[2])
        link(mix.outputs[0], out.inputs[0])
        self.m.surface_render_method = "BLENDED" if clear else "DITHERED"
        self.show(path)

    def show(self, path: str) -> None:
        """다른 그림으로 바꾼다. 실제 화면은 프레임마다 다른 그림이다."""
        old = self.tex.image
        self.tex.image = bpy.data.images.load(path, check_existing=True)
        if old and old != self.tex.image and not old.users:
            bpy.data.images.remove(old)

    def light(self, strength: float) -> None:
        self.glow.inputs["Strength"].default_value = self.strength * strength

    def alpha(self, a: float) -> None:
        self.fade.inputs[1].default_value = a


def floor(back: str, grid: str, step: float, near: float, far: float) -> Any:
    """반들거리는 바닥과 은은한 격자. 멀어지면 배경색으로 사라진다."""
    m, tree, node = _blank("바닥")
    link = tree.links.new
    p, out, far_away, mix = node("BsdfPrincipled"), node("OutputMaterial"), node("Emission"), node("MixShader")
    p.inputs["Base Color"].default_value = linear(back)
    p.inputs["Roughness"].default_value = 0.32
    p.inputs["Specular IOR Level"].default_value = 0.35
    far_away.inputs["Color"].default_value = linear(back)
    at = node("TexCoord").outputs["Object"]
    lines = None
    for axis in "XY":
        sep = node("SeparateXYZ")
        link(at, sep.inputs[0])
        wave, line = node("Math", operation="PINGPONG"), node("Math", operation="LESS_THAN")
        link(sep.outputs[axis], wave.inputs[0])
        wave.inputs[1].default_value, line.inputs[1].default_value = step / 2, step * 0.008
        link(wave.outputs[0], line.inputs[0])
        if lines is None:
            lines = line
        else:
            both = node("Math", operation="MAXIMUM")
            link(lines.outputs[0], both.inputs[0])
            link(line.outputs[0], both.inputs[1])
            lines = both
    faint = node("Math", operation="MULTIPLY")
    faint.inputs[1].default_value = 0.055
    link(lines.outputs[0], faint.inputs[0])
    p.inputs["Emission Color"].default_value = linear(grid)
    link(faint.outputs[0], p.inputs["Emission Strength"])
    long, reach = node("VectorMath", operation="LENGTH"), node("MapRange", interpolation_type="SMOOTHSTEP")
    link(at, long.inputs[0])
    link(long.outputs["Value"], reach.inputs["Value"])
    reach.inputs["From Min"].default_value, reach.inputs["From Max"].default_value = near, far
    link(reach.outputs[0], mix.inputs[0])
    link(p.outputs[0], mix.inputs[1])
    link(far_away.outputs[0], mix.inputs[2])
    link(mix.outputs[0], out.inputs[0])
    return m


def sky(back: str, glow: str) -> None:
    """지평선은 배경색, 위로 갈수록 은은한 푸른빛. 물체에 비치는 것도 이 하늘이다."""
    w = bpy.data.worlds.new("하늘")
    bpy.context.scene.world = w
    w.use_nodes = True
    tree = w.node_tree
    tree.nodes.clear()
    node = lambda kind, **v: _node(tree, kind, v)  # noqa: E731
    at, sep, ramp = node("TexCoord"), node("SeparateXYZ"), node("ValToRGB")
    shade, out = node("Background"), node("OutputWorld")
    a, b = ramp.color_ramp.elements
    a.position, a.color, b.position, b.color = 0.02, linear(back), 0.55, linear(glow)
    tree.links.new(at.outputs["Generated"], sep.inputs[0])
    tree.links.new(sep.outputs["Z"], ramp.inputs[0])
    tree.links.new(ramp.outputs[0], shade.inputs[0])
    tree.links.new(shade.outputs[0], out.inputs[0])
