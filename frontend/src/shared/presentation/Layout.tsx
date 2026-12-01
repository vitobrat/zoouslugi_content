import { useEffect, useRef } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";
import { paths } from "../../workbench/presentation/paths";

/** Keeps the brand shell separate from the request context's use cases. */
export function Layout() {
  const { pathname } = useLocation();
  const main = useRef<HTMLElement>(null);
  useEffect(() => { window.scrollTo(0, 0); }, [pathname]);
  return (
    <div className="app-shell">
      <a className="skip-link" href="#workspace" onClick={(event) => {
        event.preventDefault(); main.current?.focus();
      }}>К содержимому</a>
      <header className="app-header">
        <Link to={paths.home} className="brand-link" aria-label="Pi · Главная">
          <span className="brand-mark">Pi<span aria-hidden="true">.</span></span>
          <span className="brand-name">ЗооУслуги<span>Контент-студия</span></span>
        </Link>
        <span className="local-label"><span aria-hidden="true">●</span> Локально</span>
      </header>
      <main id="workspace" ref={main} tabIndex={-1} className="workspace"><Outlet /></main>
    </div>
  );
}
