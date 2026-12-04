import { spawnSync } from "node:child_process";
import { mkdirSync, copyFileSync } from "node:fs";
import { join, resolve } from "node:path";
function run(cmd, args) {
  const result = spawnSync(cmd, args, {
    encoding: "utf8",
    stdio: ["ignore", "pipe", "inherit"],
  });
  if (result.status !== 0) throw new Error(`Failed to run ${cmd}`);
  return result.stdout;
}
const host = run("rustc", ["-vV"])
  .match(/^host: (.+)$/m)[1]
  .trim();
const suffix = process.platform === "win32" ? ".exe" : "";
const out = "src-tauri/binaries";
mkdirSync(out, { recursive: true });
run("uv", [
  "run",
  "--locked",
  "--project",
  "../../services/engine",
  "--group",
  "bundle",
  "pyinstaller",
  "--noconfirm",
  "--onefile",
  ...(process.platform === "darwin" &&
  process.env.APPLE_SIGNING_IDENTITY &&
  process.env.APPLE_SIGNING_IDENTITY !== "-"
    ? ["--codesign-identity", process.env.APPLE_SIGNING_IDENTITY]
    : []),
  "--name",
  "sift-engine",
  "--collect-submodules",
  "uvicorn",
  "--exclude-module",
  "debugpy",
  "--collect-all",
  "ipykernel",
  "--collect-data",
  "nbformat",
  ...[
    "backtest.py",
    "data_hashes.json",
    "validation.json.gz",
    "holdout.json.gz",
    "NOTICE.txt",
  ].flatMap((name) => [
    "--add-data",
    `${resolve("../../services/engine/sift_engine/market_sample", name)}:sift_engine/market_sample`,
  ]),
  "--add-data",
  `${resolve("../../services/engine/sift_engine/panel_methods.py")}:sift_engine`,
  "--copy-metadata",
  "ipython",
  "--paths",
  "../../services/engine",
  "--distpath",
  "build/engine",
  "--workpath",
  "build/work",
  "--specpath",
  "build",
  "../../services/engine/sift_engine/__main__.py",
]);
copyFileSync(
  join("build/engine", "sift-engine" + suffix),
  join(out, `sift-engine-${host}${suffix}`),
);
