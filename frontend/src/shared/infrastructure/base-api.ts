import axios, { type AxiosInstance } from "axios";

/** Provides one HTTP transport per context without exposing it to presentation. */
export abstract class BaseApi {
  readonly #http: AxiosInstance;

  protected constructor() {
    this.#http = axios.create({
      baseURL: import.meta.env.VITE_API_BASE_URL || "",
      timeout: 30000,
      headers: { "X-Pi-UI": "1" },
    });
  }

  protected get http(): AxiosInstance {
    return this.#http;
  }
}
