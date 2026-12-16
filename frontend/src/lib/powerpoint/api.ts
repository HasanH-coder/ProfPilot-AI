import { apiBlob, apiDownload, apiRequest, apiStream } from "@/lib/api/client";

import type { Asset, ProposalEvent } from "./types";

export const pptPath = "/api/powerpoint";
export const presentations = "/presentations";
export const deckPath = (id: string) => presentations + "/" + id;
export const studioPath = "/workspace/powerpoint";

export function ppt<T>(path: string, options?: Parameters<typeof apiRequest>[1]) {
  return apiRequest<T>(pptPath + path, options);
}

export function streamProposal(id: string, body: unknown, signal: AbortSignal, onEvent: (event: ProposalEvent) => void) {
  return apiStream(pptPath + deckPath(id) + "/proposals", onEvent, { method: "POST", freshSession: true, body, signal });
}

export function upload(file: File, kind: Asset["kind"], signal?: AbortSignal) {
  return ppt<Asset>(`/assets?kind=${kind}&name=${encodeURIComponent(file.name)}`, { method: "POST", file, signal });
}

export function assetBlob(id: string, signal?: AbortSignal) {
  return apiBlob(`${pptPath}/assets/${id}/content`, { signal });
}

export function download(id: string) {
  return apiDownload(pptPath + deckPath(id) + "/export");
}

export function previewBlob(id: string) {
  return apiBlob(pptPath + deckPath(id) + "/preview", { timeoutMs: 180_000 });
}
