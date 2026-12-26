import { useLayoutEffect, useRef, useState } from "react";
import type { Idea } from "../../domain/workbench";
import { readStep, writeStep } from "../scenario";

interface Props {
  idea: Idea;
  locked: boolean;
  saving: boolean;
  cancel: () => void;
  save: (title: string, description: string, steps: string[]) => void;
}

/** Keeps the editable draft stable while new server snapshots arrive. */
export function IdeaEditor({ idea, locked, saving, cancel, save }: Props) {
  const [title, setTitle] = useState(idea.title);
  const [description, setDescription] = useState(idea.description);
  const [steps, setSteps] = useState(() => idea.steps.map((value, key) => ({ key, ...readStep(value, idea.mode) })));
  const next = useRef(steps.length);
  const form = useRef<HTMLFormElement>(null);
  const focusStep = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (focusStep.current === null) return;
    form.current?.querySelector<HTMLTextAreaElement>(`[data-step="${focusStep.current}"]`)?.focus();
    focusStep.current = null;
  }, [steps]);
  const label = idea.mode === "video" ? "Сцена" : "Карточка";
  const limit = idea.mode === "video" ? 100 : 48;
  const complete = title.trim() && description.trim() && steps.length && steps.every((s) => s.text.trim());
  const tooLong = [...title].length > 512 ? "Сократите название до 512 символов." :
    [description, ...steps.map(writeStep)].some((value) => value.length > 32000 && [...value].length > 32000)
      ? "Сократите описание или пункт сценария до 32 000 символов." : "";
  const valid = complete && !tooLong;
  function update(key: number, field: "scene" | "text", value: string) {
    setSteps((items) => items.map((item) => item.key === key ? { ...item, [field]: value } : item));
  }
  return <form ref={form} className="wb-form idea-editor" data-testid="idea-editor" onSubmit={(e) => {
    e.preventDefault();
    if (valid && !locked) save(title.trim(), description.trim(), steps.map((step) => writeStep(step).trim()));
  }}>
    <label className="wb-field">Название<input autoFocus value={title} required data-testid="idea-title-input" disabled={locked}
      onChange={(e) => setTitle(e.target.value)} /></label>
    <label className="wb-field">Описание<textarea rows={3} value={description} required data-testid="idea-description-input"
      disabled={locked} onChange={(e) => setDescription(e.target.value)} /></label>
    {steps.map((step, i) => <div className="idea-edit-step" key={step.key}>
      <label className="wb-field">{label} {i + 1}{step.separator && " · Текст"}
        <textarea data-step={step.key} data-testid="idea-step-input" rows={2} value={step.text}
          required disabled={locked} onChange={(e) => update(step.key, "text", e.target.value)} />
      </label>
      {step.separator && <label className="wb-field">Что в кадре
        <textarea data-testid="idea-scene-input" rows={2} value={step.scene} disabled={locked}
          aria-label={`Что в кадре · ${label} ${i + 1}`} onChange={(e) => update(step.key, "scene", e.target.value)} />
      </label>}
      <button type="button" className="wb-link" disabled={locked || steps.length === 1}
        aria-label={`Убрать ${idea.mode === "video" ? "сцену" : "карточку"} ${i + 1}`} onClick={() => {
          focusStep.current = (steps[i + 1] ?? steps[i - 1]).key;
          setSteps(steps.filter((s) => s.key !== step.key));
        }}>Убрать</button>
    </div>)}
    <div><button type="button" className="wb-secondary" disabled={locked || steps.length >= limit}
      onClick={() => {
        const key = next.current++;
        focusStep.current = key;
        setSteps([...steps, { key, ...readStep("", idea.mode) }]);
      }}>Добавить {idea.mode === "video" ? "сцену" : "карточку"}</button>
      {steps.length >= limit && <p className="wb-help" role="status">Максимум для этого формата — {limit}.</p>}
    </div>
    {!valid && <p className="wb-help" role="status">{tooLong || "Заполните название, описание и текст каждого пункта."}</p>}
    <div className="wb-actions"><button className="wb-primary" data-testid="save-idea"
      disabled={locked || !valid}>Сохранить</button>
      <button type="button" className="wb-link" disabled={saving} onClick={cancel}>Отмена</button></div>
  </form>;
}
