import { useState } from "react";
import { useNavigate } from "react-router-dom";
import type { CodexSelection, Mode } from "../../domain/workbench";
import { briefProblem, modelChoice } from "../brief";
import { BriefFiles, type Selection } from "../components/BriefFiles";
import { useCommands } from "../Commands";
import { paths } from "../paths";
import { RuntimeNotice } from "../RuntimeNotice";
import { Crumbs, modeName } from "../components/Common";
import { useSnapshot } from "../hooks";
import { CountSelector } from "../components/CountSelector";

const preference = "pi-studio.codex";
const efforts: Record<string, string> = {
  off: "Отключены", low: "Низкий", medium: "Средний", high: "Высокий", xhigh: "Очень высокий", max: "Максимальный",
};
function remembered(): CodexSelection | undefined {
  try { return JSON.parse(localStorage.getItem(preference) ?? "null") ?? undefined; }
  catch { return undefined; }
}

/** Collects source files with the brief and creates text ideas before any rendering. */
export function NewGeneration() {
  const navigate = useNavigate();
  const [mode, setMode] = useState<Mode>("carousel");
  const [ideaCount, setIdeaCount] = useState(10);
  const [planStyles, setPlanStyles] = useState(false);
  const { data: catalog, error, refresh } = useSnapshot("codex", "", false);
  const [choice, setChoice] = useState(remembered);
  const codex = catalog && modelChoice(catalog, choice);
  function choose(next: CodexSelection) {
    setChoice(next);
    try { localStorage.setItem(preference, JSON.stringify(next)); } catch { /* Optional preference. */ }
  }
  const [text, setText] = useState("");
  const [selection, setSelection] = useState<Selection>({ files: [], error: "" });
  const problem = briefProblem(text);
  const commands = useCommands(paths.newGeneration, (r) => { void navigate(paths.generation(r.id), { replace: true }); }, ({ command }) => {
    if (command.kind === "generate") {
      setMode(command.mode);
      setIdeaCount(command.ideaCount ?? 10);
      setPlanStyles(command.planStyles ?? false);
      setChoice(command.codex);
      setText(command.text);
      setSelection({ files: command.files, error: "" });
    }
  });
  const locked = commands.locked("generate", "new");
  const ready = codex && !locked && !problem && !selection.error;
  return <div className="wb brief">
    <div className="brief-heading"><Crumbs current="Новая генерация" />
      <h1>Новая генерация</h1></div>
    <RuntimeNotice />
    {commands.feedback}
    <form className="brief-layout" onSubmit={(event) => {
      event.preventDefault();
      if (ready && codex) void commands.send({ kind: "generate", mode, text: text.trim(), files: selection.files, ideaCount, planStyles, codex });
    }}>
      <div className="wb-panel wb-form brief-content">
        <label className="wb-field">Бриф
          <textarea data-testid="brief-input" rows={4} required value={text} disabled={locked}
            aria-invalid={Boolean(text && problem)} aria-describedby={text && problem ? "brief-problem" : undefined}
            placeholder="О чём, для кого и зачем?"
            onChange={(e) => setText(e.target.value)} />
        </label>
        {text && problem && <p id="brief-problem" role="alert" className="wb-alert">{problem}</p>}
        <BriefFiles selection={selection} change={setSelection} disabled={locked} />
      </div>
      <div className="wb-panel wb-form brief-settings">
      <div className="brief-options">
        <fieldset className="wb-formats" disabled={locked}><legend>Формат</legend>
          <div className="format-options">{(["carousel", "video"] as const).map((value) => <label key={value}>
            <input type="radio" name="mode" className="visually-hidden" data-testid={`mode-${value}`}
              checked={mode === value} onChange={() => setMode(value)} /><span>{modeName(value)}</span>
          </label>)}</div>
        </fieldset>
        <CountSelector label="Количество идей" maximum={10} value={ideaCount} disabled={locked} onChange={setIdeaCount} />
      </div>
      <label className="brief-styles"><input type="checkbox" checked={planStyles} disabled={locked}
        onChange={(e) => setPlanStyles(e.target.checked)} />
        Разные стили для исполнений одной&nbsp;идеи</label>
      {error ? <div role="alert" className="wb-alert">Не удалось загрузить список моделей.
        {" "}<button type="button" className="wb-link" onClick={refresh}>Обновить</button>
      </div> : !catalog && <p className="wb-loading" role="status">Загружаем модели…</p>}
      {catalog && codex && <details className="wb-codex" data-testid="model-settings">
        <summary>Модель и уровень рассуждения</summary>
        <fieldset className="wb-formats" disabled={locked}>
          <legend>Настройки Codex</legend>
          <div className="wb-codex-fields">
            <label className="wb-field">Модель
              <select data-testid="codex-model" value={codex.model} onChange={(e) => {
                choose(modelChoice(catalog, { model: e.target.value, thinking: codex.thinking }));
              }}>
                {Object.keys(catalog.models).map((id) => <option key={id} value={id}>
                  {id.replace(/^gpt-/, "GPT-").replace(/-([a-z])([a-z]+)$/, (_, first, rest) => ` ${first.toUpperCase()}${rest}`)}
                </option>)}
              </select>
            </label>
            <label className="wb-field">Уровень рассуждения
              <select data-testid="codex-thinking" value={codex.thinking} onChange={(e) => choose({ model: codex.model, thinking: e.target.value })}>
                {catalog.models[codex.model].map((level) => <option key={level} value={level}>{efforts[level] ?? level}</option>)}
              </select>
            </label>
          </div>
          <p className="wb-help">Для всех идей, исполнений и правок по этому брифу. Браузер запомнит выбор.</p>
        </fieldset>
      </details>}
      <button className="wb-primary brief-submit" data-testid="submit-generation" disabled={!ready}>
        Предложить {ideaCount} {ideaCount === 1 ? "идею" : ideaCount <= 4 ? "идеи" : "идей"} <span aria-hidden="true">→</span>
      </button>
      </div>
    </form>
  </div>;
}
