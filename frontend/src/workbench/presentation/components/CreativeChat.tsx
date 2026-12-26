import type { Ref } from "react";
import type { Creative } from "../../domain/workbench";
import { conversation } from "../conversation";

interface Props {
  creative: Creative;
  current?: number;
  input: Ref<HTMLTextAreaElement>;
  text: string;
  locked: boolean;
  change: (value: string) => void;
  send: () => void;
  rebase?: () => void;
}

/** Keeps the conversation available while the original is being prepared. */
export function CreativeChat({ creative, input, current, text, locked, change, send, rebase }: Props) {
  const messages = conversation(creative.messages);
  const ready = !locked && !rebase && Boolean(text.trim());
  return <section className="wb-panel wb-chat" data-testid="creative-chat">
    <h2>Чат{current && ` · версия ${current}`}</h2>
    <ol className="wb-thread" aria-live="polite" aria-relevant="additions text">{messages.map((m) => {
      const user = m.role === "user";
      const status = m.status === "failed" ? "Не удалось выполнить" : m.status === "running" ? "В работе"
        : m.status === "queued" ? creative.originalId ? "В очереди" : "Применим после готовности оригинала" : "";
      return <li key={m.id} className={user ? "wb-user" : "wb-author"} data-testid="chat-message" data-id={m.id}
        data-status={m.status}><div><strong>{user ? "Вы" : "Студия"}</strong>{status && <small>{status}</small>}</div>
        <p className="preserve-lines">{m.text}</p></li>;
    })}</ol>
    <form className="wb-form" onSubmit={(e) => { e.preventDefault(); if (ready) send(); }}>
      <label className="wb-field">Вопрос или правка{current && ` к версии ${current}`}
        <textarea ref={input} rows={2} placeholder="Что изменить или уточнить?" aria-describedby="chat-help"
          required data-testid="chat-input" value={text} readOnly={locked} onChange={(e) => change(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.nativeEvent.isComposing) {
              e.preventDefault();
              if (!e.repeat) e.currentTarget.form?.requestSubmit();
            }
          }} /></label>
      {rebase && <div role="alert" className="wb-alert">Текущая версия изменилась. Черновик сохранён в поле.
        <button type="button" className="wb-link" data-testid="rebase-draft" disabled={locked} onClick={rebase}>Перенести черновик в версию {current}</button>
      </div>}
      <div className="wb-chat-send"><small id="chat-help">{current ? "Правка создаст новую версию. Вопрос останется в чате."
        : "Применим после готовности оригинала"}</small>
        <button className="wb-primary" aria-keyshortcuts="Control+Enter Meta+Enter" data-testid="send-message" disabled={!ready}>
          Отправить</button></div>
    </form>
  </section>;
}
