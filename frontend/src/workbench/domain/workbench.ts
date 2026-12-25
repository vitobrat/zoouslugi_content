export type Mode = "carousel" | "video";
export interface CodexSelection { readonly model: string; readonly thinking: string }
export interface CodexCatalog {
  readonly default: CodexSelection;
  readonly models: Readonly<Record<string, readonly string[]>>;
}
export type Status = "queued" | "running" | "ready" | "partial" | "failed";

export interface GenerationRow {
  readonly id: string;
  readonly brief: string;
  readonly mode: Mode;
  readonly createdAt: Date;
  readonly status: Status;
}

export interface IdeaRow {
  readonly direction?: string;
  readonly planningCount?: number;
  readonly id: string;
  readonly slot: number;
  readonly title: string;
  readonly description: string;
  readonly steps: readonly string[];
  readonly revision: number;
  readonly status: Status;
  readonly error: string;
}

export interface Generation extends GenerationRow {
  readonly codex?: CodexSelection;
  readonly ideaCount: number;
  readonly attachments: readonly string[];
  readonly ideas: readonly IdeaRow[];
}

export interface CreativeRow {
  readonly currentId: string | null;
  readonly direction?: string;
  readonly planningCount?: number;
  readonly id: string;
  readonly slot: number;
  readonly title: string;
  readonly favorite: boolean;
  readonly status: Status;
  readonly error: string;
}

export interface Batch {
  readonly id: string;
  readonly note: string;
  readonly revision: number;
  readonly creatives: readonly CreativeRow[];
}

export interface IdeaSource {
  readonly source: string;
  readonly likes: number | null;
  readonly comments: number | null;
  readonly roles: readonly string[];
  readonly observation: string;
}

export interface Idea extends IdeaRow {
  readonly originalReference?: IdeaSource & {
    readonly inspected: number;
    readonly supporting: readonly IdeaSource[];
    readonly comparison: string;
    readonly adaptation: string;
  };
  readonly mode: Mode;
  readonly generationId: string;
  readonly batches: readonly Batch[];
}

export interface VersionFile {
  readonly name: string;
  readonly url: string;
}

/** Keeps the server's sequence intact when selecting preview and download files. */
export class Version {
  constructor(
    readonly id: string,
    readonly parentId: string | null,
    readonly number: number,
    readonly description: string,
    readonly files: readonly VersionFile[],
  ) {}

  images() { return this.files.filter((file) => /\.png$/iu.test(file.name)); }
  video() { return this.files.find((file) => /\.mp4$/iu.test(file.name)); }
  download(mode: Mode) {
    return mode === "video" ? this.video() : this.files.find((file) => /\.zip$/iu.test(file.name));
  }
}

export interface ChatMessage {
  readonly id: string;
  readonly role: string;
  readonly text: string;
  readonly status: string;
}

export interface Creative extends CreativeRow {
  readonly ideaId: string;
  readonly mode: Mode;
  readonly originalId: string | null;
  readonly versions: readonly Version[];
  readonly messages: readonly ChatMessage[];
}

/** Absolute field values make metadata updates safe to repeat after a lost reply. */
export type Mutation =
  | { kind: "generate"; text: string; mode: Mode; files: readonly File[]; ideaCount: number; planStyles?: boolean; codex?: CodexSelection }
  | { kind: "editIdea"; ideaId: string; expectedRevision: number; title: string; description: string; steps: readonly string[] }
  | { kind: "deleteIdea" | "retryIdea"; ideaId: string }
  | { kind: "revise"; ideaId: string; expectedRevision: number; note: string }
  | { kind: "batch"; ideaId: string; note: string; expectedRevision: number; creativeCount: number }
  | { kind: "rename"; creativeId: string; title: string }
  | { kind: "favorite"; creativeId: string; favorite: boolean }
  | { kind: "message"; creativeId: string; text: string; expectedVersionId?: string }
  | { kind: "deleteCreative" | "retryCreative" | "restore"; creativeId: string };

export const mutationKey = (command: Mutation) =>
  `${command.kind}:${"ideaId" in command ? command.ideaId : "creativeId" in command ? command.creativeId : "new"}`;

export interface Receipt {
  readonly id: string;
  readonly owner: string;
  readonly key: string;
  readonly command: Mutation;
}
