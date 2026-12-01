import axios from "axios";
import { BaseApi } from "../../shared/infrastructure/base-api";
import { BaseEndpoint } from "../../shared/infrastructure/base-endpoint";
import { requestApiPaths } from "./request-api-paths";
import type { ContentRequestResource, RequestSummaryResource, SubmitRequestResource } from "./request.resource";

/** Normalized transport failures let application orchestration avoid axios types. */
export class RequestTransportError extends Error {
  readonly status: number | null;

  constructor(message: string, status: number | null) {
    super(message);
    this.name = "RequestTransportError";
    this.status = status;
  }

  isDefiniteRejection(): boolean {
    return this.status !== null && [400, 403, 409, 411, 413, 415, 422].includes(this.status);
  }
}

/** Sole network gateway; writes are never retried by an interceptor. */
export class RequestsApi extends BaseApi {
  readonly #requests = new BaseEndpoint<ContentRequestResource, RequestSummaryResource>(
    this.http, requestApiPaths.requests(),
  );

  constructor() {
    super();
  }

  history() {
    return this.#requests.getAll();
  }

  detail(requestId: string) {
    return this.#requests.getById(requestId);
  }

  submit(resource: SubmitRequestResource, files: readonly File[]) {
    if (!files.length) {
      return this.http.post<ContentRequestResource>(requestApiPaths.requests(), resource);
    }
    const body = new FormData();
    body.append("id", resource.id);
    body.append("text", resource.text);
    body.append("mode", resource.mode);
    files.forEach((file) => body.append("files", file));
    return this.http.post<ContentRequestResource>(requestApiPaths.withFiles(), body, {
      // The browser must add the multipart boundary.
      headers: { "Content-Type": undefined },
      timeout: 120000,
    });
  }

  async downloadArtifact(requestId: string, name: string): Promise<Blob> {
    const response = await this.http.get<Blob>(requestApiPaths.artifact(requestId, name), {
      responseType: "blob",
    });
    return response.data;
  }

  static failure(error: unknown): RequestTransportError {
    if (error instanceof RequestTransportError) return error;
    if (axios.isAxiosError(error)) {
      const body: unknown = error.response?.data;
      let message = error.response ? `Ошибка запроса (${error.response.status}).` : "Не удалось связаться с сервером.";
      if (typeof body === "string" && body.trim()) {
        message = body;
      } else if (typeof body === "object" && body !== null && "detail" in body && typeof body.detail === "string") {
        message = body.detail;
      }
      if (error.code === "ECONNABORTED") message = "Сервер не ответил вовремя. Проверяем, принят ли запрос.";
      return new RequestTransportError(message, error.response?.status ?? null);
    }
    return new RequestTransportError(error instanceof Error ? error.message : "Неизвестная ошибка.", null);
  }
}
