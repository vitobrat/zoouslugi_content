import assert from "node:assert/strict";
import test from "node:test";
import { conversation } from "../src/workbench/presentation/conversation.ts";

const turn = (role, text, status = "ready") => Object.freeze({ role, text, status });

test("preserves user text literally, even if it quotes internal terms or has failed", () => {
  const turns = ["queued", "running", "failed", "ready"].map((status) =>
    turn("user", "Не пиши image_generate.\nПлан генерации: убрать\n\nСпасибо!", status));
  assert.deepEqual(conversation(Object.freeze(turns)), turns);
});

test("keeps published replies in order and excludes logs, raw responses and pending output", () => {
  const question = turn("user", "Что в конце?");
  const answer = turn("assistant", "Ответ: финальная карточка.\nМожно изменить её текст.");
  assert.deepEqual(conversation([
    turn("system", "Инструкция"), question, turn("tool", "Артефакт"),
    turn("assistant", "Визуальное решение: скрытая инструкция"),
    turn("assistant", "Вызов image_generate"), turn("assistant", JSON.stringify({ result: "draft" })),
    turn("assistant", "Проверяю", "running"), answer,
  ]), [question, answer]);
});

test("keeps the answer preceding a diagnostic appendix without modifying the persisted message", () => {
  const text = "На обложке мост.\nДальше парк.";
  const source = turn("assistant", `${text}\n\nТехнические данные:\nimage_generate\nне для экрана`);
  assert.deepEqual(conversation([source]), [turn("assistant", text)]);
});
