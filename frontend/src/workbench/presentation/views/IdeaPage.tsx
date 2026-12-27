import { useLayoutEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useWorkbench } from "../../application/workbench.store";
import type { CreativeRow, Idea, Mode, Mutation } from "../../domain/workbench";
import { useCommands } from "../Commands";
import { Crumbs, modeName, numberLabel, ReadNotice, StatusChip } from "../components/Common";
import { IdeaEditor } from "../components/IdeaEditor";
import { CreativeTile } from "../components/CreativeTile";
import { CountSelector } from "../components/CountSelector";
import { ExpandableTitle } from "../components/ExpandableTitle";
import { useSnapshot } from "../hooks";
import { paths } from "../paths";
import { publicError } from "../publicError";
import { ideaHeading, readStep } from "../scenario";
import "../ideas.css";

function Script({ idea }: { idea: Idea }) {
  const reference = idea.originalReference;
  return <>
    <ol className="wb-steps">
      {idea.steps.map((value, i) => {
        const step = readStep(value, idea.mode);
        return <li key={i}>
          <span>{idea.mode === "video" ? "Сцена" : "Карточка"} {i + 1}</span>
          <div>
            <p className={step.separator ? "idea-copy" : undefined}>{step.text}</p>
            {step.scene && <p className="idea-scene">{step.scene}</p>}
          </div>
        </li>;
      })}
    </ol>
    {reference && <nav className="wb-reference" aria-label="Источники идеи">
      <strong>Источники</strong>
      {[reference, ...reference.supporting].map((source, i) =>
        <a key={`${source.source}-${i}`} className="wb-link" href={source.source} target="_blank" rel="noopener noreferrer">
          {source.roles.join(" · ") || `Пример ${i + 1}`} <span aria-hidden="true">↗</span>
        </a>)}
    </nav>}
  </>;
}

function TilePreview(props: { row: CreativeRow; mode: Mode; locked: boolean; favorite: () => void }) {
  // A queued chat turn can already have a downloadable original.
  const active = props.row.status === "queued" || props.row.status === "running";
  const { id, currentId } = props.row;
  const cachedId = useWorkbench((s) => s.cache.creative[id]?.currentId);
  const refresh = active || cachedId !== currentId;
  const { data } = useSnapshot("creative", id, refresh, refresh);
  return <CreativeTile {...props} detail={data?.currentId === currentId ? data : undefined} />;
}

/** Edits a text idea independently from the batches produced from its revisions. */
export function IdeaPage({ id }: { id: string }) {
  const navigate = useNavigate();
  const { data: idea, error, refresh } = useSnapshot("idea", id);
  // Polling may update the page while an older form is still open.
  const [edit, setEdit] = useState<number | null>(null);
  const [revise, setRevise] = useState<number | null>(null);
  const [remark, setRemark] = useState("");
  const [note, setNote] = useState("");
  const [creativeCount, setCreativeCount] = useState(4);
  const [rejectedEdit, setRejectedEdit] = useState<{ id: string; draft: Extract<Mutation, { kind: "editIdea" }> }>();
  const editButton = useRef<HTMLButtonElement>(null);
  const returnToEdit = useRef(false);
  const scriptHeading = useRef<HTMLHeadingElement>(null);
  const order = useRef<HTMLHeadingElement>(null);
  const noteField = useRef<HTMLTextAreaElement>(null);
  const latest = useRef<HTMLHeadingElement>(null);
  const [ordered, setOrdered] = useState<string>();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const deleteButton = useRef<HTMLButtonElement>(null);
  const commands = useCommands(paths.idea(id), (receipt) => {
    switch (receipt.command.kind) {
      case "deleteIdea": void navigate(idea ? paths.generation(idea.generationId) : paths.home, { replace: true }); break;
      case "editIdea": closeEditor(); break;
      case "revise":
        setRevise(null);
        setRemark("");
        scriptHeading.current?.focus();
        break;
      case "batch": setNote(""); setOrdered(receipt.id); break;
    }
  }, ({ command, id: receiptId }) => {
    if (command.kind === "batch") {
      setNote(command.note);
      setCreativeCount(command.creativeCount ?? 4);
    }
    if (command.kind === "revise") {
      setRemark(command.note); setRevise(command.expectedRevision ?? idea?.revision ?? null); setEdit(null);
    }
    if (command.kind === "editIdea") {
      setRejectedEdit({ id: receiptId, draft: command });
      setEdit(command.expectedRevision ?? idea?.revision ?? null); setRevise(null);
    }
  });
  function closeEditor() {
    returnToEdit.current = true;
    setEdit(null);
    setRejectedEdit(undefined);
  }
  useLayoutEffect(() => {
    if (!edit && returnToEdit.current) {
      editButton.current?.focus();
      returnToEdit.current = false;
    }
  }, [edit]);
  const newBatch = idea?.batches.find((batch) => batch.id === ordered);
  useLayoutEffect(() => {
    if (newBatch) {
      latest.current?.focus();
      setOrdered(undefined);
    }
  }, [newBatch]);
  const hasDraft = Boolean(idea?.revision && !idea.planningCount);
  useLayoutEffect(() => {
    const field = noteField.current;
    if (!field || CSS.supports("field-sizing", "content")) return;
    // Older browsers need an explicit height after typing, draft recovery or rotation.
    const fit = () => {
      const top = field.scrollTop;
      field.style.height = "auto";
      field.style.height = `${field.scrollHeight + field.offsetHeight - field.clientHeight}px`;
      field.scrollTop = top;
    };
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [hasDraft, note]);
  const writing = idea?.status === "queued" || idea?.status === "running";
  const batchLocked = commands.locked("batch", id);
  const revising = commands.locked("revise", id);
  const saving = commands.locked("editIdea", id);
  const blocked = writing || edit !== null || revise !== null || batchLocked || revising || saving;
  function cancelDelete() {
    setConfirmDelete(false);
    deleteButton.current?.focus();
  }
  return <div className="wb idea-page" data-testid="idea-page">
    <div className="idea-navigation">
      <Crumbs parent={idea && { to: paths.generation(idea.generationId), label: "Идеи по брифу" }} current="Идея" />
      {idea && <div className="wb-actions"><span className="wb-help">{modeName(idea.mode)} · Идея {numberLabel(idea.slot)}</span>
        <span role="status"><StatusChip value={idea.status} /></span></div>}
    </div>
    {commands.feedback}<ReadNotice error={error} waiting={!idea} retry={refresh} />
    {idea && <>
      <div className="wb-head"><div>
        <ExpandableTitle>{ideaHeading(idea)}</ExpandableTitle></div></div>
      {idea.status === "failed" && <div className="wb-actions">
        <p className="wb-alert" role="alert">{idea.error ? publicError(idea.error) : "Не удалось подготовить идею."}</p>
        <button className="wb-secondary" data-testid="retry-idea" disabled={commands.locked("retryIdea", id) || edit !== null}
          onClick={() => void commands.send({ kind: "retryIdea", ideaId: id })}>Повторить попытку</button>
      </div>}
      {writing && <p className="wb-brief" role="status">{hasDraft ? "Обновляем сценарий. Пока вы видите предыдущую редакцию." :
        "Здесь появится сценарий. Можно вернуться к списку идей."}</p>}
      {hasDraft && <div className="idea-workspace">
        <section className="wb-panel idea-script">
          <div className="wb-section-head"><h2 ref={scriptHeading} tabIndex={-1}>Сценарий</h2><span className="wb-counter">Редакция {idea.revision}</span></div>
          {edit && edit !== idea.revision && <p className="wb-alert" role="alert">
            Вы правите редакцию {edit}. Скопируйте изменения и нажмите «Отмена», чтобы открыть новую редакцию.</p>}
          {edit ? <IdeaEditor key={rejectedEdit?.id || id} idea={rejectedEdit ? { ...idea, ...rejectedEdit.draft } : idea}
            locked={writing || saving} saving={saving} cancel={closeEditor}
            save={(title, description, steps) => void commands.send({ kind: "editIdea", ideaId: id, expectedRevision: edit, title, description, steps })} />
          : <>
            <p className="wb-description preserve-lines">{idea.description}</p>
            <div className="wb-actions idea-actions">
              <button type="button" className="wb-secondary" data-testid="edit-idea" ref={editButton}
                disabled={writing || revising || saving} onClick={() => { setEdit(idea.revision); setRevise(null); }}>Править текст</button>
              <button type="button" className="wb-link" data-testid="revise-idea" disabled={writing || revising || saving}
                aria-expanded={revise !== null} onClick={() => setRevise(revise ? null : idea.revision)}>
                {revise ? "Закрыть правку" : "Дать замечание"}</button>
              {!revise && !writing && <button type="button" className="wb-link idea-jump" onClick={() => {
                order.current?.focus({ preventScroll: true });
                order.current?.scrollIntoView({ block: "start" });
              }}>К созданию</button>}
              {idea.batches.length > 0 && <button type="button" className="wb-link" onClick={() => latest.current?.focus()}>К результатам</button>}
            </div>
            {revise && <form className="wb-form wb-inset" onSubmit={(e) => {
              e.preventDefault();
              if (!writing && !revising && remark.trim()) void commands.send({ kind: "revise", ideaId: id, expectedRevision: revise, note: remark.trim() });
            }}>
              {revise !== idea.revision && <p className="wb-alert" role="alert">Замечание относится к редакции {revise}.
                Сверьте новый текст и заново откройте форму. Замечание останется в поле.</p>}
              <label className="wb-field">Что изменить в идее?<textarea rows={2} data-testid="revision-note" required autoFocus
                value={remark} disabled={revising} onChange={(e) => setRemark(e.target.value)} /></label>
              <div><button className="wb-secondary" data-testid="submit-revision" disabled={writing || !remark.trim() || revising}>
                Отправить на переработку</button></div>
            </form>}
            <Script idea={idea} />
          </>}
        </section>
        <form className="wb-panel wb-order wb-form" onSubmit={(e) => {
          e.preventDefault();
          if (!blocked) void commands.send({ kind: "batch", ideaId: id, note: note.trim(), expectedRevision: idea.revision, creativeCount });
        }}>
          <h2 tabIndex={-1} ref={order}>{idea.batches.length ? "Новая серия" : "Создать серию"}</h2>
          <label className="wb-field">Что учесть при создании?<textarea ref={noteField} data-testid="batch-note" rows={5} placeholder="Необязательно"
            disabled={batchLocked} value={note} onChange={(e) => setNote(e.target.value)} /></label>
          <div className="wb-form idea-order-actions">
            <CountSelector label={idea.mode === "video" ? "Количество роликов" : "Количество каруселей"} maximum={4}
              value={creativeCount} disabled={batchLocked} onChange={setCreativeCount} />
            {blocked && <p className="wb-help" role="status">{edit !== null || revise !== null ? "Сначала завершите правку сценария." :
              writing ? "Дождитесь обновления сценария." : "Проверяем отправку…"}</p>}
            <button className="wb-primary" data-testid="generate-batch" disabled={blocked}
              onClick={(event) => { if (event.detail > 1) event.preventDefault(); }}>
              Создать {creativeCount} {idea.mode === "video" ? creativeCount === 1 ? "ролик" : "ролика" :
                creativeCount === 1 ? "карусель" : "карусели"}</button>
          </div>
        </form>
      </div>}
      {idea.batches.map((batch, i) => <section key={batch.id} className="wb-batch" data-testid="batch" data-id={batch.id}>
        <div className="wb-section-head">
          <h2 tabIndex={-1} ref={(newBatch ? batch.id === newBatch.id : i === idea.batches.length - 1) ? latest : undefined}>Серия {i + 1}</h2>
          <span className="wb-counter">Редакция {batch.revision}</span></div>
        {batch.note && <p className="wb-note preserve-lines">Учесть при создании: {batch.note}</p>}
        <div className="wb-tiles">{batch.creatives.map((row) => <TilePreview key={row.id} row={row} mode={idea.mode}
          locked={commands.locked("favorite", row.id)} favorite={() => void commands.send({ kind: "favorite", creativeId: row.id, favorite: !row.favorite })} />)}</div>
        {!batch.creatives.length && <p className="wb-help">Все варианты этой серии удалены.</p>}
      </section>)}
      <div className="wb-tail" onKeyDown={(e) => { if (confirmDelete && e.key === "Escape") cancelDelete(); }}>
        <button type="button" className="wb-danger" data-testid="delete-idea" ref={deleteButton}
          aria-expanded={confirmDelete} disabled={commands.locked("deleteIdea", id)}
          onClick={() => setConfirmDelete(!confirmDelete)}>{idea.planningCount ? "Отменить создание идей" : "Удалить идею"}</button>
        {confirmDelete && <div className="wb-actions wb-alert">
          <p>{idea.planningCount ? "Отменить создание всех идей по брифу?" : "Удалить эту идею из списка?"}</p>
          <button type="button" className="wb-secondary" autoFocus onClick={cancelDelete}>Оставить</button>
          <button type="button" className="wb-danger" disabled={commands.locked("deleteIdea", id)}
            onClick={() => void commands.send({ kind: "deleteIdea", ideaId: id })}>{idea.planningCount ? "Да, отменить" : "Да, удалить"}</button>
        </div>}
      </div>
    </>}
  </div>;
}
