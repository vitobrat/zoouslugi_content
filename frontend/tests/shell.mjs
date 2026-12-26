import assert from "node:assert/strict";
import test from "node:test";
import { briefPreview, briefSearch } from "../src/shared/presentation/brief-search.ts";

test("finds matching briefs without changing order, spelling or original line breaks", () => {
  const rows = ["Для ёжика\nна завтра", "Для ёжика", "Завтра — фото ЕЖИКА", "Завтра — фото"];
  assert.deepEqual(rows.filter(briefSearch(" ежика   ЗАВТРА ")), [rows[0], rows[2]]);
  assert.deepEqual(rows.filter(briefSearch(" \n ")), rows);
  assert.deepEqual(rows.filter(briefSearch(".*")), []);
});

test("shows the requested fragment instead of indistinguishable opening lines", () => {
  const text = `${"Одинаковое начало\n".repeat(20)}Жёлтый\nфон`;
  assert.equal(briefPreview(text, "желтый"), "…Жёлтый\nфон");
  assert.equal(briefPreview(text, "начало желтый"), "…Жёлтый\nфон");
  assert.equal(briefPreview(text, "начало фон желтый"), "…Жёлтый\nфон");
  assert.equal(briefPreview(text, "начало"), text);
  assert.equal(briefPreview(text, ""), text);
});
