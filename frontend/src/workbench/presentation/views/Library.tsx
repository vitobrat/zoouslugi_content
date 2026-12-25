import { Link } from "react-router-dom";
import { useSnapshot } from "../hooks";
import { paths } from "../paths";
import { RuntimeNotice } from "../RuntimeNotice";
import { modeName, numberLabel, ReadNotice, StatusChip } from "../components/Common";

const date = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short", year: "numeric" });

/** Lists work by brief; batches and versions never become library entries. */
export function Library() {
  const { data: rows, error, refresh } = useSnapshot("list", "");
  return <div className="wb" data-testid="generation-library">
    <div className="wb-head"><div><p className="eyebrow">Рабочее пространство</p>
      <h1>Мои генерации</h1><p className="wb-sub">Брифы, идеи и материалы вашей студии.</p></div>
      <Link to={paths.newGeneration} data-testid="new-generation" className="wb-primary">Новая генерация <span aria-hidden="true">+</span></Link>
    </div>
    <RuntimeNotice />
    <section className="wb-panel"><div className="wb-section-head"><h2>Все генерации</h2>
      {rows && <span className="wb-counter">{rows.length}</span>}</div>
      <ReadNotice error={error} waiting={!rows} retry={refresh} />
      {rows?.length === 0 && <div className="wb-empty"><span className="wb-empty-mark" aria-hidden="true">01</span>
        <h3>С чего начнём?</h3><p>По одному брифу можно заказать от одной до десяти идей для карусели или видео.</p></div>}
      <div className="wb-list">{rows?.map((row, i) => <Link className="wb-row" key={row.id} to={paths.generation(row.id)}
        data-testid="generation-row" data-id={row.id}>
        <span className="wb-index" aria-hidden="true">{numberLabel(i + 1)}</span>
        <div className="wb-row-body"><strong>{row.brief}</strong><small>{modeName(row.mode)} · {date.format(row.createdAt)}</small></div>
        <StatusChip value={row.status} /><span aria-hidden="true" className="wb-arrow">→</span>
      </Link>)}</div>
    </section>
    <Link to={paths.archive} className="wb-archive" data-testid="legacy-requests"><span><strong>Предыдущие работы</strong>
      <small>Запросы и готовые файлы из прежней студии</small></span><span aria-hidden="true">→</span></Link>
  </div>;
}
