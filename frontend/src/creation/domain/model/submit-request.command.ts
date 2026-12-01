export type RequestMode = "auto" | "carousel" | "video";

/** Content fingerprints make retries independent of browser File identities. */
export interface AttachmentFingerprint {
  readonly name: string;
  readonly sha256: string;
}

/** An explicit preparation intent, separate from the server-assigned lifecycle. */
export class SubmitRequestCommand {
  readonly text: string;
  readonly mode: RequestMode;
  readonly fingerprints: readonly AttachmentFingerprint[];

  constructor({ text, mode, fingerprints }: {
    text: string;
    mode: RequestMode;
    fingerprints: readonly AttachmentFingerprint[];
  }) {
    this.text = text.trim();
    this.mode = mode;
    this.fingerprints = Object.freeze(fingerprints.map((item) => Object.freeze({ ...item })));
    Object.freeze(this);
  }

  matches(other: SubmitRequestCommand): boolean {
    return this.text === other.text
      && this.mode === other.mode
      && this.fingerprints.length === other.fingerprints.length
      && this.fingerprints.every((item, index) => {
        const counterpart = other.fingerprints[index];
        return counterpart !== undefined && item.name === counterpart.name && item.sha256 === counterpart.sha256;
      });
  }

  validationMessage(): string | null {
    if (!this.text) return "Введите запрос для Pi.";
    if (this.text.length > 32000) return "Запрос должен быть не длиннее 32 000 символов.";
    return null;
  }
}
