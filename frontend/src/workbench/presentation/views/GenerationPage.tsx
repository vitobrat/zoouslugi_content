import { Link } from "react-router-dom";
import { Crumbs, modeName, numberLabel, ReadNotice, StatusChip } from "../components/Common";
import { useSnapshot } from "../hooks";
import { paths } from "../paths";

/** Opens completed slots immediately while the remaining ideas arrive. */
export function GenerationPage({ id }: { id: string }) {
  const { data: item, error, refresh } = useSnapshot("generation", id);
  const ready = item?.ideas.filter((i) => i.revision > 0).length ?? 0;
  return <div className="wb" data-testid="generation-page"><Crumbs current="Генерация" />
    <ReadNotice error={error} waiting={!item} retry={refresh} />
    {item && <>
      <div className="wb-head"><div><p className="eyebrow">{modeName(item.mode)} · Генерация</p>
        <h1>Идеи по брифу</h1></div><StatusChip value={item.status} /></div>
      <section className="wb-brief"><h2>Исходный бриф</h2><p className="preserve-lines">{item.brief}</p>
        {item.attachments.length > 0 && <small>Исходники: {item.attachments.join(", ")}</small>}</section>
      <section className="wb-panel"><div className="wb-section-head"><h2>Идеи</h2>
        <span className="wb-counter" data-testid="ideas-progress" role="status">Готово {ready} из 10</span></div>
        <div className="wb-meter" aria-hidden="true"><i style={{ width: `${ready * 10}%` }} /></div>
        <div className="wb-list">{item.ideas.map((idea) => <Link className="wb-row" to={paths.idea(idea.id)} key={idea.id}
          data-testid="idea-row" data-id={idea.id} data-slot={idea.slot} data-status={idea.status}>
          <span className="wb-index" aria-hidden="true">{numberLabel(idea.slot)}</span>
          <div className="wb-row-body"><strong>{idea.title || `Идея ${idea.slot}`}</strong>
            <small>{idea.error || (idea.revision ? `Редакция ${idea.revision}` : idea.status === "running" ? "Pi пишет сценарий" : "Ожидает автора")}</small></div>
          <StatusChip value={idea.status} /><span className="wb-arrow" aria-hidden="true">→</span>
        </Link>)}</div>
        {item.ideas.length < 10 && <p className="wb-help">Идей в списке: {item.ideas.length}. Удалённые идеи не заменяются.</p>}
      </section>
    </>}
  </div>;
}
