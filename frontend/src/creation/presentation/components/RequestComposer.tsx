import { useRef, useState, type DragEvent, type RefObject } from "react";
import type { RequestMode } from "../../domain/model/submit-request.command";
import { formatFileSize } from "../format";

interface RequestComposerProps {
  text: string;
  mode: RequestMode;
  files: readonly File[];
  restoredAttachmentNames: readonly string[];
  inputLocked: boolean;
  uploadsLocked: boolean;
  canSubmit: boolean;
  sending: boolean;
  preparingVideo: boolean;
  hasPending: boolean;
  validationError: string;
  inputRef: RefObject<HTMLTextAreaElement | null>;
  onTextChanged: (text: string) => void;
  onModeChanged: (mode: RequestMode) => void;
  onFilesAdded: (files: readonly File[]) => void;
  onFileRemoved: (index: number) => void;
  onSubmitted: () => void;
  onNewDraft: () => void;
}

/** Reports form intent only; validation and idempotent submission belong to the store. */
export function RequestComposer({
  text, mode, files, restoredAttachmentNames, inputLocked, uploadsLocked, canSubmit,
  sending, preparingVideo, hasPending, validationError, inputRef,
  onTextChanged, onModeChanged, onFilesAdded, onFileRemoved, onSubmitted, onNewDraft,
}: RequestComposerProps) {
  const [dragging, setDragging] = useState(false);
  const dragDepth = useRef(0);
  const isVideo = mode === "video";
  const submitLabel = sending
    ? "Отправляем…"
    : preparingVideo
      ? "Прикрепляем карточки…"
      : hasPending ? "Проверить и повторить отправку" : "Отправить в Pi";
  const showRestoredHint = restoredAttachmentNames.length > 0;

  function containsFiles(event: DragEvent<HTMLFormElement>): boolean {
    return Array.from(event.dataTransfer.types).includes("Files");
  }

  return (
    <form
      id="request-form"
      className={`composer panel${dragging ? " composer--dragging" : ""}`}
      aria-label="Новый запрос для Pi"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmitted();
      }}
      onDragEnter={(event) => {
        if (!containsFiles(event)) return;
        event.preventDefault();
        dragDepth.current += 1;
        if (!uploadsLocked) setDragging(true);
      }}
      onDragLeave={(event) => {
        event.preventDefault();
        dragDepth.current = Math.max(0, dragDepth.current - 1);
        if (dragDepth.current === 0) setDragging(false);
      }}
      onDragOver={(event) => {
        if (containsFiles(event)) event.preventDefault();
      }}
      onDrop={(event) => {
        if (!containsFiles(event)) return;
        event.preventDefault();
        dragDepth.current = 0;
        setDragging(false);
        if (!uploadsLocked) onFilesAdded(Array.from(event.dataTransfer.files));
      }}
    >
      <label className="field-label" htmlFor="prompt">Запрос для Pi</label>
      <textarea
        ref={inputRef}
        id="prompt"
        name="prompt"
        required
        maxLength={32000}
        rows={5}
        placeholder="Например: сделай карусель для специалистов, чтобы они зарегистрировались на ЗооУслугах"
        value={text}
        disabled={inputLocked}
        aria-describedby="request-hint"
        onChange={(event) => onTextChanged(event.target.value)}
      />
      <div className="format-row">
        <p id="request-hint" className="muted small">
          Опишите задачу. Pi подготовит ответ или готовые материалы.
        </p>
        <label className="video-toggle">
          <input
            id="mode"
            type="checkbox"
            role="switch"
            checked={isVideo}
            disabled={inputLocked}
            onChange={(event) => onModeChanged(event.target.checked ? "video" : "auto")}
          />
          <span className="toggle-track" aria-hidden="true"><span /></span>
          <span>Видео / Reel <span className="muted small">MP4</span></span>
        </label>
      </div>
      <div className="uploads">
        <div className="upload-heading">
          <label htmlFor="uploads" className="field-label">Прикрепить файлы</label>
          <span className="muted small">{files.length} / 8</span>
        </div>
        <input
          id="uploads"
          name="files"
          type="file"
          multiple
          disabled={uploadsLocked}
          aria-describedby="upload-hint"
          onChange={(event) => {
            if (event.currentTarget.files) onFilesAdded(Array.from(event.currentTarget.files));
            event.currentTarget.value = "";
          }}
        />
        <p id="upload-hint" className="muted small">
          Выберите или перетащите до 8 файлов, всего до 32 МиБ.
        </p>
        {files.length > 0 && (
          <ul className="picked-files">
            {files.map((file, index) => (
              <li key={`${index}-${file.name}`}>
                <span className="file-name">{file.name}</span>
                <span className="muted small">{formatFileSize(file.size)}</span>
                <button
                  type="button"
                  className="button-quiet"
                  disabled={uploadsLocked}
                  aria-label={`Убрать ${file.name}`}
                  onClick={() => onFileRemoved(index)}
                >Убрать</button>
              </li>
            ))}
          </ul>
        )}
        {showRestoredHint && (
          <p className="hint small">
            Если запрос не появился в истории, выберите исходные вложения заново в том же порядке:{" "}
            {restoredAttachmentNames.join(", ")}. Браузер не сохраняет сами файлы после перезагрузки.
          </p>
        )}
      </div>
      {hasPending && (
        <p className="hint small">
          Проверяем предыдущую отправку. Текст и режим сохранены. Повтор использует тот же идентификатор,
          а не создаёт ещё одну работу.
          {" "}<button type="button" className="button-quiet" disabled={sending} onClick={onNewDraft}>
            Начать новый черновик
          </button>
        </p>
      )}
      {validationError && <p className="error-message" role="alert">{validationError}</p>}
      <div className="submit-row">
        <button id="submit" className="button-primary" type="submit" disabled={!canSubmit}>
          {submitLabel}<span aria-hidden="true">↗</span>
        </button>
        <span className="muted small">Один запрос — один результат</span>
      </div>
      {dragging && <div className="drop-indicator" aria-hidden="true">Прикрепить файлы к запросу</div>}
    </form>
  );
}
