import type { Receipt } from "../domain/workbench";

interface Entry { key: string; receipt: Receipt }
interface Head { key: string; id: string; rejection: string }

function result<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

function committed(tx: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onabort = tx.onerror = () => reject(tx.error ?? new Error("Браузер не сохранил действие."));
  });
}

/** Shares durable receipts and a per-action completion fence across all tabs. */
export class CommandJournal {
  private connection?: Promise<IDBDatabase>;

  private open() {
    if (!this.connection) this.connection = new Promise<IDBDatabase>((resolve, reject) => {
      if (!navigator.locks) {
        reject(new Error("Для безопасной отправки нужен современный браузер с HTTPS или localhost."));
        return;
      }
      const request = indexedDB.open("pi-workbench-commands", 2);
      request.onupgradeneeded = () => {
        const db = request.result;
        const entries = db.objectStoreNames.contains("commands")
          ? request.transaction!.objectStore("commands") : db.createObjectStore("commands", { keyPath: "key" });
        // Index v1 tab-scoped receipts in place; never discard an unknown submission.
        entries.createIndex("scope", "receipt.key");
        entries.createIndex("receiptId", "receipt.id");
        db.createObjectStore("heads", { keyPath: "key" });
      };
      request.onsuccess = () => {
        request.result.onversionchange = () => request.result.close();
        resolve(request.result);
      };
      request.onerror = () => reject(request.error);
      request.onblocked = () => reject(new Error("Закройте вкладки прежней версии студии и обновите страницу."));
    });
    return this.connection;
  }

  /** Released automatically when the tab owning a network attempt disappears. */
  async exclusive<T>(scope: string, operation: () => Promise<T>): Promise<T> {
    return await navigator.locks.request(`pi-workbench/${scope}`, operation);
  }

  async snapshot() {
    const tx = (await this.open()).transaction(["commands", "heads"]);
    const [entries, heads] = await Promise.all([
      result<Entry[]>(tx.objectStore("commands").getAll()), result<Head[]>(tx.objectStore("heads").getAll()),
    ]);
    return { pending: entries.map((entry) => entry.receipt), heads };
  }

  async state(scope: string) {
    const tx = (await this.open()).transaction(["commands", "heads"]);
    const [entry, head] = await Promise.all([
      result<Entry | undefined>(tx.objectStore("commands").index("scope").get(scope)),
      result<Head | undefined>(tx.objectStore("heads").get(scope)),
    ]);
    return { pending: entry?.receipt, head };
  }

  async add(receipt: Receipt) {
    const tx = (await this.open()).transaction("commands", "readwrite", { durability: "strict" });
    tx.objectStore("commands").add({ key: receipt.key, receipt } satisfies Entry);
    await committed(tx);
  }

  async finish(receipt: Receipt, rejection = "") {
    const tx = (await this.open()).transaction(["commands", "heads"], "readwrite", { durability: "strict" });
    const entries = tx.objectStore("commands");
    const lookup = entries.index("receiptId").getKey(receipt.id);
    lookup.onsuccess = () => {
      if (lookup.result === undefined) { tx.abort(); return; }
      entries.delete(lookup.result);
      tx.objectStore("heads").put({ key: receipt.key, id: receipt.id, rejection } satisfies Head);
    };
    await committed(tx);
  }
}
