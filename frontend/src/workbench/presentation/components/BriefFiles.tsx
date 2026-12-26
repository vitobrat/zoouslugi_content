import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { addFiles, fileSize } from "../brief";

export interface Selection {
  files: readonly File[];
  error: string;
}

/** Share one validation and recovery path between picker and drop. */
export function BriefFiles({ selection, change, disabled }: {
  selection: Selection; change: (next: Selection) => void; disabled: boolean;
}) {
  const { files, error } = selection;
  const picker = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const removed = useRef<number | null>(null);
  const [drag, setDrag] = useState(false);
  useEffect(() => {
    // Missing the drop zone must not navigate away from an unfinished brief.
    function preventNavigation(event: DragEvent) {
      if (!event.dataTransfer?.types.includes("Files")) return;
      event.preventDefault();
      if (event.target !== picker.current) event.dataTransfer.dropEffect = "none";
      if (event.type === "drop") setDrag(false);
    }
    window.addEventListener("dragover", preventNavigation);
    window.addEventListener("drop", preventNavigation);
    return () => {
      window.removeEventListener("dragover", preventNavigation);
      window.removeEventListener("drop", preventNavigation);
    };
  }, []);
  useLayoutEffect(() => {
    if (removed.current === null) return;
    const buttons = list.current?.querySelectorAll("button");
    (buttons?.[Math.min(removed.current, files.length - 1)] ?? picker.current)?.focus();
    removed.current = null;
  }, [files]);
  function append(incoming: FileList | null) {
    if (!disabled && incoming?.length) change(addFiles(files, Array.from(incoming)));
  }
  return <div className="brief-files">
    <label className={`brief-picker${drag ? " is-over" : ""}`}
      onDragOver={(event) => {
        if (!event.dataTransfer.types.includes("Files")) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = disabled ? "none" : "copy";
        setDrag(!disabled);
      }}
      onDragLeave={() => setDrag(false)}
      onDrop={(event) => { event.preventDefault(); setDrag(false); append(event.dataTransfer.files); }}>
      <input type="file" multiple ref={picker} data-testid="source-files" disabled={disabled}
        aria-describedby="brief-file-info" onChange={(event) => {
          append(event.target.files);
          event.target.value = "";
        }} />
      <span>{drag ? "Отпустите файлы" : "Прикрепить файлы"}</span>
      <small id="brief-file-info" role="status">{files.length
        ? `${files.length} из 8 · ${fileSize(files.reduce((sum, file) => sum + file.size, 0))} из 32 МиБ`
        : "До 8 файлов · всего до 32 МиБ"}</small>
    </label>
    {error && <div role="alert" className="wb-alert">{error} Новые файлы не добавлены. Выберите другие или
      {" "}<button type="button" className="wb-link" disabled={disabled} data-testid="continue-without-files"
        onClick={() => { change({ files, error: "" }); picker.current?.focus(); }}>
        {files.length ? "оставьте прежний список" : "продолжите без вложений"}
      </button></div>}
    {files.length > 0 && <ul className="wb-files" ref={list}>{files.map((file, i) => <li key={`${i}:${file.name}`}>
      <span><bdi>{file.name}</bdi> · {fileSize(file.size)}</span>
      <button type="button" className="wb-link" disabled={disabled} aria-label={`Убрать ${file.name}, файл ${i + 1} из ${files.length}`}
        onClick={() => {
          removed.current = i;
          change({ files: files.filter((_, n) => n !== i), error });
        }}>Убрать</button>
    </li>)}</ul>}
  </div>;
}
