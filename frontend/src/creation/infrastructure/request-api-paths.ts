const baseUrl = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/u, "");
const endpointPath = (import.meta.env.VITE_REQUESTS_ENDPOINT_PATH || "/api/v1/requests").replace(/\/+$/u, "");

/** Centralizes both transport and media URLs so they cannot drift apart. */
export const requestApiPaths = {
  requests: () => endpointPath,
  withFiles: () => `${endpointPath}/with-files`,
  artifact: (requestId: string, name: string) =>
    `${baseUrl}${endpointPath}/${encodeURIComponent(requestId)}/files/${encodeURIComponent(name)}`,
} as const;
