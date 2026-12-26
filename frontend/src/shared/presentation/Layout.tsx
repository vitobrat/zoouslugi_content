import { useLayoutEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import logo from "../../../../brand_assets/logos/LogoZoouslugi.svg";
import { paths } from "../../workbench/presentation/paths";

export interface ListPosition {
  key: string;
  query: string;
  id: string;
}

function pageName(path: string) {
  if (path === paths.home) return "Мои генерации";
  if (path === paths.newGeneration) return "Новая генерация";
  if (path === paths.archive) return "Предыдущие работы";
  if (path.startsWith("/generations/")) return "Идеи по брифу";
  if (path.startsWith("/ideas/")) return "Идея";
  if (path.startsWith("/creatives/")) return "Креатив";
  return "Страница не найдена";
}

/** Keeps the brand shell separate from the request context's use cases. */
export function Layout() {
  const { pathname } = useLocation();
  const main = useRef<HTMLElement>(null);
  const previous = useRef(pathname);
  const [position, remember] = useState<ListPosition>();
  const [size, setSize] = useState(() => {
    try {
      const saved = localStorage.getItem("pi-studio.ui-size");
      return saved === "large" || saved === "larger" ? saved : "normal";
    } catch { return "normal"; }
  });
  useLayoutEffect(() => {
    document.documentElement.dataset.uiSize = size;
    try { localStorage.setItem("pi-studio.ui-size", size); } catch { /* Storage is optional. */ }
  }, [size]);
  useLayoutEffect(() => {
    const name = pageName(pathname);
    document.title = `${name} · Контент-студия ЗооУслуг`;
    if (previous.current === pathname) return;
    previous.current = pathname;
    if (main.current !== document.activeElement && main.current?.contains(document.activeElement)) return;
    window.scrollTo(0, 0);
    main.current?.focus({ preventScroll: true });
  }, [pathname]);
  return (
    <div className="app-shell">
      <a className="skip-link" href="#workspace" onClick={(event) => {
        event.preventDefault(); main.current?.focus();
      }}>К содержимому</a>
      <header className="app-header">
        <Link to={paths.home} className="brand-link" aria-label="ЗооУслуги · Контент-студия · Главная">
          <img src={logo} alt="ЗооУслуги" width="136" height="21" />
          <span>Контент-студия</span>
        </Link>
        <NavLink to={paths.archive} className="archive-link" data-testid="legacy-requests"
          aria-label="Архив · Предыдущие работы">Архив</NavLink>
        <label className="ui-size"><span>Размер интерфейса</span>
          <select value={size} onChange={(event) => setSize(event.target.value)}>
            <option value="normal">Обычный</option>
            <option value="large">Крупный</option>
            <option value="larger">Ещё крупнее</option>
          </select>
        </label>
      </header>
      <main id="workspace" ref={main} tabIndex={-1} aria-label={pageName(pathname)} className="workspace">
        <Outlet context={{ position, remember }} />
      </main>
    </div>
  );
}
