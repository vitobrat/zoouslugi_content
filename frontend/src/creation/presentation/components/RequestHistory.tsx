import { useState } from "react";
import { BriefSearch } from "../../../shared/presentation/BriefSearch";
import { briefPreview, briefSearch } from "../../../shared/presentation/brief-search";
import type { RequestSummary } from "../../domain/model/request-summary.entity";
import { formatStartedAt } from "../format";

interface RequestHistoryProps {
  requests: readonly RequestSummary[];
  selectedId: string;
  loaded: boolean;
  unavailable: boolean;
  onSelected: (requestId: string) => void;
  onRefresh: () => Promise<void>;
}

/** Search narrows the choices without changing the open request. */
export function RequestHistory({ requests, selectedId, loaded, unavailable, onSelected, onRefresh }: RequestHistoryProps) {
  const [query, setQuery] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const matches = briefSearch(query);
  const choices = requests.filter((request) => matches(request.text));
  return (
    <aside className="history panel" aria-labelledby="history-heading">
      <div className="section-heading">
        <h2 id="history-heading">Запросы</h2>
        <button type="button" className="button-quiet" aria-disabled={refreshing} onClick={() => {
          if (refreshing) return;
          setRefreshing(true);
          void onRefresh().finally(() => setRefreshing(false));
        }}>{refreshing ? "Обновляем…" : "Обновить"}</button>
      </div>
      {requests.length ? <>
        <BriefSearch label="Поиск по запросам" value={query} change={setQuery} count={choices.length} />
        {choices.length ? <ul id="history">
          {choices.map((request) => <li key={request.id}>
            <button type="button" aria-current={request.id === selectedId || undefined}
              onClick={() => onSelected(request.id)}>
              <strong>{briefPreview(request.text, query)}</strong>
              <span>{formatStartedAt(request.startedAt)} · {request.statusLabel()}</span>
            </button>
          </li>)}
        </ul> : <p className="muted" role="status">Ничего не найдено</p>}
      </> : !unavailable && <p className="muted" role="status">{loaded ? "Нет запросов" : "Загружаем историю…"}</p>}
    </aside>
  );
}
