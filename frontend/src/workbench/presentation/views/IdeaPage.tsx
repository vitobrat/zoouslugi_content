import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useWorkbench } from "../../application/workbench.store";
import type { CreativeRow, IdeaSource, Mode, Mutation } from "../../domain/workbench";
import { useCommands } from "../Commands";
import { Crumbs, modeName, numberLabel, ReadNotice, StatusChip } from "../components/Common";
import { IdeaEditor } from "../components/IdeaEditor";
import { CreativeTile } from "../components/CreativeTile";
import { CountSelector } from "../components/CountSelector";
import { useSnapshot } from "../hooks";
import { paths } from "../paths";

function Reference({ item }: {item: IdeaSource}) {
  return <section>
    {item.roles.length > 0 && <p><strong>{item.roles.join(" · ")}</strong></p>}
    <a className="wb-link" href={item.source} target="_blank" rel="noopener noreferrer">{item.source}</a>
    {(item.likes !== null || item.comments !== null) && <p className="wb-help">
      На момент выбора: лайки — {item.likes?.toLocaleString("ru-RU") ?? "нет данных"},
      {" "}комментарии — {item.comments?.toLocaleString("ru-RU") ?? "нет данных"}</p>}
    <p>{item.observation}</p>
  </section>;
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
  const commands = useCommands(paths.idea(id), (receipt) => {
    switch (receipt.command.kind) {
      case "deleteIdea": void navigate(idea ? paths.generation(idea.generationId) : paths.home, { replace: true }); break;
      case "editIdea": setEdit(null); setRejectedEdit(undefined); break;
      case "revise": setRevise(null); setRemark(""); break;
      case "batch": setNote(""); break;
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
  const hasDraft = Boolean(idea?.revision);
  const reference = idea?.originalReference;
  const hasBatches = Boolean(idea?.batches.length);
  const writing = idea?.status === "queued" || idea?.status === "running";
  return <div className="wb" data-testid="idea-page"><Crumbs parent={idea && { to: paths.generation(idea.generationId), label: "Идеи по брифу" }} current="Идея" />
    {commands.feedback}<ReadNotice error={error} waiting={!idea} retry={refresh} />
    {idea && <>
      <div className="wb-head"><div><p className="eyebrow">{modeName(idea.mode)} · Идея {numberLabel(idea.slot)}</p>
         <h1>{idea.planningCount ? "Подбор сюжетов по брифу" : idea.title || `Идея ${idea.slot}`}</h1></div><StatusChip value={idea.status} /></div>
        {idea.direction && <p className="wb-brief"><strong>Подсказка автору: </strong>{idea.direction}</p>}
      {reference && <details className="wb-brief wb-reference">
        <summary>{reference.supporting.length ? "Референсы" : "Референс"} исходной идеи · просмотрено источников: {reference.inspected}</summary>
        <Reference item={reference} />
        <p><strong>Почему выбран этот пример. </strong>{reference.comparison}</p>
        {reference.supporting.map(item => <Reference key={item.source} item={item} />)}
        <p><strong>Как адаптировали для ЗооУслуг. </strong>{reference.adaptation}</p>
      </details>}
      {idea.error && <p className="wb-alert" role="alert">{idea.error}</p>}
      {idea.status === "failed" && <button className="wb-secondary" data-testid="retry-idea" disabled={commands.locked("retryIdea", id)}
         onClick={() => void commands.send({ kind: "retryIdea", ideaId: id })}>{idea.planningCount ? "Повторить подбор сюжетов" : "Повторить эту идею"}</button>}
      {!hasDraft && <p className="wb-brief">{idea.status === "failed" ? "Сценария пока нет." : "Здесь появятся описание и сценарий, когда автор подготовит идею."}</p>}
      {hasDraft && <>
        <section className="wb-panel"><div className="wb-section-head"><h2>Черновик сценария</h2><span className="wb-counter">Редакция {idea.revision}</span></div>
          {edit && edit !== idea.revision && <p className="wb-help">Вы правите редакцию {edit}. Скопируйте свои изменения и нажмите «Отмена», чтобы открыть новую редакцию.</p>}
          {edit ? <IdeaEditor key={rejectedEdit?.id || id} idea={rejectedEdit ? { ...idea, ...rejectedEdit.draft } : idea}
            locked={writing || commands.locked("editIdea", id)} cancel={() => { setEdit(null); setRejectedEdit(undefined); }}
            save={(title, description, steps) => void commands.send({ kind: "editIdea", ideaId: id, expectedRevision: edit, title, description, steps })} />
          : <><p className="wb-description preserve-lines">{idea.description}</p>
            <ol className="wb-steps">{idea.steps.map((step, i) => <li key={i}><span>{idea.mode === "video" ? "Сцена" : "Карточка"} {i + 1}</span><p>{step}</p></li>)}</ol>
            <div className="wb-actions"><button className="wb-secondary" data-testid="edit-idea" disabled={writing} onClick={() => { setEdit(idea.revision); setRevise(null); }}>Редактировать</button>
              <button className="wb-link" data-testid="revise-idea" disabled={writing} aria-expanded={revise !== null} onClick={() => setRevise(revise ? null : idea.revision)}>Переработать идею</button></div>
          </>}
          {revise && <form className="wb-form wb-inset" onSubmit={(e) => {
            e.preventDefault(); if (remark.trim()) void commands.send({ kind: "revise", ideaId: id, expectedRevision: revise, note: remark.trim() });
          }}>
            {revise !== idea.revision && <p className="wb-help">Замечание относится к редакции {revise}. Сверьте новый текст и заново откройте форму. Замечание останется в поле.</p>}
            <label className="wb-field">Что изменить в идее?<textarea rows={2} data-testid="revision-note" required value={remark}
              disabled={commands.locked("revise", id)} onChange={(e) => setRemark(e.target.value)} /></label>
            <div><button className="wb-secondary" data-testid="submit-revision" disabled={writing || !remark.trim() || commands.locked("revise", id)}>Отправить на переработку</button></div>
          </form>}
        </section>
        <form className="wb-panel wb-order wb-form" onSubmit={(e) => {
          e.preventDefault(); void commands.send({ kind: "batch", ideaId: id, note: note.trim(), expectedRevision: idea.revision, creativeCount });
        }}>
          <div><p className="eyebrow">Производство</p><h2>{hasBatches ? "Новая серия" : "Исполнения идеи"}</h2>
            <p className="wb-help">{writing ? "Заказать исполнения можно после переработки идеи." :
              `Каждое исполнение — отдельн${idea.mode === "video" ? "ый ролик" : "ая карусель"} по редакции ${idea.revision}.`}</p></div>
           <CountSelector label="Количество исполнений" maximum={4} value={creativeCount}
             disabled={commands.locked("batch", id)} onChange={setCreativeCount} />
           {idea.direction && <p className="wb-help">При заказе серии Pi подберёт визуальное решение для каждого исполнения этого сценария.</p>}
          <label className="wb-field">Что учесть при создании?<textarea data-testid="batch-note" rows={2} placeholder="Необязательно"
            disabled={commands.locked("batch", id)} value={note} onChange={(e) => setNote(e.target.value)} /></label>
          <div><button className="wb-primary" data-testid="generate-batch" disabled={edit !== null || writing || commands.locked("batch", id)}
            onClick={(event) => { if (event.detail > 1) event.preventDefault(); }}>
            Сгенерировать {creativeCount} {creativeCount === 1 ? "креатив" : "креатива"}</button></div>
        </form>
      </>}
      {idea.batches.map((batch, i) => <section key={batch.id} className="wb-batch" data-testid="batch" data-id={batch.id}>
        <div className="wb-section-head"><h2>Серия {i + 1}</h2><span className="wb-counter">Редакция {batch.revision}</span></div>
        {batch.note && <p className="wb-note preserve-lines">Учесть при создании: {batch.note}</p>}
        <div className="wb-tiles">{batch.creatives.map((row) => <TilePreview key={row.id} row={row} mode={idea.mode}
          locked={commands.locked("favorite", row.id)} favorite={() => void commands.send({ kind: "favorite", creativeId: row.id, favorite: !row.favorite })} />)}</div>
        {!batch.creatives.length && <p className="wb-help">Все варианты этой серии удалены.</p>}
      </section>)}
      <div className="wb-tail"><button className="wb-danger" data-testid="delete-idea" disabled={commands.locked("deleteIdea", id)}
         onClick={() => { if (window.confirm(idea.planningCount ? "Отменить подбор для всей пачки?" : "Удалить эту идею из списка?")) void commands.send({ kind: "deleteIdea", ideaId: id }); }}>{idea.planningCount ? "Отменить подбор" : "Удалить идею"}</button></div>
    </>}
  </div>;
}
