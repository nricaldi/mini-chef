import createClient, { type Middleware } from "openapi-fetch";
import { createIdempotencyKey } from "../utils/format";
import type { components, paths } from "./schema";

export type ItemSummary = components["schemas"]["ItemSummary"];
export type JobResponse = components["schemas"]["JobResponse"];

export const API_KEY_STORAGE_KEY = "mini_chef_api_key";

let onUnauthorizedHandler: (() => void) | null = null;
let activeSessionKey: string | null = null;

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorizedHandler = handler;
}

export function setActiveSessionKey(key: string | null): void {
  activeSessionKey = key ? key.trim() : null;
}

export function getActiveSessionKey(): string | null {
  return activeSessionKey;
}

export function isValidAsciiHeaderValue(value: string): boolean {
  return /^[\x21-\x7E]+(?:[\x20-\x7E]*[\x21-\x7E])?$/.test(value);
}

export function getStoredApiKey(): string | null {
  try {
    const value = window.localStorage.getItem(API_KEY_STORAGE_KEY);
    if (!value) {
      return null;
    }
    const trimmed = value.trim();
    return trimmed.length > 0 ? trimmed : null;
  } catch {
    return null;
  }
}

export function setStoredApiKey(key: string): void {
  try {
    window.localStorage.setItem(API_KEY_STORAGE_KEY, key.trim());
  } catch {
    // Continue with the in-memory session key when storage writes are blocked.
  }
}

export function clearStoredApiKey(): void {
  try {
    window.localStorage.removeItem(API_KEY_STORAGE_KEY);
  } catch {
    // Ignore storage access errors when clearing.
  }
}

function resolveBaseUrl(): string {
  if (typeof window !== "undefined" && window.location.origin && window.location.origin !== "null") {
    return window.location.origin;
  }
  return "";
}

export const apiClient = createClient<paths>({
  baseUrl: resolveBaseUrl(),
  fetch: (input: Request) => globalThis.fetch(input),
});

const authMiddleware: Middleware = {
  onRequest({ request }) {
    if (!request.headers.has("X-API-Key")) {
      const sessionKey = activeSessionKey ?? getStoredApiKey();
      if (sessionKey && isValidAsciiHeaderValue(sessionKey)) {
        request.headers.set("X-API-Key", sessionKey);
      }
    }
    return request;
  },
  onResponse({ request, response }) {
    if (response.status === 401) {
      const sentKey = request.headers.get("X-API-Key");
      const boundKey = activeSessionKey;
      const currentStoredKey = getStoredApiKey();
      if (
        sentKey !== null &&
        (sentKey === boundKey || (boundKey === null && sentKey === currentStoredKey))
      ) {
        if (currentStoredKey === sentKey) {
          clearStoredApiKey();
        }
        activeSessionKey = null;
        onUnauthorizedHandler?.();
      }
    }
    return response;
  },
};

apiClient.use(authMiddleware);

export function isAbortError(error: unknown): boolean {
  return (
    (typeof DOMException !== "undefined" && error instanceof DOMException && error.name === "AbortError") ||
    (error instanceof Error && error.name === "AbortError")
  );
}

export function extractApiErrorMessage(error: unknown, fallback: string): string {
  if (typeof error === "object" && error !== null && "detail" in error) {
    const detail = (error as { detail?: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) {
      return detail.trim();
    }
    if (Array.isArray(detail)) {
      const messages = detail
        .map((entry) =>
          typeof entry === "object" && entry !== null && "msg" in entry && typeof entry.msg === "string"
            ? entry.msg.trim()
            : "",
        )
        .filter(Boolean);
      if (messages.length > 0) {
        return messages.join(" ");
      }
    }
  }
  return fallback;
}

export function fetchMe(options?: { apiKey?: string; signal?: AbortSignal }) {
  const headers = options?.apiKey ? { "X-API-Key": options.apiKey } : undefined;
  return apiClient.GET("/v1/me", {
    headers,
    signal: options?.signal,
  });
}

export function fetchRecipes(params: { q?: string; signal?: AbortSignal }) {
  const trimmedQ = params.q?.trim();
  return apiClient.GET("/v1/items", {
    params: {
      query: {
        type: "recipe",
        ...(trimmedQ ? { q: trimmedQ } : {}),
      },
    },
    signal: params.signal,
  });
}

export function submitReelIngest(url: string, idempotencyKey?: string, signal?: AbortSignal) {
  return apiClient.POST("/v1/ingest", {
    body: {
      url,
      target_type: "recipe",
      idempotency_key: idempotencyKey ?? createIdempotencyKey(),
    },
    signal,
  });
}

export function fetchRecentJobs(limit = 10, signal?: AbortSignal) {
  return apiClient.GET("/v1/jobs", {
    params: {
      query: { limit },
    },
    signal,
  });
}

export function fetchJob(jobId: string, signal?: AbortSignal) {
  return apiClient.GET("/v1/jobs/{job_id}", {
    params: {
      path: { job_id: jobId },
    },
    signal,
  });
}
