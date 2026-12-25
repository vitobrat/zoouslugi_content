import { create } from "zustand";
import { mutationKey, type CodexCatalog, type Mutation, type Creative, type Generation, type GenerationRow, type Idea, type Receipt } from "../domain/workbench";
import { CommandJournal } from "../infrastructure/command-journal";
import { WorkbenchApi, errorText, httpStatus } from "../infrastructure/workbench-api";
import { assemble } from "../infrastructure/workbench.assembler";

export interface Resources {
  list: readonly GenerationRow[];
  generation: Generation;
  idea: Idea;
  creative: Creative;
  runtime: { piMissing: boolean; codexMissing: boolean };
  codex: CodexCatalog;
}
export type Kind = keyof Resources;
type Cache = { [K in Kind]: Record<string, Resources[K] | undefined> };
interface Pending { receipt: Receipt; sending: boolean }
interface Store {
  cache: Cache;
  readErrors: Record<string, string>;
  pending: Record<string, Pending>;
  busy: Record<string, boolean>;
  rejected: Record<string, Receipt | undefined>;
  notices: Record<string, string>;
  initialized: boolean;
  journalError: string;
  epoch: number;
  initialize: () => Promise<void>;
  load: (kind: Kind, id: string, force?: boolean) => Promise<void>;
  send: (owner: string, command: Mutation) => Promise<Receipt | null>;
  recover: (key: string, replay: boolean) => Promise<Receipt | null>;
}
const api = new WorkbenchApi();
const journal = new CommandJournal();
const queries = {
  codex: async () => (await api.codex()).data,
  runtime: async () => {
    const { data } = await api.runtime();
    return { piMissing: data?.pi === "missing", codexMissing: data?.codex === "missing" };
  },
  list: async () => assemble.list((await api.list()).data),
  generation: async (id: string) => assemble.generation((await api.generation(id)).data),
  idea: async (id: string) => assemble.idea((await api.idea(id)).data),
  creative: async (id: string) => assemble.creative((await api.creative(id)).data),
};

/** Coordinates reads, per-intent locks, durable submissions and explicit replay. */
export const useWorkbench = create<Store>()((set, get) => {
  let init: Promise<void> | undefined;
  const observed = new Map<string, string>();
  const reads = new Map<string, Promise<void>>();
  function mark(receipt: Receipt, sending: boolean) {
    set((s) => ({ pending: { ...s.pending, [receipt.key]: { receipt, sending } } }));
  }
  function unmark(receipt: Receipt) {
    set((s) => {
      if (s.pending[receipt.key]?.receipt.id !== receipt.id) return s;
      const pending = { ...s.pending };
      delete pending[receipt.key];
      return { pending };
    });
  }
  function notice(owner: string, text: string) {
    set((s) => ({ notices: { ...s.notices, [owner]: text } }));
  }
  async function settle(receipt: Receipt) {
    await journal.finish(receipt);
    observed.set(receipt.key, receipt.id);
    unmark(receipt);
    notice(receipt.owner, "");
    set((s) => ({ epoch: s.epoch + 1 }));
    return receipt;
  }
  function rejectDraft(receipt: Receipt, reason: string) {
    unmark(receipt);
    set((s) => ({ rejected: { ...s.rejected, [receipt.owner]: receipt }, notices: { ...s.notices, [receipt.owner]: reason } }));
  }
  async function serialized(owner: string, key: string, action: () => Promise<Receipt | null>) {
    if (get().busy[key]) return null;
    set((s) => ({ busy: { ...s.busy, [key]: true } }));
    try { return await journal.exclusive(key, action); }
    catch (error) {
      notice(owner, `Не удалось сверить журнал отправок. ${errorText(error)}`);
      return null;
    } finally { set((s) => ({ busy: { ...s.busy, [key]: false } })); }
  }
  async function attempt(receipt: Receipt, recovering: boolean, replay: boolean) {
    let triedNetwork = false;
    try {
      if (recovering && await api.confirmed(receipt)) return await settle(receipt);
      if (!replay) { mark(receipt, false); return null; }
      if (receipt.command.kind === "batch" && !Number.isInteger(receipt.command.expectedRevision)) {
        throw new Error("Старая отправка без номера редакции. Проверяем только её результат: повторное производство не запущено.");
      }
      triedNetwork = true;
      await api.send(receipt);
      return await settle(receipt);
    } catch (error) {
      const status = httpStatus(error);
      const definitive = status && (recovering ? [400, 404, 409, 413, 415, 422].includes(status)
        : status >= 400 && status < 500 && status !== 408);
      if (triedNetwork && definitive) {
        const conflict = status === 409 && receipt.command.kind === "batch";
        const reason = conflict ? `${errorText(error)} Сверьте обновлённый сценарий перед новым заказом.` : errorText(error);
        try {
          await journal.finish(receipt, reason);
          observed.set(receipt.key, receipt.id);
          const command = receipt.command;
          if (status === 409 && (command.kind === "batch" || command.kind === "editIdea" || command.kind === "revise")) {
            await get().load("idea", command.ideaId, true);
          }
          if (status === 409 && receipt.command.kind === "message") await get().load("creative", receipt.command.creativeId, true);
          rejectDraft(receipt, reason);
        } catch { mark(receipt, false); }
        return null;
      } else {
        try {
          if (triedNetwork && await api.confirmed(receipt)) return await settle(receipt);
        } catch { /* Leave the receipt available when the read also fails. */ }
        mark(receipt, false);
      }
      notice(receipt.owner, errorText(error));
      return null;
    }
  }
  return {
    cache: { list: {}, generation: {}, idea: {}, creative: {}, runtime: {}, codex: {} },
    readErrors: {}, pending: {}, busy: {}, notices: {}, rejected: {}, initialized: false, journalError: "", epoch: 0,
    initialize: () => {
      if (!init) init = journal.snapshot().then(({ pending, heads }) => {
        heads.forEach((head) => observed.set(head.key, head.id));
        pending.forEach((r) => { if (!get().pending[r.key]) mark(r, false); });
        set({ initialized: true });
      }).catch((error: unknown) => {
        set({ journalError: `Не удалось открыть журнал отправок. ${errorText(error)}` });
      });
      return init;
    },
    load: (kind, id, force = false) => {
      const key = `${kind}:${id}`;
      const existing = reads.get(key);
      if (existing && !force) return existing;
      const read: Promise<void> = queries[kind](id).then((value) => {
        if (reads.get(key) !== read) return;
        set((s) => ({
          cache: { ...s.cache, [kind]: { ...s.cache[kind], [id]: value } },
          readErrors: { ...s.readErrors, [key]: "" },
        }));
      }).catch((error: unknown) => {
        if (reads.get(key) !== read) return;
        set((s) => ({
          cache: httpStatus(error) === 404 ? { ...s.cache, [kind]: { ...s.cache[kind], [id]: undefined } } : s.cache,
          readErrors: { ...s.readErrors, [key]: errorText(error) },
        }));
      }).finally(() => { if (reads.get(key) === read) reads.delete(key); });
      reads.set(key, read);
      return read;
    },
    send: async (owner, command) => {
      const key = mutationKey(command);
      if (!get().initialized || get().pending[key]) return null;
      const expected = observed.get(key);
      return serialized(owner, key, async () => {
        const { pending, head } = await journal.state(key);
        if (pending) {
          mark(pending, false);
          notice(owner, "Есть незавершённая отправка из другой вкладки. Новое действие не запускали.");
          return null;
        }
        if (head?.id !== expected) {
          if (head) observed.set(key, head.id);
          notice(owner, "В другой вкладке уже обработано это действие. Проверьте обновлённые данные перед новой отправкой.");
          set((s) => ({ epoch: s.epoch + 1 }));
          return null;
        }
        const receipt = { id: crypto.randomUUID(), command, owner, key };
        await journal.add(receipt);
        mark(receipt, true);
        notice(owner, "");
        set((s) => ({ rejected: { ...s.rejected, [owner]: undefined } }));
        return attempt(receipt, false, true);
      });
    },
    recover: async (key, replay) => {
      const entry = get().pending[key];
      if (!entry || entry.sending) return null;
      const receipt = entry.receipt;
      return serialized(receipt.owner, key, async () => {
        const { pending, head } = await journal.state(key);
        if (head) observed.set(key, head.id);
        if (pending?.id === receipt.id) {
          mark(receipt, true);
          return attempt(receipt, true, replay);
        }
        unmark(receipt);
        if (pending) mark(pending, false);
        if (head?.id === receipt.id && head.rejection) {
          if (receipt.command.kind === "message") await get().load("creative", receipt.command.creativeId, true);
          rejectDraft(receipt, head.rejection);
          const command = receipt.command;
          if (command.kind === "batch" || command.kind === "editIdea" || command.kind === "revise") {
            await get().load("idea", command.ideaId, true);
          }
          return null;
        }
        notice(receipt.owner, "");
        set((s) => ({ epoch: s.epoch + 1 }));
        return head?.id === receipt.id ? receipt : null;
      });
    },
  };
});
