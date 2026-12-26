import { useEffect, useRef } from "react";
import { useWorkbench } from "../application/workbench.store";
import type { Mutation, Receipt } from "../domain/workbench";
import { useIsMounted } from "./hooks";
import { commandNames } from "./components/Common";
import { paths } from "./paths";
import { publicError } from "./publicError";

function belongsTo(receipt: Receipt, owner: string) {
  const c = receipt.command;
  return receipt.owner === owner || (c.kind === "favorite" && owner === paths.creative(c.creativeId));
}

function summary(c: Mutation) {
  if ("text" in c) return c.text;
  if ("note" in c) return c.note;
  if ("title" in c) return c.title;
  return "";
}

/** Shares durable write state across action forms on a single page. */
export function useCommands(owner: string, after?: (receipt: Receipt) => void, restoreDraft?: (receipt: Receipt) => void) {
  const initialized = useWorkbench((s) => s.initialized);
  const journalError = useWorkbench((s) => s.journalError);
  const pending = useWorkbench((s) => s.pending);
  const busy = useWorkbench((s) => s.busy);
  const rejected = useWorkbench((s) => s.rejected[owner]);
  const notice = useWorkbench((s) => s.notices[owner]);
  const mounted = useIsMounted();
  const onAccepted = useRef(after);
  onAccepted.current = after;
  const onRejected = useRef(restoreDraft);
  onRejected.current = restoreDraft;
  const alert = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (rejected) onRejected.current?.(rejected);
  }, [rejected]);
  useEffect(() => {
    if (!notice || document.activeElement !== document.body) return;
    alert.current?.focus({ preventScroll: true });
    alert.current?.scrollIntoView({ block: "nearest" });
  }, [notice, rejected]);
  const seen = useRef(new Set<string>());
  const entries = Object.values(pending).filter((entry) => belongsTo(entry.receipt, owner));
  useEffect(() => { void useWorkbench.getState().initialize(); }, []);
  async function accepted(receipt: Receipt | null) {
    if (receipt && mounted.current) onAccepted.current?.(receipt);
    return Boolean(receipt && mounted.current);
  }
  useEffect(() => {
    for (const { receipt, sending } of Object.values(pending)) {
      if (!belongsTo(receipt, owner) || seen.current.has(receipt.id)) continue;
      seen.current.add(receipt.id);
      if (!sending) void useWorkbench.getState().recover(receipt.key, false).then(accepted);
    }
  }, [owner, pending]); // Only check persisted commands once per visit.
  return {
    locked: (kind: Mutation["kind"], target: string) => !initialized || Boolean(pending[`${kind}:${target}`] || busy[`${kind}:${target}`]),
    send: (command: Mutation) => useWorkbench.getState().send(owner, command).then(accepted),
    feedback: <>
      {(journalError || notice) && <p ref={alert} tabIndex={-1} className="wb-alert" role="alert">
        {publicError(journalError || notice)}
      </p>}
      {entries.filter((entry) => entry.sending).map(({ receipt }) => <p role="status" key={receipt.id} className="wb-loading">
        {commandNames[receipt.command.kind]}: ждём подтверждения…
      </p>)}
      {entries.filter((entry) => !entry.sending).map(({ receipt }) => <div key={receipt.id} className="wb-alert" data-testid="pending-command">
        <strong role="status">{commandNames[receipt.command.kind]}
          {receipt.command.kind === "batch" && ` (исполнений: ${receipt.command.creativeCount ?? 4})`}: нет подтверждения.</strong>
        {summary(receipt.command) && <details><summary>Что было отправлено</summary><p className="preserve-lines">{summary(receipt.command)}</p>
          {receipt.command.kind === "generate" && receipt.command.files.length > 0 && <p>Исходники: {receipt.command.files.map((file) => file.name).join(", ")}.</p>}
        </details>}
        <p>Сначала проверим, принято ли действие. Повторим запрос, только если подтверждения нет.</p>
        <button className="wb-secondary" type="button" disabled={busy[receipt.key]} onClick={() => {
          void useWorkbench.getState().recover(receipt.key, true).then(accepted);
        }}>Проверить и повторить</button>
      </div>)}
    </>,
  };
}
