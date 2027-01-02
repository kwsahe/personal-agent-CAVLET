"""Blender 안에서 도는 시작점. 일감(JSON)을 읽어 프레임을 하나씩 그린다.

blender -b --factory-startup -P stage.py -- 일감.json

- 이미 있는 프레임은 건너뛴다. 끊기면 같은 명령으로 이어 그린다.
- 프레임은 다 그린 뒤에만 제 이름을 갖는다. 그리다 만 그림이 남지 않는다.
"""

import json
import math
import os
import shutil
import sys
import time
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scenes  # noqa: E402


def clear() -> None:
    """처음에 놓여 있는 상자와 조명을 치운다."""
    for it in list(bpy.data.objects):
        bpy.data.objects.remove(it)


def look(job: dict) -> None:
    """그리는 방법. 가벼운 EEVEE 를 쓴다."""
    s = bpy.context.scene
    s.render.engine = "BLENDER_EEVEE"
    s.render.resolution_x, s.render.resolution_y = job["size"]
    s.render.resolution_percentage = job.get("percent", 100)
    s.render.image_settings.file_format = "PNG"
    s.render.image_settings.color_mode = "RGB"
    s.render.image_settings.compression = 20
    s.render.use_persistent_data = True
    s.eevee.taa_render_samples = job.get("samples", 32)
    s.eevee.shadow_resolution_scale = 0.5  # 그림자가 모두 부드러워 1 과 구별되지 않고 20% 빠르다
    s.eevee.use_raytracing = job.get("trace", True)
    s.eevee.ray_tracing_options.resolution_scale = "2"
    s.view_settings.view_transform = "Standard"  # 화면과 글자의 색이 원본 그대로 나온다
    s.view_settings.look = "None"


def main() -> None:
    job = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text("utf-8"))
    clear()
    look(job)
    frame = scenes.SCENES[job["scene"]](scenes.Kit(job))
    out, began, drawn = Path(job["out"]), time.time(), 0
    rest = math.ceil(frame.rest * job["fps"]) if hasattr(frame, "rest") else 99999
    for n in job["frames"]:
        end = out / f"{n:05}.png"
        if end.exists():
            continue
        half = out / f"{n:05}.half.png"
        same = out / f"{rest:05}.png"
        if n > rest and same.exists():  # 움직임이 끝난 장면은 다시 그리지 않는다
            shutil.copyfile(same, half)
        else:
            frame(n / job["fps"])
            bpy.context.scene.render.filepath = str(half)
            bpy.ops.render.render(write_still=True)
        os.replace(half, end)
        drawn += 1
        print(f"FRAME {n} {(time.time() - began) / drawn:.2f}", flush=True)
    print("DONE", flush=True)


main()
