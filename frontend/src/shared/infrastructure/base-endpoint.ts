import type { AxiosInstance, AxiosResponse } from "axios";

/** Keeps raw HTTP responses separate from the context's immutable entities. */
export class BaseEndpoint<TDetail, TSummary = TDetail> {
  readonly #http: AxiosInstance;
  readonly #path: string;

  constructor(http: AxiosInstance, path: string) {
    this.#http = http;
    this.#path = path;
  }

  getAll(): Promise<AxiosResponse<TSummary[]>> {
    return this.#http.get(this.#path);
  }

  getById(id: string): Promise<AxiosResponse<TDetail>> {
    return this.#http.get(`${this.#path}/${encodeURIComponent(id)}`);
  }
}
