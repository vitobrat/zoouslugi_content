import axios from "axios";
import { BaseApi } from "../../shared/infrastructure/base-api";
import type { CodexCatalog, CodexSelection, Mode, Receipt, Status } from "../domain/workbench";

const root = "/api/v1";
const path = (kind: string, id: string) => `${root}/${kind}/${encodeURIComponent(id)}`;

interface GenerationDTO { id: string; text: string; mode: Mode; created: number; status: Status }
interface IdeaDTO {
  direction?: string; planning_count?: number;
  id: string; slot: number; status: Status; error: string | null;
  revision: number; title: string; description: string; steps: string[];
}
interface CreativeDTO {
  current_id: string | null;
  id: string; slot: number; title: string; status: Status; error: string | null; favorite: boolean;
  direction?: string; planning_count?: number;
}
interface BatchDTO { id: string; note: string; revision: number; creatives: CreativeDTO[] }
interface VersionDTO { id: string; parent_id: string | null; number: number; description: string; files: string[] }
export interface GenerationDetailDTO extends GenerationDTO { attachments: string[]; ideas: IdeaDTO[]; idea_count: number; codex?: CodexSelection }
export interface IdeaSourceDTO {
  source: string; likes: number | null; comments: number | null; roles?: string[]; observation: string;
}
export interface IdeaDetailDTO extends IdeaDTO {
  generation_id: string; mode: Mode; batches: BatchDTO[];
  original_reference?: IdeaSourceDTO & {
    inspected: number; comparison: string; adaptation: string; supporting?: IdeaSourceDTO[];
  } | null;
}
export interface CreativeDetailDTO extends CreativeDTO {
  idea_id: string; mode: Mode; original_id: string | null;
  versions: VersionDTO[]; messages: { id: string; role: string; text: string; status: string }[];
}
export type { GenerationDTO, IdeaDTO, CreativeDTO };

/** Maps stable file names to same-origin URLs without exposing object storage. */
export function versionFileUrl(id: string, name: string) {
  return `${path("versions", id)}/files/${encodeURIComponent(name)}`;
}

/** Exposes the workbench contract without leaking transport concerns into views. */
export class WorkbenchApi extends BaseApi {
  constructor() {
    super();
    this.http.defaults.baseURL = window.location.origin;
  }
  list() { return this.http.get<GenerationDTO[]>(`${root}/generations`); }
  codex() { return this.http.get<CodexCatalog>(`${root}/codex-models`); }
  runtime() { return this.http.get<{ pi?: string; codex?: string } | null>(`${root}/runtime`); }
  generation(id: string) { return this.http.get<GenerationDetailDTO>(path("generations", id)); }
  idea(id: string) { return this.http.get<IdeaDetailDTO>(path("ideas", id)); }
  creative(id: string) { return this.http.get<CreativeDetailDTO>(path("creatives", id)); }

  async send({ command: c, id }: Receipt): Promise<void> {
    const config = { headers: { "Idempotency-Key": id } };
    const post = async (url: string, data: object) => {
      const response = await this.http.post<{ id: string }>(url, data, config);
      if (response.data?.id !== id) throw new Error("Сервер не подтвердил номер отправленного действия.");
    };
    if (c.kind === "generate") {
      if (c.files.length) {
        const form = new FormData();
        form.set("id", id);
        form.set("text", c.text);
        form.set("mode", c.mode);
        form.set("idea_count", String(c.ideaCount ?? 10));
        if (c.planStyles) form.set("plan_styles", "true");
        if (c.codex) {
          form.set("model", c.codex.model);
          form.set("thinking", c.codex.thinking);
        }
        c.files.forEach((file) => form.append("files", file, file.name));
        await post(`${root}/generations`, form);
      } else {
        await post(`${root}/generations`, { id, text: c.text, mode: c.mode, idea_count: c.ideaCount,
          plan_styles: c.planStyles, model: c.codex?.model, thinking: c.codex?.thinking });
      }
    } else if ("ideaId" in c) {
      const url = path("ideas", c.ideaId);
      if (c.kind === "editIdea") {
        await this.http.patch(url, { title: c.title, description: c.description, steps: c.steps,
          expected_revision: c.expectedRevision }, config);
      } else if (c.kind === "deleteIdea") {
        await this.http.delete(url, config);
      } else if (c.kind === "retryIdea") {
        await post(`${url}/retry`, { id });
      } else if (c.kind === "batch") {
        await post(`${url}/batches`, { id, note: c.note, expected_revision: c.expectedRevision, creative_count: c.creativeCount });
      } else if (c.kind === "revise") {
        await post(`${url}/revisions`, { id, note: c.note, expected_revision: c.expectedRevision });
      }
    } else {
      const url = path("creatives", c.creativeId);
      switch (c.kind) {
        case "rename": await this.http.patch(url, { title: c.title }, config); break;
        case "favorite": await this.http.patch(url, { favorite: c.favorite }, config); break;
        case "deleteCreative": await this.http.delete(url, config); break;
        case "message": await post(`${url}/messages`, { id, text: c.text, expected_version_id: c.expectedVersionId }); break;
        case "retryCreative": await post(`${url}/retry`, { id }); break;
        case "restore": await post(`${url}/restore`, { id }); break;
      }
    }
  }

  /** Only stable server evidence can settle a write without replaying it. */
  async confirmed({ command: c, id }: Receipt): Promise<boolean> {
    try {
      switch (c.kind) {
        case "generate": return (await this.generation(id)).data.id === id;
        case "batch": return (await this.idea(c.ideaId)).data.batches.some((item) => item.id === id);
        case "message": return (await this.creative(c.creativeId)).data.messages.some((item) => item.id === id);
        case "deleteIdea": await this.idea(c.ideaId); return false;
        case "deleteCreative": await this.creative(c.creativeId); return false;
        case "editIdea": {
          const item = (await this.idea(c.ideaId)).data;
          return item.title === c.title && item.description === c.description
            && JSON.stringify(item.steps) === JSON.stringify(c.steps);
        }
        case "rename": return (await this.creative(c.creativeId)).data.title === c.title;
        case "favorite": return (await this.creative(c.creativeId)).data.favorite === c.favorite;
        default: return false;
      }
    } catch (error) {
      if (httpStatus(error) === 404) return c.kind === "deleteIdea" || c.kind === "deleteCreative";
      throw error;
    }
  }
}

export function httpStatus(error: unknown): number | undefined {
  return axios.isAxiosError(error) ? error.response?.status : undefined;
}

export function errorText(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const detail: unknown = error.response?.data?.detail;
    if (typeof detail === "string" && detail.trim()) return detail;
    if (!error.response) return "Не удалось связаться со студией.";
    if (error.response.status === 404) return "Работа не найдена. Возможно, её удалили.";
    return `Студия вернула ошибку ${error.response.status}.`;
  }
  return error instanceof Error ? error.message : "Не удалось выполнить действие.";
}
