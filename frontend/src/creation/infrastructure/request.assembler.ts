import { Artifact } from "../domain/model/artifact";
import { ContentRequest } from "../domain/model/content-request.entity";
import { RequestSummary, type RequestStatus } from "../domain/model/request-summary.entity";
import type { SubmitRequestCommand } from "../domain/model/submit-request.command";
import { requestApiPaths } from "./request-api-paths";
import type { ContentRequestResource, RequestSummaryResource, SubmitRequestResource } from "./request.resource";

function statusFromResource(status: string): RequestStatus {
  return status === "running" || status === "done" || status === "failed" ? status : "unknown";
}

/** The only translation point between backend wire shapes and the request model. */
export class RequestAssembler {
  static toSummaries(resources: RequestSummaryResource[]): RequestSummary[] {
    return resources.map((resource) => new RequestSummary({
      id: resource.id,
      text: resource.text,
      status: statusFromResource(resource.status),
      startedAt: resource.started,
    }));
  }

  static toEntity(resource: ContentRequestResource): ContentRequest {
    return new ContentRequest({
      id: resource.id,
      text: resource.text,
      status: statusFromResource(resource.status),
      startedAt: resource.started,
      finishedAt: resource.finished ?? null,
      answer: resource.answer || "",
      caption: resource.caption || "",
      mode: resource.mode === "video" || resource.mode === "carousel" ? resource.mode : "auto",
      attachments: (resource.attachments || []).map((item) => ({
        name: item.name, size: item.size, sha256: item.sha256 ?? "",
      })),
      artifacts: resource.files.map((name) => new Artifact({
        name,
        url: requestApiPaths.artifact(resource.id, name),
      })),
    });
  }

  static toSubmission(command: SubmitRequestCommand, requestId: string): SubmitRequestResource {
    return { id: requestId, text: command.text, mode: command.mode };
  }
}
