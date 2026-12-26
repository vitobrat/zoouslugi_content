import { Link } from "react-router-dom";
import type { Mode, Mutation, Status } from "../../domain/workbench";
import { paths } from "../paths";
import { publicError } from "../publicError";

const labels = {
  queued: "В очереди", running: "В работе", ready: "Готово", partial: "Частично готово", failed: "Ошибка",
} satisfies Record<Status, string>;
export const modeName = (mode: Mode) => mode === "video" ? "Видео" : "Карусель";
export const numberLabel = (index: number) => String(index).padStart(2, "0");
export const commandNames = {
  generate: "Новая генерация", editIdea: "Изменение идеи", deleteIdea: "Удаление идеи",
  retryIdea: "Повтор идеи", revise: "Переработка идеи", batch: "Заказ серии",
  rename: "Переименование", favorite: "Отметка креатива", message: "Сообщение",
  deleteCreative: "Удаление креатива", retryCreative: "Повтор креатива", restore: "Возврат к оригиналу",
} satisfies Record<Mutation["kind"], string>;

export function StatusChip({ value }: { value: Status }) {
  return <span className={`wb-status wb-status--${value}`} data-status={value}>{labels[value]}</span>;
}

export function Crumbs({ parent, current }: { parent?: { to: string; label: string }; current: string }) {
  return <nav className="wb-crumbs" aria-label="Путь">
    <ol>
      <li><Link to={paths.home}>Генерации</Link></li>
      {parent && <li><Link to={parent.to}>{parent.label}</Link></li>}
      <li aria-current="page">{current}</li>
    </ol>
  </nav>;
}

export function ReadNotice({ error, waiting, retry }: { error?: string; waiting?: boolean; retry: () => void }) {
  if (error) return <div className="wb-alert" role="alert">{publicError(error)} <button type="button" className="wb-link" onClick={retry}>Обновить</button></div>;
  return waiting ? <p className="wb-loading" role="status">Загружаем…</p> : null;
}

export function Download({ file, mode }: { file?: { name: string; url: string }; mode: Mode }) {
  return file ? <a href={file.url} download={file.name} className="wb-download" data-testid="download">
    <span aria-hidden="true">↓</span> {mode === "video" ? "Скачать MP4" : "Скачать ZIP"}
  </a> : null;
}
