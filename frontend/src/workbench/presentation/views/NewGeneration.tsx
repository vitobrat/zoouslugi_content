import { useState } from "react";
import { useNavigate } from "react-router-dom";
import type { Mode } from "../../domain/workbench";
import { AttachmentPolicy } from "../../../creation/domain/model/attachment-policy";
import { useCommands } from "../Commands";
import { paths } from "../paths";
import { RuntimeNotice } from "../RuntimeNotice";
import { Crumbs, modeName } from "../components/Common";

/** Collects source files with the brief and creates text ideas before any rendering. */
export function NewGeneration() {
  const navigate = useNavigate();
  const [mode, setMode] = useState<Mode>("carousel");
  const [text, setText] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [fileError, setFileError] = useState("");
  const commands = useCommands(paths.newGeneration, (r) => { void navigate(paths.generation(r.id), { replace: true }); }, ({ command }) => {
    if (command.kind === "generate") {
      setMode(command.mode);
      setText(command.text);
      setFiles([...command.files]);
      setFileError("");
    }
  });
  const locked = commands.locked("generate", "new");
  return <div className="wb wb-narrow"><Crumbs current="Новая генерация" />
    <div className="wb-head"><div><p className="eyebrow">Бриф</p><h1>Новая генерация</h1>
      <p className="wb-sub">Сначала — десять текстовых идей. Материалы можно заказать отдельно для любой из них.</p></div></div>
    <RuntimeNotice />
    {commands.feedback}
    <form className="wb-panel wb-form" onSubmit={(event) => {
      event.preventDefault();
      if (text.trim() && !locked && !fileError) void commands.send({ kind: "generate", mode, text: text.trim(), files });
    }}>
      <fieldset className="wb-formats" disabled={locked}><legend>Формат</legend>
        <div className="format-options">{(["carousel", "video"] as const).map((value) => <label key={value}>
          <input type="radio" name="mode" className="visually-hidden" data-testid={`mode-${value}`}
            checked={mode === value} onChange={() => setMode(value)} /><span>{modeName(value)}</span>
        </label>)}</div></fieldset>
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
      <div><button className="wb-primary" data-testid="submit-generation" disabled={locked || !text.trim() || Boolean(fileError)}>
        Предложить 10 идей <span aria-hidden="true">→</span></button></div>
    </form>
  </div>;
}
