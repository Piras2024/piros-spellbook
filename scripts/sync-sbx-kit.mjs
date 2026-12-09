// Copies the OpenCode CLI plugins from the dotfiles repo into the sbx kit
// context (kits/opencode/files/plugins), which the kit Dockerfile copies into
// the sandbox image. The kit is the only thing the sandbox sees, so plugin
// changes reach it only after running this script and committing. Skips
// editor junk (pycache, .bak).

import { cpSync, mkdirSync, rmSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const sourceRoot = join(homedir(), "dotfiles", "opencode", "plugins");
const destRoot = new URL("../kits/opencode/files/plugins", import.meta.url)
  .pathname;
const plugins = ["ava-usage", "ava-brand"];
const junk = /__pycache__|\.bak$/;

rmSync(destRoot, { recursive: true, force: true });
mkdirSync(destRoot, { recursive: true });
for (const name of plugins) {
  const source = join(sourceRoot, name);
  const dest = join(destRoot, name);
  cpSync(source, dest, {
    recursive: true,
    filter: (path) => !junk.test(path),
  });
  console.log(`copied ${source} -> ${dest}`);
}
