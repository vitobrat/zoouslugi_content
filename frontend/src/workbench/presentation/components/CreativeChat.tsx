import type { Creative } from "../../domain/workbench";

interface Props {
  creative: Creative;
  text: string;
  locked: boolean;
  change: (value: string) => void;
  send: () => void;
}

/** Shows persisted conversation turns even before a first result exists. */
export function CreativeChat({ creative, text, locked, change, send }: Props) {
  const note = !creative.originalId
    ? "Применим после готовности оригинала"
    : "Вопрос получит ответ в чате. Правка сохранится как новая версия.";
  return <section className="wb-panel wb-chat" data-testid="creative-chat">
    <div className="wb-section-head"><h2>Чат креатива</h2></div>
    {!creative.messages.length && <p className="wb-help">Здесь можно задать вопрос или попросить изменить этот вариант.</p>}
    <ol className="wb-thread" aria-live="polite" aria-relevant="additions">{creative.messages.map((m) => {
      const user = m.role === "user";
      const status = m.status === "failed" ? "Ошибка обработки" : m.status === "running" ? "В работе"
        : m.status === "queued" ? creative.originalId ? "В очереди" : "Применим после готовности оригинала" : "";
      return <li key={m.id} className={user ? "wb-user" : "wb-author"} data-testid="chat-message" data-id={m.id}
        data-status={m.status}><div><strong>{user ? "Вы" : "Pi"}</strong>{status && <small>{status}</small>}</div>
        <p className="preserve-lines">{m.text}</p></li>;
    })}</ol>
    <form className="wb-form" onSubmit={(e) => { e.preventDefault(); if (!locked && text.trim()) send(); }}>
      <label className="wb-field">Сообщение<textarea rows={2} placeholder="Вопрос или замечание к этому креативу"
        required data-testid="chat-input" value={text} disabled={locked} onChange={(e) => change(e.target.value)} /></label>
      <div className="wb-chat-send"><small>{note}</small>
        <button className="wb-primary" data-testid="send-message" disabled={locked || !text.trim()}>Отправить</button></div>
    </form>
  </section>;
}
