import { AttachmentPolicy } from "../../creation/domain/model/attachment-policy.ts";
import type { CodexCatalog, CodexSelection } from "../domain/workbench";

/** Match the server's Unicode character count without truncating pasted drafts. */
export function briefProblem(text: string) {
  const trimmed = text.trim();
  if (!trimmed) return "Опишите задачу в брифе.";
  const extra = Array.from(trimmed).length - 32000;
  return extra > 0 ? `В брифе помещается 32 000 знаков. Уберите ещё ${extra}.` : "";
}

/** Keep the preferred level when possible, never send a level absent from this model. */
export function modelChoice(catalog: CodexCatalog, choice?: CodexSelection) {
  if (!choice || !Object.hasOwn(catalog.models, choice.model)) return catalog.default;
  const levels = catalog.models[choice.model];
  const thinking = [choice.thinking, catalog.default.thinking].find((level) => levels.includes(level));
  return { model: choice.model, thinking: thinking ?? levels[0] };
}

/** Treat an incoming selection as a unit so the existing list survives rejection. */
export function addFiles(files: readonly File[], incoming: readonly File[]) {
  const next = [...files, ...incoming];
  const error = AttachmentPolicy.validate(next) || (incoming.some(({ name }) =>
    name !== name.trim() || name.startsWith(".") || /[\\/]|[\p{C}\p{Z}]/u.test(name.replaceAll(" ", "")))
    ? "Проверьте имена файлов: уберите точку в начале, пробелы по краям, разделители пути и скрытые символы." : "");
  return { files: error ? files : next, error };
}

/** Use small units for common text and CSV attachments. */
export function fileSize(bytes: number) {
  if (bytes < 1024) return `${bytes} Б`;
  const mib = bytes >= 1024 ** 2;
  return `${(bytes / (mib ? 1024 ** 2 : 1024)).toLocaleString("ru", { maximumFractionDigits: 2 })} ${mib ? "МиБ" : "КиБ"}`;
}
