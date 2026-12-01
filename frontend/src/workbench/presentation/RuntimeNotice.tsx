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
  return <aside className="notice" aria-label="Вход на сервере" data-testid="runtime-notice">
    {data.piMissing && <p data-testid="pi-login-hint">Для генерации идей и материалов войдите в Pi на сервере: <code>scripts/server-auth.sh pi-login</code>.</p>}
    {data.codexMissing && <p data-testid="codex-login-hint">Для новых иллюстраций войдите в Codex на сервере: <code>scripts/server-auth.sh codex-login</code>.
      {" "}Карусели и видео без новых иллюстраций можно готовить с одним входом в Pi.</p>}
  </aside>;
}
