import assert from "node:assert/strict";
import { test } from "node:test";

// what the build puts in, and what the modules read as they load
globalThis.__LOCALES__ = { en: {}, de: {} };
globalThis.location = { href: "http://localhost/" };
globalThis.navigator ??= { language: "en" };
const { besides, nearest, step } = await import("../src/curve.js");

test("the pointer picks the nearest value, and the ends beyond them", () => {
  assert.equal(nearest(0.5, 91), 45);
  assert.equal(nearest(0.507, 91), 46);
  assert.equal(nearest(-0.2, 91), 0);
  assert.equal(nearest(1.3, 91), 90);
  assert.equal(nearest(0.7, 1), 0);  // one value only
});

test("the arrow keys go value by value and stop at the ends", () => {
  assert.equal(nearest(step(1, "ArrowLeft", 90), 90), 88);
  assert.equal(nearest(step(0, "ArrowLeft", 90), 90), 0);
  assert.equal(nearest(step(1, "ArrowRight", 90), 90), 89);
  assert.equal(step(0.4, "Home", 90), 0);
  assert.equal(step(0.4, "End", 90), 1);
  assert.equal(step(0.4, "Tab", 90), null);  // not for the curve
  let at = 1;
  for (let i = 0; i < 40; i++) at = step(at, "ArrowLeft", 90);
  assert.equal(nearest(at, 90), 49);  // no value skipped or named twice
});

test("the label is centred on its value but stays inside the curve", () => {
  assert.equal(besides(150, 100, 300), 100);
  assert.equal(besides(10, 100, 300), 0);
  assert.equal(besides(295, 100, 300), 200);
  assert.equal(besides(50, 400, 300), 0);  // wider than the curve
});
