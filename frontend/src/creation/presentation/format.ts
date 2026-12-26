/** Human-readable binary sizes match the server's MiB upload limits. */
export function formatFileSize(bytes: number): string {
  return `${(bytes / 1024 / 1024).toLocaleString("ru", { maximumFractionDigits: 2 })} МиБ`;
}

/** History timestamps are presented in the browser's local timezone. */
export function formatStartedAt(seconds: number): string {
  return new Date(seconds * 1000).toLocaleString("ru", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
