/** Run with Node 24: node --test frontend/tests/ideas.mjs. */
import test from "node:test";
import assert from "node:assert/strict";
import { draftProblem, ideaHeading, ideaPreview, readStep, writeStep } from "../src/workbench/presentation/scenario.ts";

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
    assert.equal(writeStep({ ...step, scene: "" }), caption);
    assert.equal(writeStep({ ...step, text: "" }), scene);
  }
});

test("the complete step shares one limit; astral characters count once", () => {
  const title = "🌿".repeat(512);
  const step = { scene: "А".repeat(16000), separator: "\nТекст: ", text: "🌿".repeat(15992) };
  assert.equal(draftProblem(title, "Утро", [writeStep(step)]), "");
  assert.match(draftProblem(title + "!", "Утро", ["Первая"]), /512/);
  assert.match(draftProblem(title, "Утро", ["Первая", writeStep(step) + "!"]), /пункт 2/);
  assert.match(draftProblem(title, "Утро", [""]), /Заполните/);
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

test("equivalent title and copy use a distinct description, not another repetition", () => {
  const idea = { title: "«Куда — пойдём?»", revision: 1, description: "Два маршрута на выбор",
    steps: ["Озеро\nТекст: КУДА\u00a0\nпойдём!"] };
  assert.equal(ideaPreview(idea, "carousel"), idea.description);
  assert.equal(ideaPreview({ ...idea, description: "Куда пойдём" }, "carousel"), "");
  assert.equal(ideaPreview({ ...idea, description: "Куда пойдём" }, "video"), "");
  for (const copy of ["Куда пойдём утром?", "Куда", "Куда пойдём 2", "Куда пойдём +1"]) {
    assert.equal(ideaPreview({ ...idea, steps: [`Парк\nТекст: ${copy}`] }, "carousel"), copy);
  }
});
