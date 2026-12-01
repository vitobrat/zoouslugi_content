import { useEffect } from "react";
import { useCreationStore } from "../../application/creation.store";
import { RequestHistory } from "../components/RequestHistory";
import { RequestResult } from "../components/RequestResult";

/** Exposes the original request history and files through read-only actions. */
export function StudioView() {
  const history = useCreationStore((state) => state.history);
  const historyLoaded = useCreationStore((state) => state.historyLoaded);
  const selectedId = useCreationStore((state) => state.selectedId);
  const selected = useCreationStore((state) => state.selected);
  const loadingResult = useCreationStore((state) => state.loadingResult);
  const connectionError = useCreationStore((state) => state.connectionError);
  const errors = useCreationStore((state) => state.errors);
  const selectRequest = useCreationStore((state) => state.selectRequest);
  const refresh = useCreationStore((state) => state.refresh);
  const startPolling = useCreationStore((state) => state.startPolling);
  const stopPolling = useCreationStore((state) => state.stopPolling);

  useEffect(() => {
    startPolling();
    return stopPolling;
  }, [startPolling, stopPolling]);

  return (
    <>
      <section className="workspace-heading" aria-labelledby="workspace-title">
        <p className="eyebrow">История запросов</p>
        <div className="heading-row">
          <h1 id="workspace-title">Предыдущие работы</h1>
        </div>
        <p className="workspace-description">Откройте прежний запрос, чтобы посмотреть ответ и скачать его файлы.</p>
      </section>
      <div className="messages">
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
      {selected && <RequestResult request={selected} />}
      <footer className="workspace-footer">Материалы остаются в студии. Публикация — только после вашей проверки.</footer>
    </>
  );
}
