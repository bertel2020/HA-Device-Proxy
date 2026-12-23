import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const read = (file) => readFileSync(new URL(`../src/${file}`, import.meta.url), "utf8");

const luminance = (hex) => {
  const full = hex.length === 4 ? [...hex.slice(1)].map((c) => c + c).join("") : hex.slice(1);
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(full.slice(i, i + 2), 16) / 255)
    .map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a, b) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

// [light, dark] of a colour as a rule writes it: a fixed one, a token or light-dark()
function colour(value) {
  const token = value.match(/^var\(--([\w-]+)\)$/);
  if (token) return colour(read("theme.js").match(new RegExp(`--${token[1]}: (light-dark\\([^)]*\\)|#\\w+)`))[1]);
  const both = value.match(/^light-dark\((#\w+), (#\w+)\)$/);
  return both ? both.slice(1) : [value, value];
}

test("the red button can be read, light and dark", () => {
  const [, ground, text] = read("app.js").match(/\.btn-bad \{ background: ([^;]+); color: ([^;]+); \}/);
  const [g, x] = [colour(ground), colour(text)];
  for (const [i, mode] of ["light", "dark"].entries()) {
    const ratio = contrast(g[i], x[i]);
    assert.ok(ratio >= 4.5, `${mode}: ${ratio.toFixed(2)}:1`);
  }
});

const palette = (scheme, token) => read("theme.js").split(`  ${scheme}: {`)[1].match(new RegExp(`[ {]"?${token}"?: \\["(#\\w+)", "(#\\w+)"\\]`)).slice(1);

test("the focus ring stands out from page and card, light and dark", () => {
  const ring = colour("var(--focus)");
  for (const scheme of ["ozean", "wald", "graphit"]) {
    for (const ground of ["bg", "surface"]) {
      palette(scheme, ground).forEach((g, i) => {
        const ratio = contrast(ring[i], g);
        assert.ok(ratio >= 3, `${scheme} ${ground} ${["light", "dark"][i]}: ${ratio.toFixed(2)}:1`);
      });
    }
  }
});
