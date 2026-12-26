import { useLayoutEffect, useRef, useState } from "react";
import { Link, useLocation, useOutletContext } from "react-router-dom";
import type { ListPosition } from "../../../shared/presentation/Layout";
import { BriefSearch } from "../../../shared/presentation/BriefSearch";
import { briefPreview, briefSearch } from "../../../shared/presentation/brief-search";
import { useSnapshot } from "../hooks";
import { paths } from "../paths";
import { RuntimeNotice } from "../RuntimeNotice";
import { modeName, ReadNotice, StatusChip } from "../components/Common";

const date = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
});

/** Returns to the same brief on Back without storing search terms in the URL. */
export function Library() {
  const { data: rows, error, refresh } = useSnapshot("list", "");
  const { key } = useLocation();
  const { position, remember } = useOutletContext<{
    position?: ListPosition;
    remember: (position: ListPosition) => void;
  }>();
  const [back] = useState(position?.key === key ? position : undefined);
  const [query, setQuery] = useState(back?.query ?? "");
  const link = useRef<HTMLAnchorElement>(null);
  const ready = !!rows;
  useLayoutEffect(() => {
    if (ready && (document.activeElement === document.body || document.activeElement?.id === "workspace")) {
      link.current?.focus();
    }
  }, [ready]);
  const matches = briefSearch(query);
  const visible = rows?.filter((row) => matches(row.brief));
  return <div className="wb library" data-testid="generation-library">
    <div className="wb-head">
      <h1>Мои генерации</h1>
      <Link to={paths.newGeneration} data-testid="new-generation" className="wb-primary">
        <span aria-hidden="true">+</span> Новая генерация
      </Link>
    </div>
    <RuntimeNotice />
    <ReadNotice error={error} waiting={!rows} retry={refresh} />
    {rows && visible && (rows.length === 0
      ? <section className="wb-panel wb-empty">
          <h2 className="visually-hidden">Пока нет генераций</h2>
          <h3>С чего начнём?</h3>
          <p>Опишите замысел и выберите формат. По одному брифу можно получить от 1 до 10 идей для карусели или видео.</p>
        </section>
      : <>
          <BriefSearch label="Поиск по брифам" value={query} change={setQuery} count={visible.length} />
          {visible.length === 0
            ? <p className="wb-empty">Брифов не найдено. Попробуйте другие слова.</p>
            : <ul className="wb-panel wb-list" aria-label="Генерации">
                {visible.map((row) => <li key={row.id}>
                  <Link ref={back?.id === row.id ? link : undefined} to={paths.generation(row.id)}
                    onClick={() => remember({ key, query, id: row.id })}
                    className="wb-row" data-testid="generation-row" data-id={row.id}>
                    <div className="wb-row-body">
                      <strong>{briefPreview(row.brief, query)}</strong>
                      <small>{modeName(row.mode)} · {date.format(row.createdAt)}</small>
                    </div>
                    <StatusChip value={row.status} />
                    <span aria-hidden="true" className="wb-arrow">→</span>
                  </Link>
                </li>)}
              </ul>}
        </>)}
  </div>;
}
