import { useEffect, useState } from "react";
import type { RequestSummary } from "../../domain/model/request-summary.entity";

interface RequestStatusProps {
  connection: "connecting" | "online" | "reconnecting";
  activeRequest: RequestSummary | null;
  sending: boolean;
}

/** A local display clock never performs network work or changes request state. */
export function RequestStatus({ connection, activeRequest, sending }: RequestStatusProps) {
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    if (!activeRequest) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [activeRequest?.id]);

  const elapsed = activeRequest ? Math.max(0, Math.floor(now / 1000 - activeRequest.startedAt)) : 0;
  const elapsedText = elapsed >= 60
    ? `${Math.floor(elapsed / 60)} мин ${elapsed % 60} с`
    : `${elapsed} с`;
  const label = sending
    ? "Отправляем запрос…"
    : connection === "connecting"
      ? "Подключение…"
      : connection === "reconnecting"
        ? "Восстанавливаем соединение…"
        : activeRequest ? "Pi работает" : "Готов к запросу";
  const busy = sending || Boolean(activeRequest) || connection !== "online";

  return (
    <div className={`request-status${busy ? " request-status--busy" : ""}`} role="status">
      <span className="status-dot" aria-hidden="true" />
      <span>{label}</span>
      {activeRequest && <span className="muted elapsed" aria-hidden="true">· {elapsedText}</span>}
    </div>
  );
}
