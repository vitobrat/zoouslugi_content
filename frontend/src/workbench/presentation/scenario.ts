import type { IdeaRow, Mode } from "../domain/workbench";

interface Step {
  text: string;
  scene: string;
  separator: string;
}

/** Split only the explicit carousel marker. Keep the original delimiter for edits. */
export function readStep(value: string, mode: Mode): Step {
  const marker = mode === "carousel" && /\r?\n[ \t]*Текст:[ \t]*/u.exec(value);
  if (marker) {
    const scene = value.slice(0, marker.index);
    const text = value.slice(marker.index + marker[0].length);
    if (text.trim() && scene.trim()) return { text, scene, separator: marker[0] };
  }
  return { text: value, scene: "", separator: "" };
}

/** Preserve every unedited part when sending the API's single string per step. */
export function writeStep(step: Step) {
  if (step.separator && !step.text.trim()) return step.scene;
  return step.scene.trim() ? step.scene + step.separator + step.text : step.text;
}

/** Check the complete values to be sent, counting Unicode code points. */
export function draftProblem(title: string, description: string, steps: string[]) {
  if (!title || !description || !steps.length || steps.some((step) => !step)) {
    return "Заполните название, описание и каждый пункт сценария.";
  }
  if (Array.from(title).length > 512) return "Сократите название до 512 символов.";
  const tooLong = (value: string) => value.length > 32000 && Array.from(value).length > 32000;
  if (tooLong(description)) return "Сократите описание до 32 000 символов.";
  const index = steps.findIndex(tooLong);
  return index < 0 ? "" : `Сократите пункт ${index + 1} до 32 000 символов.`;
}

/** Never use a planner's working title as an authored idea. */
export function ideaHeading(idea: IdeaRow) {
  if (idea.planningCount) return idea.status === "failed" ? "Не удалось подготовить идеи" : "Готовим идеи";
  return (idea.revision && idea.title) || `Идея ${idea.slot}`;
}

/** Ignore typography, but never treat a shared prefix as the entire title. */
function comparisonKey(value: string) {
  return value.normalize("NFC").toLocaleLowerCase("ru").replace(/[\p{P}\s]+/gu, "");
}

/** Skip repeated cover lines while keeping distinct editorial context. */
export function ideaPreview(idea: IdeaRow, mode: Mode) {
  if (!idea.revision || idea.planningCount) return "";
  const first = readStep(idea.steps[0] ?? "", mode);
  const title = comparisonKey(idea.title);
  const distinct = (text: string) => title ? comparisonKey(text) !== title : text !== idea.title;
  if (first.separator && distinct(first.text)) return first.text;
  return distinct(idea.description) ? idea.description : "";
}
