import { Link, Outlet } from "react-router-dom";
import { requestsPaths } from "../../creation/presentation/requests-paths";

/** Keeps the brand shell separate from the request context's use cases. */
export function Layout() {
  return (
    <div className="app-shell">
      <a className="skip-link" href="#workspace">К содержимому</a>
      <header className="app-header">
        <Link to={requestsPaths.studio()} className="brand-link" aria-label="Pi · Главная">
          <span className="brand-mark">Pi<span aria-hidden="true">.</span></span>
          <span className="brand-name">ЗооУслуги<span>Контент-студия</span></span>
        </Link>
        <span className="local-label"><span aria-hidden="true">●</span> Локально</span>
      </header>
      <main id="workspace" className="workspace"><Outlet /></main>
    </div>
  );
}
