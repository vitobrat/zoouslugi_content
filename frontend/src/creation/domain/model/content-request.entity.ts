import { Artifact } from "./artifact";
import { RequestSummary, type RequestStatus } from "./request-summary.entity";
import type { RequestMode } from "./submit-request.command";

/** Identifies original uploads without exposing host paths. */
export interface RequestAttachment {
  readonly name: string;
  readonly size: number;
  readonly sha256: string;
}

/** Immutable result projection; state transitions remain the server's concern. */
export class ContentRequest extends RequestSummary {
  readonly mode: RequestMode;
  readonly finishedAt: number | null;
  readonly answer: string;
  readonly caption: string;
  readonly attachments: readonly RequestAttachment[];
  readonly artifacts: readonly Artifact[];

  constructor({ id, text, status, startedAt, mode, finishedAt, answer, caption, attachments, artifacts }: {
    id: string;
    text: string;
    status: RequestStatus;
    startedAt: number;
    mode: RequestMode;
    finishedAt: number | null;
    answer: string;
    caption: string;
    attachments: readonly RequestAttachment[];
    artifacts: readonly Artifact[];
  }) {
    super({ id, text, status, startedAt });
    this.mode = mode;
    this.finishedAt = finishedAt;
    this.answer = answer;
    this.caption = caption;
    this.attachments = Object.freeze(attachments.map((item) => Object.freeze({ ...item })));
    this.artifacts = Object.freeze([...artifacts]);
    Object.freeze(this);
  }

  images(): readonly Artifact[] {
    return this.artifacts.filter((artifact) => artifact.isImage());
  }

  videos(): readonly Artifact[] {
    return this.artifacts.filter((artifact) => artifact.isVideo());
  }

  carouselSlides(): readonly Artifact[] {
    return this.artifacts
      .filter((artifact) => artifact.isCarouselSlide())
      .sort((left, right) => left.name.localeCompare(right.name, "ru", { numeric: true }));
  }

  canPrepareVideo(): boolean {
    const slides = this.carouselSlides();
    return this.status === "done" && slides.length > 0 && slides.length <= 8 && this.videos().length === 0;
  }
}
