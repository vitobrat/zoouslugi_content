import { useState } from "react";
import { useNavigate } from "react-router-dom";
import type { CodexSelection, Mode } from "../../domain/workbench";
import { AttachmentPolicy } from "../../../creation/domain/model/attachment-policy";
import { useCommands } from "../Commands";
import { paths } from "../paths";
import { RuntimeNotice } from "../RuntimeNotice";
import { Crumbs, modeName, ReadNotice } from "../components/Common";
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
  const codex = choice && catalog && Object.hasOwn(catalog.models, choice.model)
    && catalog.models[choice.model].includes(choice.thinking) ? choice : catalog?.default;
  function choose(next: CodexSelection) {
    setChoice(next);
    try { localStorage.setItem(preference, JSON.stringify(next)); } catch { /* Optional preference. */ }
  }
  const [text, setText] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [fileError, setFileError] = useState("");
  const commands = useCommands(paths.newGeneration, (r) => { void navigate(paths.generation(r.id), { replace: true }); }, ({ command }) => {
    if (command.kind === "generate") {
      setMode(command.mode);
      setIdeaCount(command.ideaCount ?? 10);
      setPlanStyles(command.planStyles ?? false);
      setChoice(command.codex);
      setText(command.text);
      setFiles([...command.files]);
      setFileError("");
    }
  });
  const locked = commands.locked("generate", "new");
  return <div className="wb wb-narrow"><Crumbs current="Новая генерация" />
    <div className="wb-head"><div><p className="eyebrow">Бриф</p><h1>Новая генерация</h1>
      <p className="wb-sub">Выберите, сколько идей предложить по брифу. Для любой из них можно отдельно заказать карусели или видео.</p></div></div>
    <RuntimeNotice />
    {commands.feedback}
    <form className="wb-panel wb-form" onSubmit={(event) => {
      event.preventDefault();
      if (codex && text.trim() && !locked && !fileError) void commands.send({ kind: "generate", mode, text: text.trim(), files, ideaCount, planStyles, codex });
    }}>
      <fieldset className="wb-formats" disabled={locked}><legend>Формат</legend>
        <div className="format-options">{(["carousel", "video"] as const).map((value) => <label key={value}>
          <input type="radio" name="mode" className="visually-hidden" data-testid={`mode-${value}`}
            checked={mode === value} onChange={() => setMode(value)} /><span>{modeName(value)}</span>
        </label>)}</div></fieldset>
      <CountSelector label="Количество идей" maximum={10} value={ideaCount} disabled={locked} onChange={setIdeaCount} />
      <ReadNotice error={error} waiting={!catalog} retry={refresh} />
      {catalog && codex && <fieldset className="wb-formats wb-codex" disabled={locked}>
        <legend>Подписка Codex</legend>
        <div className="wb-codex-fields">
          <label className="wb-field">Модель
            <select data-testid="codex-model" value={codex.model} onChange={(e) => {
              const model = e.target.value;
              choose({ model, thinking: catalog.models[model].includes(codex.thinking) ? codex.thinking : catalog.default.thinking });
            }}>
              {Object.keys(catalog.models).map((id) => <option key={id} value={id}>
                {id.replace(/^gpt-/, "GPT-").replace(/-([a-z])([a-z]+)$/, (_, first, rest) => ` ${first.toUpperCase()}${rest}`)}
              </option>)}
            </select>
          </label>
          <label className="wb-field">Уровень рассуждения
            <select data-testid="codex-thinking" value={codex.thinking} onChange={(e) => choose({ model: codex.model, thinking: e.target.value })}>
              {catalog.models[codex.model].map((level) => <option key={level} value={level}>{efforts[level]} · {level}</option>)}
            </select>
          </label>
        </div>
        <p className="wb-help">Для всех идей, исполнений и правок этого брифа. Выбор запомнится в этом браузере.</p>
      </fieldset>}
      <p className="wb-help">Каждый автор сначала сравнит публикации по вашей задаче и отклику аудитории, затем предложит идею для ЗооУслуг.</p>
      <label><input type="checkbox" checked={planStyles} disabled={locked} onChange={(e) => setPlanStyles(e.target.checked)} />
        {" "}Планировать разные стили для исполнений выбранной идеи</label>
      <label className="wb-field">Бриф<textarea data-testid="brief-input" rows={5} required value={text} disabled={locked}
        placeholder="Кого хотим заинтересовать, о чём рассказать и к какому действию подвести?"
        onChange={(e) => setText(e.target.value)} /></label>
      <label className="wb-field">Исходники <small>Необязательно · до 8 файлов, всего до 32 МиБ</small>
        <input type="file" multiple data-testid="source-files" disabled={locked} onChange={(e) => {
          const next = [...files, ...Array.from(e.target.files ?? [])];
          const problem = AttachmentPolicy.validate(next);
          setFileError(problem || "");
          setFiles(problem ? [] : next);
          e.target.value = "";
        }} /></label>
      {fileError && <div className="wb-alert" role="alert">{fileError} Выбор сброшен. Выберите файлы заново или
        {" "}<button type="button" className="wb-link" data-testid="continue-without-files"
          onClick={() => setFileError("")}>продолжите без вложений</button>.</div>}
      {files.length > 0 && <ul className="wb-files">{files.map((file, i) => <li key={`${i}:${file.name}`}>
        <span>{file.name}</span><button type="button" className="wb-link" disabled={locked} aria-label={`Убрать ${file.name}`}
          onClick={() => { setFiles(files.filter((_, n) => n !== i)); setFileError(""); }}>Убрать</button></li>)}</ul>}
      <div><button className="wb-primary" data-testid="submit-generation" disabled={!codex || locked || !text.trim() || Boolean(fileError)}>
        Предложить {ideaCount} {ideaCount === 1 ? "идею" : ideaCount <= 4 ? "идеи" : "идей"} <span aria-hidden="true">→</span></button></div>
    </form>
  </div>;
}
