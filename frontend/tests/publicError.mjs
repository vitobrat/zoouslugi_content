import assert from "node:assert/strict";
import test from "node:test";
import { publicError } from "../src/workbench/presentation/publicError.ts";

test("keeps actionable feedback without copying technical details", () => {
  for (const text of [
    "Работа не найдена. Возможно, её удалили.",
    "Не удалось связаться со студией.",
    "В другой вкладке уже обработано это действие. Проверьте обновлённые данные перед новой отправкой.",
  ]) assert.equal(publicError(text), text);
  assert.match(publicError("Редакция идеи изменилась. debug: 42"), /актуальным сценарием/);
  assert.match(publicError("Студия вернула ошибку 413."), /32 МиБ/);
  assert.match(publicError("Не удалось открыть журнал отправок. Для безопасной отправки нужен современный браузер с HTTPS или localhost."), /защищённому/);
  assert.match(publicError("Не удалось открыть журнал отправок. Недоступно хранилище"), /локальному хранилищу/);
  assert.match(publicError("Codex · запрос №4 · HTTP 429. OpenAI ограничил частоту запросов. Рекомендованная пауза: 60 с."),
    /лимит.*60 с\./);
});

test("does not leak unknown input, including mixed or multiline responses", () => {
  for (const text of [
    "Не удалось связаться со студией.\nSECRET",
    "direction: SECRET, image_generate",
    "Codex · HTTP 401. Проверьте вход Pi в openai-codex через /login. SECRET",
    "Планировщик не вернул подсказку для каждой заказанной позиции. SECRET",
    "Проверьте бриф и вложения. SECRET",
  ]) {
    const result = publicError(text);
    assert.ok(result.length);
    assert.doesNotMatch(result, /SECRET|Планировщик|HTTP|direction|Codex|image_generate/i);
  }
});
