import { useEffect } from "react";
import { useWorkbench } from "../application/workbench.store";
import { useSnapshot } from "./hooks";

/** Shows server login instructions only for explicitly missing credentials. */
export function RuntimeNotice() {
  const { data, error } = useSnapshot("runtime", "", false);
  useEffect(() => {
    const refresh = () => { void useWorkbench.getState().load("runtime", ""); };
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, []);
  if (!data || error || (!data.piMissing && !data.codexMissing)) return null;
  return <aside className="notice" role="status" aria-label="Доступ к генерации" data-testid="runtime-notice">
    {data.piMissing && <p data-testid="pi-login-hint">Для генерации идей и материалов попросите администратора войти в Pi на сервере студии.</p>}
    {data.codexMissing && <p data-testid="codex-login-hint">Для новых иллюстраций нужен вход в Codex на сервере студии.
      {" "}Без новых иллюстраций достаточно входа в Pi.</p>}
  </aside>;
}
