/**
 * 协议类型来自 Python 模型导出的 schema；浏览器资源来自共享状态源码。
 * 渲染组件的 shadcn registry 来自 registry/ 下的源码，产物在 registry/r/，
 * 应用用 ``shadcn add`` 从这里安装（见 ui-projection 的“渲染分两层”）。
 * Node 句柄占用的名字从运行时的 ObjectHandle 推出，写成 node/handle-members.json，
 * 供 Python 的 TypeScript 生成器读取（生成器跑在 Python 里，不执行 JS）。
 * 形状词从无头层的 SHAPE_KINDS 写成 view/kinds.json，Python 描述类时据此拒绝与它们同名的类型与标记。
 * 源与构建视图各有位置，check 模式重新生成并比较维护中的分发产物。
 */
import { execFileSync } from "node:child_process";
import { readFile, readdir, writeFile, mkdir, mkdtemp, rm } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { compile } from "json-schema-to-typescript";
import { build } from "esbuild";
import { handleMemberNames } from "./node/index.js";
import { SHAPE_KINDS } from "./view/index.js";

const root = dirname(fileURLToPath(import.meta.url));
const check = process.argv.includes("--check");
const schema = JSON.parse(await readFile(resolve(root, "protocol.schema.json"), "utf8"));
const types = await compile(schema, "HypermorphMessages", { bannerComment: "", unreachableDefinitions: true });
const bundled = await build({
  entryPoints: [resolve(root, "state/index.js")],
  bundle: true, platform: "browser", format: "esm", write: false,
});
const outputs = [
  [resolve(root, "protocol.d.ts"), types],
  [resolve(root, "../assets/state.js"), bundled.outputFiles[0].text],
  [resolve(root, "node/handle-members.json"), `${JSON.stringify(handleMemberNames(), null, 2)}\n`],
  [resolve(root, "view/kinds.json"), `${JSON.stringify(SHAPE_KINDS, null, 2)}\n`],
];
for (const [path, content] of outputs) {
  if (check) {
    if (await readFile(path, "utf8") !== content) throw new Error(`generated content differs: ${path}`);
  } else {
    await mkdir(dirname(path), { recursive: true });
    await writeFile(path, content);
  }
}

const registry = resolve(root, "registry");
const committed = resolve(registry, "r");
// shadcn build 按当前目录解析条目里的文件路径。check 模式构建到项目的 tmp/
// （javascript → hypermorph → src → 项目），再与提交的产物逐个比较。
const scratch = resolve(root, "../../../tmp");
await mkdir(scratch, { recursive: true });
const fresh = check ? await mkdtemp(join(scratch, "hypermorph-registry-")) : committed;
try {
  execFileSync(resolve(root, "node_modules/.bin/shadcn"), ["build", "registry.json", "--output", fresh], {
    cwd: registry,
    stdio: ["ignore", "ignore", "inherit"],
  });
  if (check) {
    const expected = (await readdir(committed)).sort();
    const built = (await readdir(fresh)).sort();
    if (expected.join("\n") !== built.join("\n")) {
      throw new Error(`registry/r holds ${expected.join(", ")} but a fresh build gives ${built.join(", ")}`);
    }
    for (const name of expected) {
      if (await readFile(join(committed, name), "utf8") !== await readFile(join(fresh, name), "utf8")) {
        throw new Error(`generated content differs: ${join(committed, name)}`);
      }
    }
  }
} finally {
  if (check) await rm(fresh, { recursive: true, force: true });
}
