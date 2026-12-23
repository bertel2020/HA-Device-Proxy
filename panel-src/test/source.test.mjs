import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { transformSync } from "esbuild";

const src = fileURLToPath(new URL("../src/", import.meta.url));

// a second method of one name in a class silently replaces the first
test("no file has what esbuild warns about, such as a method defined twice", () => {
  for (const file of readdirSync(src, { recursive: true }).filter((f) => f.endsWith(".js"))) {
    const { warnings } = transformSync(readFileSync(src + file, "utf8"), { logLevel: "silent" });
    assert.deepEqual(warnings.map((w) => `${file}:${w.location?.line} ${w.text}`), []);
  }
});
