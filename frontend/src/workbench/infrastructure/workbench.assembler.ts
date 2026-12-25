import { Version, type GenerationRow, type Generation, type IdeaRow, type Idea, type CreativeRow, type Creative } from "../domain/workbench";
import { versionFileUrl, type CreativeDTO, type CreativeDetailDTO, type GenerationDTO, type GenerationDetailDTO, type IdeaDTO, type IdeaDetailDTO, type IdeaSourceDTO } from "./workbench-api";

const roles: Record<string, string> = {
  story: "Сюжет", language: "Язык и реплики", marketing: "Рекламный ход", visual: "Визуальная подача",
};
const ideaSource = (r: IdeaSourceDTO) => ({
  source:r.source, likes:r.likes, comments:r.comments, observation:r.observation,
  roles:(r.roles ?? []).map(role => roles[role]).filter(Boolean),
});

const generationRow = (r: GenerationDTO): GenerationRow => ({
  id: r.id, brief: r.text, mode: r.mode, createdAt: new Date(r.created * 1000), status: r.status,
});
const ideaRow = (r: IdeaDTO): IdeaRow => ({
  direction: r.direction, planningCount: r.planning_count,
  id: r.id, slot: r.slot, revision: r.revision, title: r.title, description: r.description,
  steps: [...r.steps], status: r.status, error: r.error ?? "",
});
const creativeRow = (r: CreativeDTO): CreativeRow => ({
  currentId: r.current_id,
  direction: r.direction, planningCount: r.planning_count,
  id: r.id, slot: r.slot, title: r.title, status: r.status, favorite: r.favorite, error: r.error ?? "",
});

/** Converts wire snapshots into immutable, ordered view projections. */
export const assemble = {
  list: (rows: GenerationDTO[]) => rows.map(generationRow),
  generation: (r: GenerationDetailDTO): Generation => ({
    ...generationRow(r), codex: r.codex, attachments: [...r.attachments], ideas: r.ideas.map(ideaRow), ideaCount: r.idea_count,
  }),
  idea: (r: IdeaDetailDTO): Idea => ({
    originalReference: r.original_reference?.source.startsWith("https://") ? {
      ...r.original_reference, ...ideaSource(r.original_reference),
      supporting: (r.original_reference.supporting ?? []).filter(s => s.source.startsWith("https://")).map(ideaSource),
    } : undefined,
    ...ideaRow(r), generationId: r.generation_id, mode: r.mode, batches: r.batches.map((batch) => ({
      id: batch.id, note: batch.note, revision: batch.revision, creatives: batch.creatives.map(creativeRow),
    })),
  }),
  creative: (r: CreativeDetailDTO): Creative => ({
    ...creativeRow(r), ideaId: r.idea_id, mode: r.mode, originalId: r.original_id,
    messages: r.messages.map((m) => ({ ...m })),
    versions: r.versions.map((v) => new Version(v.id, v.parent_id, v.number, v.description,
      v.files.map((name) => ({ name, url: versionFileUrl(v.id, name) })))),
  }),
};
