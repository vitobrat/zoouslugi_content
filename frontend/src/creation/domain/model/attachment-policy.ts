/** Browser-independent metadata used for upload validation before networking. */
export interface AttachmentMetadata {
  readonly name: string;
  readonly size: number;
}

/** Mirrors the server's limits for immediate UX; the server validates again. */
export class AttachmentPolicy {
  static readonly maxCount = 8;
  static readonly maxBytes = 32 * 1024 * 1024;

  static validate(files: readonly AttachmentMetadata[]): string | null {
    if (files.length > this.maxCount) {
      return "Можно прикрепить не больше 8 файлов.";
    }
    if (files.reduce((total, file) => total + file.size, 0) > this.maxBytes) {
      return "Суммарный размер вложений не должен превышать 32 МиБ.";
    }
    if (files.some((file) => !file.name || file.name.length > 255 || /[\u0000-\u001f\u007f]/u.test(file.name))) {
      return "Проверьте имена вложений: не больше 255 символов, без управляющих символов.";
    }
    return null;
  }
}
