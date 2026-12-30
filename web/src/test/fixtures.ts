import type { ItemSummary, JobResponse } from "../api/client";

export interface RequestInfoSnapshot {
  url: URL;
  method: string;
  headers: Headers;
  signal: AbortSignal | undefined;
  readJson: () => Promise<unknown>;
}

export function extractRequestInfo(
  input: RequestInfo | URL,
  init?: RequestInit,
): RequestInfoSnapshot {
  if (input instanceof Request) {
    return {
      url: new URL(input.url, window.location.origin),
      method: (init?.method ?? input.method).toUpperCase(),
      headers: new Headers(init?.headers ?? input.headers),
      signal: init?.signal ?? input.signal,
      readJson: async () => (await input.clone().json()) as unknown,
    };
  }

  const rawUrl = input instanceof URL ? input.toString() : input;
  return {
    url: new URL(rawUrl, window.location.origin),
    method: (init?.method ?? "GET").toUpperCase(),
    headers: new Headers(init?.headers),
    signal: init?.signal ?? undefined,
    readJson: async () =>
      typeof init?.body === "string" ? (JSON.parse(init.body) as unknown) : undefined,
  };
}

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export function makeDeferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

export function makeItemSummary(overrides: Partial<ItemSummary> = {}): ItemSummary {
  return {
    id: "item-1",
    type: "recipe",
    title: "Crispy Garlic Butter Pasta",
    summary: "Weeknight pasta tossed with toasted garlic butter and parmesan breadcrumbs.",
    status: "ready",
    source_url: "https://www.instagram.com/reel/ABC123/",
    thumbnail_url: "https://cdn.example.com/pasta.jpg",
    ingredient_count: 4,
    step_count: 3,
    tags: ["pasta", "weeknight"],
    created_by: "nico",
    created_at: "2026-12-30T00:00:00Z",
    updated_at: "2026-12-30T00:00:00Z",
    ...overrides,
  };
}

export function makeJobResponse(overrides: Partial<JobResponse> = {}): JobResponse {
  return {
    id: "job-1",
    source_url: "https://www.instagram.com/reel/NEWREEL/",
    canonical_source_id: "ig_reel:NEWREEL",
    target_type: "recipe",
    status: "queued",
    stage: "queued",
    item_id: null,
    error_message: null,
    created_by: "nico",
    created_at: "2026-12-30T00:00:00Z",
    updated_at: "2026-12-30T00:00:00Z",
    ...overrides,
  };
}
