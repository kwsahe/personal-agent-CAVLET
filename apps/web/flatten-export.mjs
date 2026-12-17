// Windows 에서 만든 Next.js 정적 파일은 "__next.tasks.__PAGE__.txt" 가 "__next.tasks/__PAGE__.txt" 로 나뉘어
// 화면이 미리 읽지 못한다(404). 이름을 브라우저가 찾는 모양으로 되돌린다. 나뉘지 않았으면 아무것도 하지 않는다.
import { readdirSync, renameSync, rmSync } from "node:fs";
import { join, relative, sep } from "node:path";

for (const d of readdirSync("out", { recursive: true, withFileTypes: true })) {
  if (!d.isDirectory() || !d.name.startsWith("__next.")) continue;
  const dir = join(d.parentPath, d.name);
  if (relative("out", d.parentPath).split(sep).some((p) => p.startsWith("__next."))) continue;
  for (const f of readdirSync(dir, { recursive: true, withFileTypes: true })) {
    if (f.isFile()) renameSync(join(f.parentPath, f.name), `${dir}.${relative(dir, join(f.parentPath, f.name)).split(sep).join(".")}`);
  }
  rmSync(dir, { recursive: true });
}
