import type { RequestSummary } from "../../domain/model/request-summary.entity";
import { formatStartedAt } from "../format";

interface RequestHistoryProps {
  requests: readonly RequestSummary[];
  selectedId: string;
  loaded: boolean;
  onSelected: (requestId: string) => void;
  onRefresh: () => void;
}

/** Selection is an intent; the component knows neither routes nor transport. */
export function RequestHistory({ requests, selectedId, loaded, onSelected, onRefresh }: RequestHistoryProps) {
  return (
    <aside className="history panel" aria-labelledby="history-heading">
      <div className="section-heading">
        <h2 id="history-heading">Ваши запросы</h2>
        <button type="button" className="button-quiet" onClick={onRefresh}>Обновить</button>
      </div>
      {requests.length ? (
        <>
          <label className="visually-hidden" htmlFor="history">Выбрать запрос из истории</label>
          <select
            id="history"
            value={selectedId}
            onChange={(event) => onSelected(event.target.value)}
          >
            {requests.map((request) => (
              <option key={request.id} value={request.id}>
                {request.statusLabel()} · {formatStartedAt(request.startedAt)} · {request.text}
              </option>
            ))}
          </select>
          <p className="muted small">Результаты сохраняются. Вернитесь к любому запросу, чтобы открыть и скачать файлы.</p>
        </>
      ) : (
        <p className="muted small">{loaded ? "Здесь появятся ваши запросы и готовые материалы." : "Загружаем историю…"}</p>
      )}
    </aside>
  );
}
