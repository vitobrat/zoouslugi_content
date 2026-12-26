import assert from "node:assert/strict";
import test from "node:test";
import { addFiles, briefProblem, fileSize, modelChoice } from "../src/workbench/presentation/brief.ts";

test("count Unicode characters in the trimmed payload, including emoji", () => {
  assert.ok(briefProblem("  \n "));
  assert.equal(briefProblem(` ${"🐾".repeat(32000)}\n`), "");
  assert.match(briefProblem("я".repeat(32010)), /10\./);
});

test("incremental file selections are atomic, including the last byte and eighth file", () => {
  const first = new File(["a,b"], "список.csv");
  const next = new File(["c,d"], first.name);
  const choice = addFiles([first], [next]);
  assert.equal(choice.error, "");
  assert.equal(choice.files[1], next);
  const eight = addFiles(choice.files, Array(6).fill(first)).files;
  assert.equal(eight.length, 8);
  assert.equal(addFiles(eight, [next]).files, eight);
  const full = { name: "large.pdf", size: 32 * 1024 ** 2 - first.size };
  assert.equal(addFiles([first], [full]).error, "");
  assert.match(addFiles(choice.files, [full]).error, /32 МиБ/);
  for (const name of [".env", "  a", "a ", "a/b", "a\\b", "a\u0000b", "a\u200bb", "a".repeat(256)]) {
    const invalid = addFiles(choice.files, [next, new File(["x"], name)]);
    assert.ok(invalid.error);
    assert.equal(invalid.files, choice.files);
  }
  assert.equal(fileSize(first.size), "3 Б");
  assert.equal(fileSize(2048), "2 КиБ");
  assert.equal(fileSize(32 * 1024 ** 2), "32 МиБ");
});

test("a stale preference or incompatible effort always resolves against the chosen model", () => {
  const catalog = { default: { model: "a", thinking: "high" },
    models: { a: ["medium", "high"], b: ["off", "low"] } };
  assert.deepEqual(modelChoice(catalog, { model: "missing", thinking: "off" }), catalog.default);
  assert.deepEqual(modelChoice(catalog, { model: "a", thinking: "off" }), catalog.default);
  assert.equal(modelChoice(catalog, { model: "b", thinking: "high" }).thinking, "off");
  assert.equal(modelChoice(catalog, { model: "b", thinking: "low" }).thinking, "low");
});
