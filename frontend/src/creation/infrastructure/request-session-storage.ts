import { SubmitRequestCommand, type RequestMode } from "../domain/model/submit-request.command";

/** A durable key binds an uncertain HTTP attempt to its original immutable intent. */
export interface PendingSubmission {
  readonly requestId: string;
  readonly command: SubmitRequestCommand;
}

export interface SavedDraft {
  readonly text: string;
  readonly mode: RequestMode;
  readonly attachmentNames: readonly string[];
}

const pendingKey = "pi-content-studio.pending.v1";
const draftKey = "pi-content-studio.draft.v1";
const selectionKey = "pi-content-studio.selection.v1";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

/** Persistence failures must not silently discard the idempotency key before POST. */
export class RequestSessionStorage {
  readPending(): PendingSubmission | null {
    const raw = sessionStorage.getItem(pendingKey);
    if (!raw) return null;
    const value: unknown = JSON.parse(raw);
    if (!isRecord(value) || typeof value.requestId !== "string"
      || !/^[0-9a-f-]{36}$/iu.test(value.requestId)
      || typeof value.text !== "string"
      || (value.mode !== "auto" && value.mode !== "video" && value.mode !== "carousel")
      || !Array.isArray(value.fingerprints)) {
      throw new Error("Не удалось прочитать сохранённую попытку отправки. Не отправляем запрос повторно.");
    }
    const fingerprints = value.fingerprints.map((item: unknown) => {
      if (!isRecord(item) || typeof item.name !== "string" || typeof item.sha256 !== "string") {
        throw new Error("Повреждены сведения о вложениях сохранённого запроса.");
      }
      return { name: item.name, sha256: item.sha256 };
    });
    return {
      requestId: value.requestId,
      command: new SubmitRequestCommand({ text: value.text, mode: value.mode, fingerprints }),
    };
  }

  writePending(pending: PendingSubmission): void {
    sessionStorage.setItem(pendingKey, JSON.stringify({
      requestId: pending.requestId,
      text: pending.command.text,
      mode: pending.command.mode,
      fingerprints: pending.command.fingerprints,
    }));
  }

  clearPending(): void {
    sessionStorage.removeItem(pendingKey);
  }

  readDraft(): SavedDraft {
    const raw = sessionStorage.getItem(draftKey);
    const value: unknown = raw ? JSON.parse(raw) : null;
    if (!isRecord(value)) return { text: "", mode: "carousel", attachmentNames: [] };
    return {
      text: typeof value.text === "string" ? value.text : "",
      mode: value.mode === "video" ? "video" : "carousel",
      attachmentNames: Array.isArray(value.attachmentNames)
        ? value.attachmentNames.filter((name): name is string => typeof name === "string")
        : [],
    };
  }

  writeDraft(draft: SavedDraft): void {
    sessionStorage.setItem(draftKey, JSON.stringify(draft));
  }

  readSelection(): string {
    return sessionStorage.getItem(selectionKey) || "";
  }

  writeSelection(requestId: string): void {
    sessionStorage.setItem(selectionKey, requestId);
  }
}
