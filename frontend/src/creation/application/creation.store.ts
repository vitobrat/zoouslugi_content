import { create } from "zustand";
import { AttachmentPolicy } from "../domain/model/attachment-policy";
import type { ContentRequest } from "../domain/model/content-request.entity";
import type { RequestSummary } from "../domain/model/request-summary.entity";
import { SubmitRequestCommand, type RequestMode } from "../domain/model/submit-request.command";
import { BrowserAttachments } from "../infrastructure/browser-attachments";
import { RequestAssembler } from "../infrastructure/request.assembler";
import { RequestSessionStorage, type PendingSubmission } from "../infrastructure/request-session-storage";
import { RequestsApi } from "../infrastructure/requests-api";

type Connection = "connecting" | "online" | "reconnecting";

const api = new RequestsApi();
const storage = new RequestSessionStorage();
let refreshInFlight: Promise<void> | null = null;
const detailRequests = new Map<string, Promise<ContentRequest>>();
let pollingOwners = 0;
let refreshTimer: ReturnType<typeof setTimeout> | null = null;

function initialSession() {
  try {
    const pending = storage.readPending();
    const draft = storage.readDraft();
    return {
      pending,
      selectedId: storage.readSelection(),
      draftText: pending?.command.text ?? draft.text,
      draftMode: pending?.command.mode ?? draft.mode,
      restoredAttachmentNames: pending
        ? pending.command.fingerprints.map((item) => item.name)
        : draft.attachmentNames,
      storageBlocked: false,
      errors: [] as Error[],
    };
  } catch (error) {
    return {
      pending: null,
      selectedId: "",
      draftText: "",
      draftMode: "carousel" as const,
      restoredAttachmentNames: [] as string[],
      storageBlocked: true,
      errors: [new Error(error instanceof Error
        ? error.message
        : "Хранилище браузера недоступно. Для безопасной отправки нужен sessionStorage.")],
    };
  }
}

/** One application boundary owns request I/O, recovery, polling and draft intent. */
export interface CreationState {
  readonly history: readonly RequestSummary[];
  readonly historyLoaded: boolean;
  readonly selectedId: string;
  readonly selected: ContentRequest | null;
  readonly activeRequest: RequestSummary | null;
  readonly loadingResult: boolean;
  readonly connection: Connection;
  readonly connectionError: string;
  readonly errors: readonly Error[];
  readonly notice: string;
  readonly validationError: string;
  readonly draftText: string;
  readonly draftMode: RequestMode;
  readonly attachments: readonly File[];
  readonly restoredAttachmentNames: readonly string[];
  readonly pending: PendingSubmission | null;
  readonly storageBlocked: boolean;
  readonly sending: boolean;
  readonly preparingVideo: boolean;
  setDraftText: (text: string) => void;
  setDraftMode: (mode: RequestMode) => void;
  addAttachments: (files: readonly File[]) => void;
  removeAttachment: (index: number) => void;
  selectRequest: (requestId: string) => Promise<void>;
  refresh: () => Promise<void>;
  submit: () => Promise<void>;
  startFreshDraft: () => void;
  prepareVideo: () => Promise<boolean>;
  startPolling: () => void;
  stopPolling: () => void;
}

/** No React imports: route entry points and tests can drive the same use cases. */
export const useCreationStore = create<CreationState>()((set, get) => {
  let acceptedRevision = 0;

  function report(error: unknown): void {
    const failure = RequestsApi.failure(error);
    set((state) => ({
      errors: state.errors.some((item) => item.message === failure.message)
        ? state.errors
        : [...state.errors.slice(-4), failure],
    }));
  }

  function persistDraft(): void {
    const state = get();
    try {
      storage.writeDraft({
        text: state.draftText,
        mode: state.draftMode,
        attachmentNames: state.attachments.map((file) => file.name),
      });
    } catch {
      set({ notice: "Черновик не сохранён в браузере. Не закрывайте страницу до отправки." });
    }
  }

  function rememberSelection(requestId: string): void {
    try {
      storage.writeSelection(requestId);
    } catch {
      // Selection persistence is optional; the server history is authoritative.
    }
  }

  function scheduleRefresh(): void {
    if (refreshTimer) clearTimeout(refreshTimer);
    if (!pollingOwners) return;
    const state = get();
    const delay = state.connection !== "online" || state.pending
      ? 3000
      : state.activeRequest ? 2000 : 10000;
    refreshTimer = setTimeout(() => { void get().refresh(); }, delay);
  }

  function fetchEntity(requestId: string): Promise<ContentRequest> {
    const existing = detailRequests.get(requestId);
    if (existing) return existing;
    const request = api.detail(requestId).then((response) => RequestAssembler.toEntity(response.data));
    detailRequests.set(requestId, request);
    void request.finally(() => {
      if (detailRequests.get(requestId) === request) detailRequests.delete(requestId);
    }).catch(() => undefined);
    return request;
  }

  function confirmSubmission(entity: ContentRequest, recovered: boolean): void {
    const pending = get().pending;
    if (!pending || pending.requestId !== entity.id) return;
    if (!pending.command.matches(new SubmitRequestCommand({
      text: entity.text, mode: entity.mode, fingerprints: entity.attachments,
    }))) {
      throw new Error("Сохранённый идентификатор относится к другому запросу. Повторная отправка заблокирована.");
    }
    acceptedRevision += 1;
    // Clear only after a concrete server record is received, never after a timeout.
    try {
      storage.clearPending();
    } catch {
      // A stale key is safe: reload performs GET before considering another POST.
    }
    rememberSelection(entity.id);
    set({
      pending: null,
      draftText: "",
      draftMode: entity.mode === "video" ? "video" : "carousel",
      attachments: [],
      restoredAttachmentNames: [],
      selectedId: entity.id,
      selected: entity,
      loadingResult: false,
      validationError: "",
      errors: [],
      activeRequest: entity.isRunning() ? entity : get().activeRequest,
      notice: recovered
        ? "Запрос уже принят сервером. Повторная генерация не запускалась."
        : "Запрос принят. Можно закрыть страницу и вернуться позже.",
    });
    persistDraft();
  }

  return {
    ...initialSession(),
    history: [],
    historyLoaded: false,
    selected: null,
    activeRequest: null,
    loadingResult: false,
    connection: "connecting",
    connectionError: "",
    notice: "",
    validationError: "",
    attachments: [],
    sending: false,
    preparingVideo: false,

    startFreshDraft: () => {
      if (!get().pending || get().sending) return;
      try {
        storage.clearPending();
      } catch (error) {
        report(error);
        return;
      }
      set({ pending: null, draftText: "", draftMode: "carousel", attachments: [],
        restoredAttachmentNames: [], validationError: "", errors: [],
        notice: "Новый черновик. Если прежний запрос был принят, он появится в истории." });
      persistDraft();
    },

    setDraftText: (draftText) => {
      if (get().sending || get().preparingVideo || get().pending) return;
      set({ draftText, validationError: "", notice: "" });
      persistDraft();
    },

    setDraftMode: (draftMode) => {
      if (get().sending || get().preparingVideo || get().pending) return;
      set({ draftMode, validationError: "" });
      persistDraft();
    },

    addAttachments: (files) => {
      if (get().sending || get().preparingVideo) return;
      const attachments = [...get().attachments, ...files];
      const validationError = AttachmentPolicy.validate(attachments);
      if (validationError) {
        set({ validationError });
        return;
      }
      set({
        attachments,
        validationError: "",
        restoredAttachmentNames: get().pending ? get().restoredAttachmentNames : [],
      });
      persistDraft();
    },

    removeAttachment: (index) => {
      if (get().sending || get().preparingVideo) return;
      set((state) => ({
        attachments: state.attachments.filter((_, position) => position !== index),
        validationError: "",
      }));
      persistDraft();
    },

    selectRequest: async (requestId) => {
      if (!requestId) return;
      const previousId = get().selectedId;
      set({
        selectedId: requestId,
        selected: previousId === requestId ? get().selected : null,
        loadingResult: true,
      });
      rememberSelection(requestId);
      try {
        const entity = await fetchEntity(requestId);
        if (get().selectedId === requestId) set({ selected: entity, loadingResult: false });
      } catch (error) {
        if (get().selectedId === requestId) {
          set({ loadingResult: false });
          report(error);
        }
      }
    },

    refresh: () => {
      if (refreshInFlight) return refreshInFlight;
      refreshInFlight = (async () => {
        try {
          let readRevision = acceptedRevision;
          let response = await api.history();
          // A history GET started before POST acceptance must not erase the new result.
          while (readRevision !== acceptedRevision) {
            readRevision = acceptedRevision;
            response = await api.history();
          }
          const history = RequestAssembler.toSummaries(response.data);
          const activeRequest = history.find((request) => request.isRunning()) ?? null;
          set({
            history,
            activeRequest,
            historyLoaded: true,
            connection: "online",
            connectionError: "",
          });
          const pending = get().pending;
          if (pending && history.some((request) => request.id === pending.requestId)) {
            const recovered = await fetchEntity(pending.requestId);
            confirmSubmission(recovered, true);
          }
          const currentId = get().selectedId;
          const selectedId = history.some((request) => request.id === currentId)
            ? currentId
            : activeRequest?.id || history[0]?.id || "";
          if (selectedId) {
            if (get().selectedId !== selectedId) {
              set({ selectedId, selected: null });
              rememberSelection(selectedId);
            }
            const entity = await fetchEntity(selectedId);
            if (get().selectedId === selectedId) set({ selected: entity, loadingResult: false });
          } else {
            set({ selectedId: "", selected: null, loadingResult: false });
          }
        } catch (error) {
          set({
            connection: "reconnecting",
            connectionError: RequestsApi.failure(error).message,
          });
        } finally {
          refreshInFlight = null;
          scheduleRefresh();
        }
      })();
      return refreshInFlight;
    },

    submit: async () => {
      const state = get();
      if (state.sending || state.preparingVideo || state.storageBlocked
        || state.connection !== "online" || !state.historyLoaded || state.activeRequest) return;
      const validationError = AttachmentPolicy.validate(state.attachments);
      if (validationError || !state.draftText.trim()) {
        set({ validationError: validationError || "Введите запрос для Pi." });
        return;
      }
      // Set synchronously, before hashing or GET, so double clicks cannot race.
      set({ sending: true, errors: [], validationError: "", notice: "" });
      let attemptedId: string | null = null;
      let createdThisAttempt = false;
      let postIssued = false;
      try {
        let pending = get().pending;
        if (pending) {
          try {
            const existing = await fetchEntity(pending.requestId);
            confirmSubmission(existing, true);
            await get().refresh();
            return;
          } catch (error) {
            if (RequestsApi.failure(error).status !== 404) throw error;
          }
        }
        const files = [...get().attachments];
        const command = new SubmitRequestCommand({
          text: get().draftText,
          mode: get().draftMode,
          fingerprints: await BrowserAttachments.fingerprints(files),
        });
        const commandError = command.validationMessage();
        if (commandError) {
          set({ validationError: commandError });
          return;
        }
        if (pending && !pending.command.matches(command)) {
          set({
            validationError: "Для повтора выберите те же файлы в том же порядке. Текст и режим сохранены: новый запрос не отправлен.",
          });
          return;
        }
        // A poll may have confirmed the old attempt while file hashing was running.
        if (pending && get().pending?.requestId !== pending.requestId) return;
        if (!pending) {
          pending = { requestId: BrowserAttachments.newRequestId(), command };
          try {
            storage.writePending(pending);
          } catch {
            throw new Error("Не удалось сохранить идентификатор в браузере. Запрос не отправлен: разрешите sessionStorage.");
          }
          set({ pending });
          createdThisAttempt = true;
        }
        attemptedId = pending.requestId;
        postIssued = true;
        const response = await api.submit(RequestAssembler.toSubmission(command, pending.requestId), files);
        const entity = RequestAssembler.toEntity(response.data);
        confirmSubmission(entity, false);
        await get().refresh();
      } catch (error) {
        if (postIssued && attemptedId && !get().pending) {
          // A read already proved acceptance while this HTTP attempt was in flight.
          await get().refresh();
          return;
        }
        const failure = RequestsApi.failure(error);
        if (postIssued && createdThisAttempt && failure.isDefiniteRejection()
          && get().pending?.requestId === attemptedId) {
          // A rejection of a later retry cannot disprove the earlier unknown POST.
          try {
            storage.clearPending();
          } catch {
            // A retained key can only lead to a read or a same-key retry.
          }
          set({ pending: null });
        }
        report(failure);
        // Recovery is read-only. Another POST always requires a user action.
        void get().refresh();
      } finally {
        set({ sending: false });
        scheduleRefresh();
      }
    },

    prepareVideo: async () => {
      const state = get();
      if (state.sending || state.preparingVideo) return false;
      if (state.pending) {
        set({ validationError: "Сначала дождитесь восстановления предыдущей отправки." });
        return false;
      }
      if (state.attachments.length) {
        set({ validationError: "Сначала уберите выбранные вложения из формы." });
        return false;
      }
      const source = state.selected;
      if (!source?.canPrepareVideo()) return false;
      set({ preparingVideo: true, errors: [], validationError: "", notice: "" });
      try {
        const files = await Promise.all(source.carouselSlides().map(async (artifact) => {
          const blob = await api.downloadArtifact(source.id, artifact.name);
          return BrowserAttachments.fromArtifact(blob, artifact.name);
        }));
        const validationError = AttachmentPolicy.validate(files);
        if (validationError) throw new Error(validationError);
        set({
          attachments: files,
          draftMode: "video",
          draftText: state.draftText.trim() ? state.draftText
            : "Сделай вертикальный ролик по этим карточкам. Сохрани идею и фирменный стиль, адаптируй подачу и движение для видео.",
          restoredAttachmentNames: [],
          notice: "Карточки прикреплены, режим «Видео» выбран. Проверьте запрос и нажмите «Отправить в Pi».",
        });
        persistDraft();
        return true;
      } catch (error) {
        report(error);
        return false;
      } finally {
        set({ preparingVideo: false });
      }
    },

    startPolling: () => {
      pollingOwners += 1;
      if (pollingOwners === 1) void get().refresh();
    },

    stopPolling: () => {
      pollingOwners = Math.max(0, pollingOwners - 1);
      if (!pollingOwners && refreshTimer) {
        clearTimeout(refreshTimer);
        refreshTimer = null;
      }
    },
  };
});

/** Centralizes the UI gate without pretending to replace server-side concurrency. */
export function selectCanSubmit(state: CreationState): boolean {
  return state.historyLoaded && state.connection === "online" && !state.activeRequest
    && !state.sending && !state.preparingVideo && !state.storageBlocked;
}
