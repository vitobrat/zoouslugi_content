import { useEffect, useRef } from "react";
import { selectCanSubmit, useCreationStore } from "../../application/creation.store";
import { RequestComposer } from "../components/RequestComposer";
import { RequestHistory } from "../components/RequestHistory";
import { RequestResult } from "../components/RequestResult";
import { RequestStatus } from "../components/RequestStatus";

/** The routed workspace only wires application use cases to presentational components. */
export function StudioView() {
  const history = useCreationStore((state) => state.history);
  const historyLoaded = useCreationStore((state) => state.historyLoaded);
  const selectedId = useCreationStore((state) => state.selectedId);
  const selected = useCreationStore((state) => state.selected);
  const activeRequest = useCreationStore((state) => state.activeRequest);
  const loadingResult = useCreationStore((state) => state.loadingResult);
  const connection = useCreationStore((state) => state.connection);
  const connectionError = useCreationStore((state) => state.connectionError);
  const errors = useCreationStore((state) => state.errors);
  const notice = useCreationStore((state) => state.notice);
  const validationError = useCreationStore((state) => state.validationError);
  const text = useCreationStore((state) => state.draftText);
  const mode = useCreationStore((state) => state.draftMode);
  const files = useCreationStore((state) => state.attachments);
  const restoredAttachmentNames = useCreationStore((state) => state.restoredAttachmentNames);
  const pending = useCreationStore((state) => state.pending);
  const sending = useCreationStore((state) => state.sending);
  const preparingVideo = useCreationStore((state) => state.preparingVideo);
  const canSubmit = useCreationStore(selectCanSubmit);
  const setDraftText = useCreationStore((state) => state.setDraftText);
  const setDraftMode = useCreationStore((state) => state.setDraftMode);
  const addAttachments = useCreationStore((state) => state.addAttachments);
  const removeAttachment = useCreationStore((state) => state.removeAttachment);
  const selectRequest = useCreationStore((state) => state.selectRequest);
  const refresh = useCreationStore((state) => state.refresh);
  const submit = useCreationStore((state) => state.submit);
  const startFreshDraft = useCreationStore((state) => state.startFreshDraft);
  const prepareVideo = useCreationStore((state) => state.prepareVideo);
  const startPolling = useCreationStore((state) => state.startPolling);
  const stopPolling = useCreationStore((state) => state.stopPolling);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    startPolling();
    return stopPolling;
  }, [startPolling, stopPolling]);

  async function handlePrepareVideo(): Promise<void> {
    if (await prepareVideo()) {
      inputRef.current?.focus();
      inputRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  return (
    <>
      <section className="workspace-heading" aria-labelledby="workspace-title">
        <p className="eyebrow">Локальная контент-студия</p>
        <div className="heading-row">
          <h1 id="workspace-title">Что подготовить?</h1>
          <RequestStatus connection={connection} activeRequest={activeRequest} sending={sending} />
        </div>
        <p className="workspace-description">Выберите формат и расскажите Pi, что нужно подготовить.</p>
      </section>
      <RequestComposer
        text={text}
        mode={mode}
        files={files}
        restoredAttachmentNames={restoredAttachmentNames}
        inputLocked={sending || preparingVideo || Boolean(pending)}
        uploadsLocked={sending || preparingVideo}
        canSubmit={canSubmit}
        sending={sending}
        preparingVideo={preparingVideo}
        hasPending={Boolean(pending)}
        validationError={validationError}
        inputRef={inputRef}
        onTextChanged={setDraftText}
        onModeChanged={setDraftMode}
        onFilesAdded={addAttachments}
        onFileRemoved={removeAttachment}
        onSubmitted={() => { void submit(); }}
        onNewDraft={startFreshDraft}
      />
      <div className="messages">
        {notice && <p className="notice" role="status">{notice}</p>}
        {connectionError && <p className="error-message" role="alert">{connectionError} Повторим проверку автоматически.</p>}
        {errors.length > 0 && (
          <div className="error-message" role="alert">
            {errors.map((error, index) => <p key={`${index}-${error.message}`}>{error.message}</p>)}
          </div>
        )}
      </div>
      <RequestHistory
        requests={history}
        selectedId={selectedId}
        loaded={historyLoaded}
        onSelected={(requestId) => { void selectRequest(requestId); }}
        onRefresh={() => { void refresh(); }}
      />
      {loadingResult && !selected && <p className="muted" role="status">Открываем запрос…</p>}
      {selected && (
        <RequestResult
          request={selected}
          preparingVideo={preparingVideo}
          prepareDisabled={sending || preparingVideo || Boolean(pending)}
          onVideoRequested={() => { void handlePrepareVideo(); }}
        />
      )}
      <footer className="workspace-footer">Материалы остаются в студии. Публикация — только после вашей проверки.</footer>
    </>
  );
}
