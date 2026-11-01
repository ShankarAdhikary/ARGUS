// Test helper: import a dependency-free module from src/lib by transpiling it with Vite's transformer (already a dependency),
// so the checks run on any Node version without a test framework.
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { transformWithOxc } from "vite";

export async function loadTs(name) {
  const source = readFileSync(new URL(`../src/lib/${name}.ts`, import.meta.url), "utf8");
  const { code } = await transformWithOxc(source, `${name}.ts`);
  const dir = mkdtempSync(join(tmpdir(), "argus-ts-"));
  writeFileSync(join(dir, `${name}.mjs`), code);
  return import(pathToFileURL(join(dir, `${name}.mjs`)).href);
}
