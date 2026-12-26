/** Run with Node 24: node --test frontend/tests/ideas.mjs. */
import test from "node:test";
import assert from "node:assert/strict";
import { ideaHeading, ideaPreview, readStep, writeStep } from "../src/workbench/presentation/scenario.ts";

test("carousel copy is editable without changing staging, punctuation or line breaks", () => {
  const scene = "Вид сверху\nДве чашки";
  const caption = "Сначала кофе\nТекст: ещё одна строка\n  со сдвигом";
  for (const delimiter of ["\nТекст: ", "\r\nТекст:  ", "\n Текст:\t"]) {
    const raw = scene + delimiter + caption;
    const step = readStep(raw, "carousel");
    assert.equal(step.text, caption);
    assert.equal(step.scene, scene);
    assert.equal(writeStep(step), raw);
    assert.equal(writeStep({ ...step, text: "Новый текст" }), scene + delimiter + "Новый текст");
    assert.equal(writeStep({ ...step, scene: "Утро" }), "Утро" + delimiter + caption);
  }
});

test("video and ambiguous lines stay intact instead of losing arbitrary text", () => {
  for (const raw of ["Текст: фраза", "Он говорит «Текст: заголовок»", "Шаг\nТекст: ", "Текст без метки"]) {
    assert.equal(readStep(raw, "carousel").text, raw);
  }
  const video = "Смена плана\nТекст: надпись";
  assert.equal(readStep(video, "video").text, video);
});

test("only released idea fields are eligible for the list", () => {
  const idea = { slot: 2, revision: 1, title: "Завтрак", description: "Две чашки", steps: ["Утро\nТекст: Доброе утро"],
    direction: "private", status: "running" };
  assert.equal(ideaPreview(idea, "carousel"), "Доброе утро");
  assert.equal(ideaPreview(idea, "video"), idea.description);
  assert.equal(ideaHeading(idea), idea.title);
  for (const pending of [{ ...idea, revision: 0 }, { ...idea, planningCount: 2 }]) {
    assert.equal(ideaPreview(pending, "carousel"), "");
    assert.notEqual(ideaHeading(pending), idea.title);
  }
});
