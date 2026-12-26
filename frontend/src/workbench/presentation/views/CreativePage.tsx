import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useCommands } from "../Commands";
import { Crumbs, modeName, numberLabel, ReadNotice, StatusChip } from "../components/Common";
import { CreativeChat } from "../components/CreativeChat";
import { ExpandableTitle } from "../components/ExpandableTitle";
import { ResultGallery } from "../components/ResultGallery";
import { useSnapshot } from "../hooks";
import { paths } from "../paths";
import { publicError } from "../publicError";
import "../creative.css";

/** Keeps the version being viewed independent of the draft and the active branch. */
export function CreativePage({ id }: { id: string }) {
  const navigate = useNavigate();
  const { data: item, error, refresh } = useSnapshot("creative", id);
  const [browsing, setBrowsing] = useState<string | null>(null);
  const [rename, setRename] = useState(false);
  const [title, setTitle] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [draft, setDraft] = useState<{ text: string; versionId?: string }>({ text: "" });
  const renameButton = useRef<HTMLButtonElement>(null);
  const deleteButton = useRef<HTMLButtonElement>(null);
  const chat = useRef<HTMLTextAreaElement>(null);
  function closeRename() {
    setRename(false);
    renameButton.current?.focus();
  }
  function cancelDelete() {
    setDeleting(false);
    deleteButton.current?.focus();
  }
  const commands = useCommands(paths.creative(id), ({ command }) => {
    switch (command.kind) {
      case "deleteCreative": void navigate(item ? paths.idea(item.ideaId) : paths.home, { replace: true }); break;
      case "rename": closeRename(); break;
      case "message":
        setDraft((value) => value.text.trim() === command.text ? { text: "" } : value);
        break;
      case "restore": setBrowsing(null); break;
    }
  }, ({ command }) => {
    if (command.kind === "rename") { setTitle(command.title); setRename(true); }
    if (command.kind === "message") setDraft({ text: command.text, versionId: command.expectedVersionId });
  });
  const current = item?.versions.find((v) => v.id === item.currentId);
  const version = item?.versions.find((v) => v.id === browsing) ?? current;
  const parent = item?.versions.find((v) => v.id === version?.parentId);
  const history = version && version.id !== item?.currentId;
  const stale = Boolean(draft.versionId && draft.versionId !== item?.currentId);
  const deletingLocked = commands.locked("deleteCreative", id);
  const renamingLocked = commands.locked("rename", id);
  const failure = item && (item.error || item.status === "failed") && <div className="wb-actions wb-alert" role="alert">
    <span>{publicError(item.error)}</span>
    {item.status === "failed" && <button className="wb-secondary" data-testid="retry-creative"
      disabled={commands.locked("retryCreative", id)} onClick={() => void commands.send({ kind: "retryCreative", creativeId: id })}>
      Повторить попытку</button>}
  </div>;
  return <div className="wb publication" data-testid="creative-page">
    <div className="publication-nav">
      <Crumbs parent={item && { to: paths.idea(item.ideaId), label: "К идее" }} current="Креатив" />
      {item && <div className="wb-actions"><span className="wb-help">{modeName(item.mode)} {numberLabel(item.slot)}</span>
        <span role="status"><StatusChip value={item.status} /></span></div>}
    </div>
    {commands.feedback}<ReadNotice error={error} waiting={!item} retry={refresh} />
    {item && <>
      <div className="wb-head">
        <div>
          <ExpandableTitle>{item.planningCount ? "Подготовка серии" : item.title || `Вариант ${item.slot}`}</ExpandableTitle>
        </div>
        <section className="wb-actions" aria-label="Действия с креативом">
          <button className="wb-link" data-testid="favorite" aria-pressed={item.favorite}
            disabled={commands.locked("favorite", id)} onClick={() => void commands.send({ kind: "favorite", creativeId: id, favorite: !item.favorite })}>
            {item.favorite ? "★ Отмечен" : "☆ Отметить"}</button>
          {!item.planningCount && <button ref={renameButton} className="wb-link" data-testid="rename-creative" aria-expanded={rename} disabled={renamingLocked}
            onClick={() => { setTitle(item.title); setRename(!rename); }}>Переименовать</button>}
          <button className="wb-link" data-testid="jump-chat" onClick={() => {
            chat.current?.focus({ preventScroll: true });
            chat.current?.form?.scrollIntoView({ block: "end" });
          }}>Чат</button>
        </section>
      </div>
      {rename && !item.planningCount && <form className="wb-panel wb-form" onKeyDown={(e) => { if (e.key === "Escape") closeRename(); }}
        onSubmit={(e) => {
          e.preventDefault();
          if (!renamingLocked && title.trim()) void commands.send({ kind: "rename", creativeId: id, title: title.trim() });
        }}>
        <label className="wb-field">Название креатива<input autoFocus value={title} required data-testid="creative-title-input"
          disabled={renamingLocked} onChange={(e) => setTitle(e.target.value)} /></label>
        <div className="wb-actions"><button className="wb-primary" data-testid="save-creative-title" disabled={renamingLocked || !title.trim()}>Сохранить</button>
          <button type="button" className="wb-link" onClick={closeRename}>Отмена</button></div>
      </form>}
      <ResultGallery version={version} mode={item.mode} count={item.versions.length} controls={version ? <>
        {failure}
        {item.versions.length > 1 && <div className="publication-versions">
          <div className="wb-version-list" role="group" aria-label="Выбрать версию для просмотра">
            {item.versions.map((v) => <button key={v.id} className="wb-version" aria-pressed={v.id === version.id}
              data-testid="version-tab" data-id={v.id} data-number={v.number} data-current={v.id === item.currentId}
              data-original={v.id === item.originalId} onClick={() => setBrowsing(v.id === item.currentId ? null : v.id)}>
              Версия {v.number}{v.id === item.originalId && " · Оригинал"}{v.id === item.currentId && " · Текущая"}
            </button>)}
          </div>
          {item.currentId !== item.originalId && <button className="wb-link" data-testid="restore-original"
            disabled={commands.locked("restore", id)} onClick={() => void commands.send({ kind: "restore", creativeId: id })}>
            Вернуться к оригиналу</button>}
          <p className="wb-help" role="status">
            {history && `Вы смотрите версию ${version.number}. Чат относится к версии ${current?.number}. `}
            {parent && `Версия ${version.number} создана на основе версии ${parent.number}.`}
          </p>
        </div>}
      </> : <section role="status" className="wb-panel wb-result-empty">
        <h2>{item.status === "failed" ? "Оригинал не готов" : "Готовим оригинал"}</h2>
        {failure || <p>Результат появится здесь. Уже можно отправить правку в чате.</p>}
      </section>}>
        <CreativeChat creative={item} input={chat} current={current?.number} text={draft.text} locked={commands.locked("message", id)}
          draftNumber={item.versions.find((v) => v.id === draft.versionId)?.number}
          viewing={history ? version.number : undefined}
          change={(text) => setDraft({ text, versionId: text.trim() ? draft.versionId ?? item.currentId ?? undefined : undefined })}
          rebase={stale ? () => { setBrowsing(null); setDraft({ ...draft, versionId: item.currentId ?? undefined }); chat.current?.focus(); } : undefined}
          send={() => void commands.send({ kind: "message", creativeId: id, text: draft.text.trim(),
            expectedVersionId: draft.versionId ?? item.currentId ?? undefined })} />
      </ResultGallery>
      <div className="wb-tail" onKeyDown={(e) => { if (e.key === "Escape" && deleting) cancelDelete(); }}>
        <button ref={deleteButton} className="wb-danger" data-testid="delete-creative" disabled={deletingLocked}
          aria-expanded={deleting} onClick={() => setDeleting(!deleting)}>{item.planningCount ? "Отменить серию" : "Удалить креатив"}</button>
        {deleting && <div className="wb-actions">
          <span>{item.planningCount ? "Отменить всю серию?" : "Удалить этот вариант вместе с историей правок?"}</span>
          <button autoFocus className="wb-secondary" onClick={cancelDelete}>Отмена</button>
          <button className="wb-danger" disabled={deletingLocked} onClick={() => void commands.send({ kind: "deleteCreative", creativeId: id })}>
            {item.planningCount ? "Да, отменить серию" : "Да, удалить"}</button>
        </div>}
      </div>
    </>}
  </div>;
}
