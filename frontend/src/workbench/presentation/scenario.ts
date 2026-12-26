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
  return step.scene.trim() ? step.scene + step.separator + step.text : step.text;
}

/** Never use a planner's working title as an authored idea. */
export function ideaHeading(idea: IdeaRow) {
  if (idea.planningCount) return idea.status === "failed" ? "Не удалось подготовить идеи" : "Готовим идеи";
  return (idea.revision && idea.title) || `Идея ${idea.slot}`;
}

/** Prefer the opening line of a carousel over a technical description of its cover. */
export function ideaPreview(idea: IdeaRow, mode: Mode) {
  if (!idea.revision || idea.planningCount) return "";
  const first = readStep(idea.steps[0] ?? "", mode);
  return first.separator ? first.text : idea.description;
}
