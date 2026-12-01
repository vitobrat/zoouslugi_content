export type RequestStatus = "running" | "done" | "failed" | "unknown";

/** A history projection keeps list responses out of the full-result model. */
export class RequestSummary {
  readonly id: string;
  readonly text: string;
  readonly status: RequestStatus;
  readonly startedAt: number;

  constructor({ id, text, status, startedAt }: {
    id: string;
    text: string;
    status: RequestStatus;
    startedAt: number;
  }) {
    this.id = id;
    this.text = text;
    this.status = status;
    this.startedAt = startedAt;
    if (new.target === RequestSummary) Object.freeze(this);
  }

  isRunning(): boolean {
    return this.status === "running";
  }

  statusLabel(): string {
    return {
      running: "В работе",
      done: "Готово",
      failed: "Не завершено",
      unknown: "Статус неизвестен",
    }[this.status];
  }
}
