import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useCommands } from "../Commands";
import { Crumbs, modeName, numberLabel, ReadNotice, StatusChip } from "../components/Common";
import { CreativeChat } from "../components/CreativeChat";
import { ResultGallery } from "../components/ResultGallery";
import { useSnapshot } from "../hooks";
import { paths } from "../paths";

/** Keeps browsing past versions local while restore changes the author's base. */
export function CreativePage({ id }: { id: string }) {
  const navigate = useNavigate();
  const { data: item, error, refresh } = useSnapshot("creative", id);
  const [browsing, setBrowsing] = useState<string | null>(null);
  const [rename, setRename] = useState(false);
  const [title, setTitle] = useState("");
  const [draft, setDraft] = useState<{ text: string; versionId?: string }>({ text: "" });
  const commands = useCommands(paths.creative(id), (receipt) => {
    switch (receipt.command.kind) {
      case "deleteCreative": void navigate(item ? paths.idea(item.ideaId) : paths.home, { replace: true }); break;
      case "rename": setRename(false); break;
      case "message": setDraft({ text: "" }); break;
      case "restore": setBrowsing(null); break;
    }
  }, ({ command }) => {
    if (command.kind === "rename") { setTitle(command.title); setRename(true); }
    if (command.kind === "message") setDraft({ text: command.text, versionId: item?.currentId ?? undefined });
  });
  const version = item?.versions.find((v) => v.id === (browsing || item.currentId));
  const parent = item?.versions.find((v) => v.id === version?.parentId);
  return <div className="wb" data-testid="creative-page"><Crumbs parent={item && { to: paths.idea(item.ideaId), label: "К идее" }} current="Креатив" />
    {commands.feedback}<ReadNotice error={error} waiting={!item} retry={refresh} />
    {item && <>
      <div className="wb-head"><div><p className="eyebrow">{modeName(item.mode)} · Исполнение {numberLabel(item.slot)}</p>
        <h1>{item.planningCount ? "Подбор стилей для серии" : item.title || `Вариант ${item.slot}`}</h1></div><StatusChip value={item.status} /></div>
      {item.direction && <p className="wb-brief"><strong>Визуальное решение: </strong>{item.direction}</p>}
      <div className="wb-actions wb-meta"><button className="wb-link" data-testid="favorite" aria-pressed={item.favorite}
        disabled={commands.locked("favorite", id)} onClick={() => void commands.send({ kind: "favorite", creativeId: id, favorite: !item.favorite })}>
        {item.favorite ? "★ Отмечен" : "☆ Отметить"}</button>
        <button className="wb-link" data-testid="rename-creative" onClick={() => { setTitle(item.title); setRename(!rename); }}>Переименовать</button></div>
      {rename && <form className="wb-brief wb-form" onSubmit={(e) => {
        e.preventDefault(); if (title.trim()) void commands.send({ kind: "rename", creativeId: id, title: title.trim() });
      }}><label className="wb-field">Название креатива<input value={title} required data-testid="creative-title-input"
        disabled={commands.locked("rename", id)} onChange={(e) => setTitle(e.target.value)} /></label>
        <div className="wb-actions"><button className="wb-secondary" data-testid="save-creative-title" disabled={commands.locked("rename", id) || !title.trim()}>Сохранить</button>
          <button type="button" className="wb-link" onClick={() => setRename(false)}>Отмена</button></div></form>}
      {item.error && <p className="wb-alert" role="alert">{item.error}</p>}
      {item.status === "failed" && <button className="wb-secondary" data-testid="retry-creative" disabled={commands.locked("retryCreative", id)}
        onClick={() => void commands.send({ kind: "retryCreative", creativeId: id })}>{item.planningCount ? "Повторить подбор стилей" : "Повторить неудавшуюся попытку"}</button>}
      {version ? <ResultGallery key={version.id} version={version} mode={item.mode} />
        : <section className="wb-panel wb-result-empty"><h2>{item.status === "failed" ? "Оригинал не готов" : "Готовим оригинал"}</h2>
          <p>{item.status === "queued" ? "Вариант в очереди. Результат появится здесь." : item.status === "failed"
            ? "После успешного повтора здесь появится первая версия." : "Результат появится здесь по готовности. Уже можно написать автору."}</p></section>}
      <section className="wb-panel wb-versions"><div className="wb-section-head"><h2>Версии</h2><span className="wb-counter">{item.versions.length}</span></div>
        {version ? <>
          <div className="wb-version-list" role="group" aria-label="Выбрать версию для просмотра">{item.versions.map((v) => <button key={v.id}
            className="wb-version" aria-pressed={v.id === version.id} data-testid="version-tab" data-id={v.id} data-number={v.number}
            data-current={v.id === item.currentId} data-original={v.id === item.originalId}
            onClick={() => setBrowsing(v.id === item.currentId ? null : v.id)}>Версия {v.number}
            <small>{[v.id === item.originalId ? "Оригинал" : "", v.id === item.currentId ? "Текущая" : ""].filter(Boolean).join(" · ") || "История"}</small></button>)}</div>
          {parent && <p className="wb-help">Версия {version.number} создана на основе версии {parent.number}.</p>}
          {version.id !== item.currentId && <p className="wb-help">Вы смотрите историю. Чат относится к текущей версии.</p>}
          <button className="wb-secondary" data-testid="restore-original" disabled={commands.locked("restore", id)}
            onClick={() => void commands.send({ kind: "restore", creativeId: id })}>Вернуться к оригиналу</button>
        </> : <p className="wb-help">Первый сохранённый результат станет оригиналом.</p>}
      </section>
      <CreativeChat creative={item} text={draft.text} locked={commands.locked("message", id)}
        change={(text) => setDraft({ text, versionId: text.trim() ? draft.versionId ?? item.currentId ?? undefined : undefined })}
        send={() => void commands.send({ kind: "message", creativeId: id, text: draft.text.trim(),
          expectedVersionId: draft.versionId ?? item.currentId ?? undefined })} />
      <div className="wb-tail"><button className="wb-danger" data-testid="delete-creative" disabled={commands.locked("deleteCreative", id)}
        onClick={() => { if (window.confirm(item.planningCount ? "Отменить подбор для всей серии?" : "Удалить этот креатив из серии?")) void commands.send({ kind: "deleteCreative", creativeId: id }); }}>{item.planningCount ? "Отменить подбор серии" : "Удалить креатив"}</button></div>
    </>}
  </div>;
}
