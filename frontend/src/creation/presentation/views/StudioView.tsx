import { useEffect, useLayoutEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { paths } from "../../../workbench/presentation/paths";
import { useCreationStore } from "../../application/creation.store";
import { RequestHistory } from "../components/RequestHistory";
import { RequestResult } from "../components/RequestResult";

/** Exposes the original request history and files through read-only actions. */
export function StudioView() {
  const result = useRef<HTMLDivElement>(null);
  const opening = useRef<{ id: string; trigger: Element | null } | null>(null);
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

  useLayoutEffect(() => {
    if (loadingResult || opening.current?.id !== selectedId) return;
    const { trigger } = opening.current;
    opening.current = null;
    if (document.activeElement !== trigger) return;
    result.current?.focus({ preventScroll: true });
    result.current?.scrollIntoView({ block: "start" });
  }, [loadingResult, selectedId, selected]);

  return (
    <div className="archive">
      <div className="heading-row">
        <h1>Предыдущие работы</h1>
        <Link to={paths.home}>К генерациям</Link>
      </div>
      {connectionError && <p className="error-message" role="alert">
        Не удалось обновить архив. Проверьте соединение. Повторим проверку автоматически.
      </p>}
      <div className="archive-columns">
        <RequestHistory
          requests={history}
          selectedId={selectedId}
          loaded={historyLoaded}
          unavailable={!!connectionError}
          onSelected={(requestId) => {
            opening.current = { id: requestId, trigger: document.activeElement };
            void selectRequest(requestId);
          }}
          onRefresh={refresh}
        />
        <div className="archive-detail" ref={result} tabIndex={-1} role="region" aria-label="Выбранная работа">
          {!selected && selectedId && !connectionError && (loadingResult || !errors.length
            ? <p className="muted" role="status">Открываем запрос…</p>
            : <p className="error-message" role="alert">Не удалось открыть запрос. Выберите его ещё раз или обновите архив.</p>)}
          {selected && <RequestResult key={selected.id} request={selected} />}
        </div>
      </div>
    </div>
  );
}
