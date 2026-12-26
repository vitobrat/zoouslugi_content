import { Link } from "react-router-dom";
import { Crumbs, modeName, numberLabel, ReadNotice, StatusChip } from "../components/Common";
import { useSnapshot } from "../hooks";
import { paths } from "../paths";
import { ideaHeading, ideaPreview } from "../scenario";
import { publicError } from "../publicError";
import "../ideas.css";

/** Opens completed slots immediately while the remaining ideas arrive. */
export function GenerationPage({ id }: { id: string }) {
  const { data: item, error, refresh } = useSnapshot("generation", id);
  const ready = item?.ideas.filter((i) => i.revision > 0 && !i.planningCount).length ?? 0;
  return <div className="wb idea-list" data-testid="generation-page"><Crumbs current="Идеи по брифу" />
    <ReadNotice error={error} waiting={!item} retry={refresh} />
    {item && <>
      <div className="wb-head">
        <h1>Идеи по брифу</h1>
        <div className="wb-actions">
          <span>{modeName(item.mode)}</span>
          {item.status !== "ready" && <StatusChip value={item.status} />}
          {item.ideas.length > 0 && <span className="wb-counter" data-testid="ideas-progress" role="status">
            Готово {ready} из {item.ideaCount}</span>}
        </div>
      </div>
      {item.ideas.length ? <section className="wb-panel" aria-label="Выберите идею">
        {ready < item.ideaCount && <div className="wb-meter" aria-hidden="true"><i style={{ width: `${100 * ready / item.ideaCount}%` }} /></div>}
        <div className="wb-list">{item.ideas.map((idea) => {
          const preview = ideaPreview(idea, item.mode);
          return <Link className="wb-row" to={paths.idea(idea.id)} key={idea.id}
          data-testid="idea-row" data-id={idea.id} data-slot={idea.slot} data-status={idea.status}>
          <span className="wb-index" aria-hidden="true">{numberLabel(idea.slot)}</span>
          <div className="wb-row-body"><strong>{ideaHeading(idea)}</strong>
            {preview && <span className="idea-preview">{preview}</span>}
            {idea.status === "failed" && <small>{publicError(idea.error)} Открыть и повторить</small>}
          </div>
          {(item.status !== "ready" || idea.status !== "ready") && <StatusChip value={idea.status} />}
          <span className="wb-arrow" aria-hidden="true">→</span>
          </Link>;
        })}</div>
        {item.ideas.length < item.ideaCount && !item.ideas.some(i => i.planningCount) &&
          <p className="wb-help">Идей в списке: {item.ideas.length}. Удалённые идеи не заменяются.</p>}
      </section> : <section className="wb-panel"><h2>Идей больше нет</h2>
        <Link className="wb-link" to={paths.newGeneration}>Создать новую генерацию</Link>
      </section>}
      <section className="wb-brief"><h2>Исходный бриф</h2><p className="preserve-lines">{item.brief}</p>
        {item.attachments.length > 0 && <small>Исходники: {item.attachments.join(", ")}</small>}</section>
    </>}
  </div>;
}
