import { useState } from "react";
import { useNavigate } from "react-router-dom";
import type { CreativeRow, Mode, Mutation } from "../../domain/workbench";
import { useCommands } from "../Commands";
import { Crumbs, modeName, numberLabel, ReadNotice, StatusChip } from "../components/Common";
import { IdeaEditor } from "../components/IdeaEditor";
import { CreativeTile } from "../components/CreativeTile";
import { useSnapshot } from "../hooks";
import { paths } from "../paths";

function TilePreview(props: { row: CreativeRow; mode: Mode; locked: boolean; favorite: () => void }) {
  // A queued chat turn can already have a downloadable original.
  const active = props.row.status === "queued" || props.row.status === "running";
  const { data } = useSnapshot("creative", props.row.id, active);
  return <CreativeTile {...props} detail={data} />;
}

/** Edits a text idea independently from the batches produced from its revisions. */
export function IdeaPage({ id }: { id: string }) {
  const navigate = useNavigate();
  const { data: idea, error, refresh } = useSnapshot("idea", id);
  const [edit, setEdit] = useState(false);
  const [revise, setRevise] = useState(false);
  const [remark, setRemark] = useState("");
  const [note, setNote] = useState("");
  const [rejectedEdit, setRejectedEdit] = useState<{ id: string; draft: Extract<Mutation, { kind: "editIdea" }> }>();
  const commands = useCommands(paths.idea(id), (receipt) => {
    switch (receipt.command.kind) {
      case "deleteIdea": void navigate(idea ? paths.generation(idea.generationId) : paths.home, { replace: true }); break;
      case "editIdea": setEdit(false); setRejectedEdit(undefined); break;
      case "revise": setRevise(false); setRemark(""); break;
      case "batch": setNote(""); break;
    }
  }, ({ command, id: receiptId }) => {
    if (command.kind === "batch") setNote(command.note);
    if (command.kind === "revise") { setRemark(command.note); setRevise(true); setEdit(false); }
    if (command.kind === "editIdea") { setRejectedEdit({ id: receiptId, draft: command }); setEdit(true); setRevise(false); }
  });
  const hasDraft = Boolean(idea?.revision);
  const hasBatches = Boolean(idea?.batches.length);
  const writing = idea?.status === "queued" || idea?.status === "running";
  return <div className="wb" data-testid="idea-page"><Crumbs parent={idea && { to: paths.generation(idea.generationId), label: "Идеи по брифу" }} current="Идея" />
    {commands.feedback}<ReadNotice error={error} waiting={!idea} retry={refresh} />
    {idea && <>
      <div className="wb-head"><div><p className="eyebrow">{modeName(idea.mode)} · Идея {numberLabel(idea.slot)}</p>
        <h1>{idea.title || `Идея ${idea.slot}`}</h1></div><StatusChip value={idea.status} /></div>
      {idea.error && <p className="wb-alert" role="alert">{idea.error}</p>}
      {idea.status === "failed" && <button className="wb-secondary" data-testid="retry-idea" disabled={commands.locked("retryIdea", id)}
        onClick={() => void commands.send({ kind: "retryIdea", ideaId: id })}>Повторить эту идею</button>}
      {!hasDraft && <p className="wb-brief">{idea.status === "failed" ? "Сценария пока нет." : "Здесь появятся описание и сценарий, когда автор подготовит идею."}</p>}
      {hasDraft && <>
        <section className="wb-panel"><div className="wb-section-head"><h2>Черновик сценария</h2><span className="wb-counter">Редакция {idea.revision}</span></div>
          {edit ? <IdeaEditor key={rejectedEdit?.id || id} idea={rejectedEdit ? { ...idea, ...rejectedEdit.draft } : idea}
            locked={writing || commands.locked("editIdea", id)} cancel={() => { setEdit(false); setRejectedEdit(undefined); }}
            save={(title, description, steps) => void commands.send({ kind: "editIdea", ideaId: id, title, description, steps })} />
          : <><p className="wb-description preserve-lines">{idea.description}</p>
            <ol className="wb-steps">{idea.steps.map((step, i) => <li key={i}><span>{idea.mode === "video" ? "Сцена" : "Карточка"} {i + 1}</span><p>{step}</p></li>)}</ol>
            <div className="wb-actions"><button className="wb-secondary" data-testid="edit-idea" disabled={writing} onClick={() => { setEdit(true); setRevise(false); }}>Редактировать</button>
              <button className="wb-link" data-testid="revise-idea" disabled={writing} aria-expanded={revise} onClick={() => setRevise(!revise)}>Переработать идею</button></div>
          </>}
          {revise && <form className="wb-form wb-inset" onSubmit={(e) => {
            e.preventDefault(); if (remark.trim()) void commands.send({ kind: "revise", ideaId: id, note: remark.trim() });
          }}>
            <label className="wb-field">Что изменить в идее?<textarea rows={2} data-testid="revision-note" required value={remark}
              disabled={commands.locked("revise", id)} onChange={(e) => setRemark(e.target.value)} /></label>
            <div><button className="wb-secondary" data-testid="submit-revision" disabled={writing || !remark.trim() || commands.locked("revise", id)}>Отправить на переработку</button></div>
          </form>}
        </section>
        <form className="wb-panel wb-order wb-form" onSubmit={(e) => {
          e.preventDefault(); void commands.send({ kind: "batch", ideaId: id, note: note.trim(), expectedRevision: idea.revision });
        }}>
          <div><p className="eyebrow">Производство</p><h2>{hasBatches ? "Новая четвёрка" : "Четыре исполнения идеи"}</h2>
            <p className="wb-help">{writing ? "Идея на переработке. Когда появится новая редакция, можно будет заказать четыре варианта." :
              `Один сценарий, ${idea.mode === "video" ? "четыре ролика" : "четыре карусели"}. Для этой серии сохранится редакция ${idea.revision}.`}</p></div>
          <label className="wb-field">Что учесть при создании?<textarea data-testid="batch-note" rows={2} placeholder="Необязательно"
            disabled={commands.locked("batch", id)} value={note} onChange={(e) => setNote(e.target.value)} /></label>
          <div><button className="wb-primary" data-testid="generate-batch" disabled={edit || writing || commands.locked("batch", id)}
            onClick={(event) => { if (event.detail > 1) event.preventDefault(); }}>
            {hasBatches ? "Ещё 4 варианта" : "Сгенерировать 4 креатива"}</button></div>
        </form>
      </>}
      {idea.batches.map((batch, i) => <section key={batch.id} className="wb-batch" data-testid="batch" data-id={batch.id}>
        <div className="wb-section-head"><h2>Четвёрка {i + 1}</h2><span className="wb-counter">Редакция {batch.revision}</span></div>
        {batch.note && <p className="wb-note preserve-lines">Учесть при создании: {batch.note}</p>}
        <div className="wb-tiles">{batch.creatives.map((row) => <TilePreview key={row.id} row={row} mode={idea.mode}
          locked={commands.locked("favorite", row.id)} favorite={() => void commands.send({ kind: "favorite", creativeId: row.id, favorite: !row.favorite })} />)}</div>
        {!batch.creatives.length && <p className="wb-help">Все варианты этой четвёрки удалены.</p>}
      </section>)}
      <div className="wb-tail"><button className="wb-danger" data-testid="delete-idea" disabled={commands.locked("deleteIdea", id)}
        onClick={() => { if (window.confirm("Удалить эту идею из списка?")) void commands.send({ kind: "deleteIdea", ideaId: id }); }}>Удалить идею</button></div>
    </>}
  </div>;
}
