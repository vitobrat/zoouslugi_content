import { useState } from "react";
import type { Idea } from "../../domain/workbench";

interface Props {
  idea: Idea;
  locked: boolean;
  cancel: () => void;
  save: (title: string, description: string, steps: string[]) => void;
}

/** Keeps the editable draft stable while new server snapshots arrive. */
export function IdeaEditor({ idea, locked, cancel, save }: Props) {
  const [title, setTitle] = useState(idea.title);
  const [description, setDescription] = useState(idea.description);
  const [steps, setSteps] = useState(() => idea.steps.map((text, i) => ({ key: String(i), text })));
  const label = idea.mode === "video" ? "Сцена" : "Карточка";
  return <form className="wb-form" data-testid="idea-editor" onSubmit={(e) => {
    e.preventDefault();
    save(title.trim(), description.trim(), steps.map((step) => step.text.trim()));
  }}>
    <label className="wb-field">Название<input value={title} required data-testid="idea-title-input" disabled={locked}
      onChange={(e) => setTitle(e.target.value)} /></label>
    <label className="wb-field">Описание<textarea rows={3} value={description} required data-testid="idea-description-input"
      disabled={locked} onChange={(e) => setDescription(e.target.value)} /></label>
    {steps.map((step, i) => <div key={step.key}><label className="wb-field">{label} {i + 1}
      <textarea data-testid="idea-step-input" rows={2} value={step.text} required disabled={locked}
        onChange={(e) => setSteps(steps.map((s, j) => i === j ? { ...s, text: e.target.value } : s))} /></label>
      <button type="button" className="wb-link" disabled={locked || steps.length === 1}
        onClick={() => setSteps(steps.filter((_, n) => n !== i))}>Убрать пункт</button></div>)}
    <div><button type="button" className="wb-secondary" disabled={locked}
      onClick={() => setSteps([...steps, { key: crypto.randomUUID(), text: "" }])}>Добавить пункт</button></div>
    <div className="wb-actions"><button className="wb-primary" data-testid="save-idea"
      disabled={locked || !title.trim() || !description.trim() || !steps.length || steps.some((s) => !s.text.trim())}>Сохранить</button>
      <button type="button" className="wb-link" onClick={cancel}>Отмена</button></div>
  </form>;
}
