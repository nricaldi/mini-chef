import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// Vitest's jsdom environment replaces globalThis.AbortController with jsdom's
// implementation while keeping Node/undici's Request constructor, which rejects
// jsdom AbortSignal instances. Preserve the real signal on the Request object.
const NativeRequest = globalThis.Request;

class TestRequest extends NativeRequest {
  constructor(input: RequestInfo | URL, init?: RequestInit) {
    if (init?.signal) {
      try {
        super(input, init);
        return;
      } catch (err) {
        if (!(err instanceof TypeError) || !/Expected signal/i.test(err.message)) {
          throw err;
        }
        const { signal, ...rest } = init;
        super(input, rest);
        Object.defineProperty(this, "signal", { value: signal, configurable: true });
        return;
      }
    }
    super(input, init);
  }
}

globalThis.Request = TestRequest;

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  vi.restoreAllMocks();
  vi.useRealTimers();
});
