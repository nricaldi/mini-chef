import type { components } from "../api/schema";

export type JobStage = components["schemas"]["JobResponse"]["stage"];

export const JOB_STAGE_LABELS: Record<JobStage, string> = {
  queued: "Queued...",
  fetching_media: "Fetching Reel...",
  transcribing: "Listening to audio...",
  reading_frames: "Reading on-screen text...",
  extracting: "Building recipe...",
  done: "Saved to cookbook",
  failed: "Import failed",
};

export function createIdempotencyKey(): string {
  const cryptoApi = typeof globalThis !== "undefined" ? globalThis.crypto : undefined;
  if (cryptoApi && typeof cryptoApi.randomUUID === "function") {
    return cryptoApi.randomUUID();
  }
  if (cryptoApi && typeof cryptoApi.getRandomValues === "function") {
    const bytes = new Uint8Array(16);
    cryptoApi.getRandomValues(bytes);
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
  }
  return `mc-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

export function getSafeHttpUrl(url: string): string | null {
  try {
    const parsed = new URL(url);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.href;
    }
    return null;
  } catch {
    return null;
  }
}

export function formatCount(count: number, singular: string, plural: string): string {
  return `${count} ${count === 1 ? singular : plural}`;
}

export function formatShortSourceUrl(url: string): string {
  try {
    const parsed = new URL(url);
    const segments = parsed.pathname.split("/").filter(Boolean);
    if (segments.length >= 2) {
      return `${parsed.hostname.replace(/^www\./, "")}/${segments.slice(0, 2).join("/")}`;
    }
    return parsed.hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}
