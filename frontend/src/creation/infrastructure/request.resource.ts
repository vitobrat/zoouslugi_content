/** Wire contracts match the local backend, including epoch seconds and file names. */
export interface RequestSummaryResource {
  id: string;
  text: string;
  status: string;
  started: number;
}

export interface ContentRequestResource extends RequestSummaryResource {
  mode?: string;
  finished?: number | null;
  answer?: string;
  caption?: string;
  attachments?: Array<{ name: string; size: number; stored?: string; sha256?: string }>;
  files: string[];
}

export interface SubmitRequestResource {
  id: string;
  text: string;
  mode: "auto" | "carousel" | "video";
}
