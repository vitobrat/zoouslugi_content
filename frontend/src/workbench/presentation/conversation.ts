import type { ChatMessage } from "../domain/workbench";

const internal = /\b(?:image_generate|tool_call|session_id|system_prompt)\b|^\s*(?:#{1,6}\s*)?(?:direction|prompt|план генерации|подсказка автору|визуальное решение|технические данные|служебная информация)\s*:|^\s*```(?:json|xml)|^\s*[{[]\s*"/iu;

/** Project only final replies and the user's own turns. Never rewrite a draft. */
export function conversation(messages: readonly ChatMessage[]): ChatMessage[] {
  return messages.flatMap((message) => {
    if (message.role === "user") return [message];
    if (message.role !== "assistant" || message.status !== "ready") return [];
    const lines = message.text.split("\n");
    const end = lines.findIndex((line) => internal.test(line));
    const text = end < 0 ? message.text : lines.slice(0, end).join("\n").trimEnd();
    return text.trim() ? [{ ...message, text }] : [];
  });
}
