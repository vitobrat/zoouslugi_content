import type { AttachmentFingerprint } from "../domain/model/submit-request.command";

/** Browser file I/O stays outside the framework-free request model. */
export class BrowserAttachments {
  static async fingerprints(files: readonly File[]): Promise<readonly AttachmentFingerprint[]> {
    return Promise.all(files.map(async (file) => {
      const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", await file.arrayBuffer()));
      return {
        name: file.name,
        sha256: Array.from(digest, (byte) => byte.toString(16).padStart(2, "0")).join(""),
      };
    }));
  }

  static newRequestId(): string {
    return crypto.randomUUID();
  }

  static fromArtifact(blob: Blob, name: string): File {
    return new File([blob], name, { type: "image/png" });
  }
}
