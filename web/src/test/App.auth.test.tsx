import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import App from "../App";
import { API_KEY_STORAGE_KEY } from "../api/client";
import { extractRequestInfo, jsonResponse, makeDeferred, makeItemSummary } from "./fixtures";

describe("Household key sign-in and session validation", () => {
  it("shows an invalid key error on 401 and does not save the key", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      expect(req.url.pathname).toBe("/v1/me");
      expect(req.headers.get("X-API-Key")).toBe("bad-key");
      return jsonResponse({ detail: "Invalid or missing API key" }, 401);
    });

    render(<App />);

    await user.type(screen.getByLabelText("Household key"), "bad-key");
    await user.click(screen.getByRole("button", { name: "Unlock Cookbook" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Invalid household key. Double-check the key and try again.",
    );
    expect(window.localStorage.getItem(API_KEY_STORAGE_KEY)).toBeNull();
  });

  it("shows a distinct connection error on network failure without saving the key", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));

    render(<App />);

    await user.type(screen.getByLabelText("Household key"), "nico-key");
    await user.click(screen.getByRole("button", { name: "Unlock Cookbook" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not reach Mini Chef. Check your connection and try again.",
    );
    expect(window.localStorage.getItem(API_KEY_STORAGE_KEY)).toBeNull();
  });

  it("validates a key, saves it to localStorage, and enters the cookbook", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/me") {
        expect(req.headers.get("X-API-Key")).toBe("valid-nico-key");
        return jsonResponse({ user: "nico" });
      }
      if (req.url.pathname === "/v1/items") {
        expect(req.headers.get("X-API-Key")).toBe("valid-nico-key");
        return jsonResponse({ items: [makeItemSummary()] });
      }
      if (req.url.pathname === "/v1/jobs") {
        expect(req.headers.get("X-API-Key")).toBe("valid-nico-key");
        return jsonResponse({ jobs: [] });
      }
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<App />);

    await user.type(screen.getByLabelText("Household key"), "valid-nico-key");
    await user.click(screen.getByRole("button", { name: "Unlock Cookbook" }));

    expect(await screen.findByText("nico")).toBeInTheDocument();
    expect(await screen.findByText("Crispy Garlic Butter Pasta")).toBeInTheDocument();
    expect(window.localStorage.getItem(API_KEY_STORAGE_KEY)).toBe("valid-nico-key");
    expect(fetchSpy).toHaveBeenCalled();
  });

  it("verifies a stored key on reload and enters the cookbook directly", async () => {
    window.localStorage.setItem(API_KEY_STORAGE_KEY, "stored-gf-key");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/me") {
        expect(req.headers.get("X-API-Key")).toBe("stored-gf-key");
        return jsonResponse({ user: "gf" });
      }
      if (req.url.pathname === "/v1/items") {
        return jsonResponse({ items: [] });
      }
      if (req.url.pathname === "/v1/jobs") {
        return jsonResponse({ jobs: [] });
      }
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<App />);

    expect(await screen.findByText("gf")).toBeInTheDocument();
    expect(await screen.findByText("Your cookbook is empty")).toBeInTheDocument();
  });

  it("clears a rejected stored key on reload and returns to sign-in", async () => {
    window.localStorage.setItem(API_KEY_STORAGE_KEY, "revoked-key");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      expect(req.url.pathname).toBe("/v1/me");
      return jsonResponse({ detail: "Invalid or missing API key" }, 401);
    });

    render(<App />);

    expect(await screen.findByLabelText("Household key")).toBeInTheDocument();
    expect(window.localStorage.getItem(API_KEY_STORAGE_KEY)).toBeNull();
  });

  it("clears the stored key and returns to sign-in when Sign out is clicked", async () => {
    const user = userEvent.setup();
    window.localStorage.setItem(API_KEY_STORAGE_KEY, "stored-nico-key");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/me") return jsonResponse({ user: "nico" });
      if (req.url.pathname === "/v1/items") return jsonResponse({ items: [] });
      if (req.url.pathname === "/v1/jobs") return jsonResponse({ jobs: [] });
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<App />);

    await screen.findByText("nico");
    await user.click(screen.getByRole("button", { name: "Sign out" }));

    expect(await screen.findByLabelText("Household key")).toBeInTheDocument();
    expect(window.localStorage.getItem(API_KEY_STORAGE_KEY)).toBeNull();
  });

  it("returns to sign-in and clears storage if a 401 occurs mid-session", async () => {
    window.localStorage.setItem(API_KEY_STORAGE_KEY, "expiring-key");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/me") return jsonResponse({ user: "nico" });
      if (req.url.pathname === "/v1/items") {
        return jsonResponse({ detail: "Invalid or missing API key" }, 401);
      }
      if (req.url.pathname === "/v1/jobs") return jsonResponse({ jobs: [] });
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByLabelText("Household key")).toBeInTheDocument();
    });
    expect(screen.getByRole("status")).toHaveTextContent(
      "Your household key is no longer valid. Please sign in again.",
    );
    expect(window.localStorage.getItem(API_KEY_STORAGE_KEY)).toBeNull();
  });

  it("revalidates and switches users when another tab replaces or clears the key", async () => {
    window.localStorage.setItem(API_KEY_STORAGE_KEY, "nico-key");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/me") {
        const key = req.headers.get("X-API-Key");
        return jsonResponse({ user: key === "gf-key" ? "gf" : "nico" });
      }
      if (req.url.pathname === "/v1/items") return jsonResponse({ items: [] });
      if (req.url.pathname === "/v1/jobs") return jsonResponse({ jobs: [] });
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<App />);
    expect(await screen.findByText("nico")).toBeInTheDocument();

    act(() => {
      window.localStorage.setItem(API_KEY_STORAGE_KEY, "gf-key");
      window.dispatchEvent(
        new StorageEvent("storage", {
          key: API_KEY_STORAGE_KEY,
          newValue: "gf-key",
        }),
      );
    });
    expect(await screen.findByText("gf")).toBeInTheDocument();

    act(() => {
      window.localStorage.removeItem(API_KEY_STORAGE_KEY);
      window.dispatchEvent(
        new StorageEvent("storage", {
          key: API_KEY_STORAGE_KEY,
          newValue: null,
        }),
      );
    });
    expect(await screen.findByLabelText("Household key")).toBeInTheDocument();
  });

  it("ignores a pending bootstrap /v1/me response after another tab clears the key", async () => {
    window.localStorage.setItem(API_KEY_STORAGE_KEY, "nico-key");
    const bootstrapDeferred = makeDeferred<Response>();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/me") {
        return bootstrapDeferred.promise;
      }
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<App />);
    expect(screen.getByText("Opening your cookbook...")).toBeInTheDocument();

    act(() => {
      window.localStorage.removeItem(API_KEY_STORAGE_KEY);
      window.dispatchEvent(
        new StorageEvent("storage", {
          key: API_KEY_STORAGE_KEY,
          newValue: null,
        }),
      );
    });
    expect(screen.getByLabelText("Household key")).toBeInTheDocument();

    await act(async () => {
      bootstrapDeferred.resolve(jsonResponse({ user: "nico" }));
      await Promise.resolve();
    });
    expect(screen.getByLabelText("Household key")).toBeInTheDocument();
    expect(screen.queryByText("nico")).not.toBeInTheDocument();
    expect(window.localStorage.getItem(API_KEY_STORAGE_KEY)).toBeNull();
  });

  it("ignores a late manual sign-in response after another tab switches the stored key", async () => {
    const user = userEvent.setup();
    const manualDeferred = makeDeferred<Response>();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/me") {
        const key = req.headers.get("X-API-Key");
        if (key === "manual-nico-key") {
          return manualDeferred.promise;
        }
        if (key === "other-tab-gf-key") {
          return jsonResponse({ user: "gf" });
        }
      }
      if (req.url.pathname === "/v1/items") return jsonResponse({ items: [] });
      if (req.url.pathname === "/v1/jobs") return jsonResponse({ jobs: [] });
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<App />);
    await user.type(screen.getByLabelText("Household key"), "manual-nico-key");
    await user.click(screen.getByRole("button", { name: "Unlock Cookbook" }));

    act(() => {
      window.localStorage.setItem(API_KEY_STORAGE_KEY, "other-tab-gf-key");
      window.dispatchEvent(
        new StorageEvent("storage", {
          key: API_KEY_STORAGE_KEY,
          newValue: "other-tab-gf-key",
        }),
      );
    });
    expect(await screen.findByText("gf")).toBeInTheDocument();

    await act(async () => {
      manualDeferred.resolve(jsonResponse({ user: "nico" }));
      await Promise.resolve();
    });
    expect(screen.getByText("gf")).toBeInTheDocument();
    expect(screen.queryByText("nico")).not.toBeInTheDocument();
    expect(window.localStorage.getItem(API_KEY_STORAGE_KEY)).toBe("other-tab-gf-key");
  });

  it("does not overwrite a key written before the storage event fires", async () => {
    const user = userEvent.setup();
    const manualDeferred = makeDeferred<Response>();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/me") {
        const key = req.headers.get("X-API-Key");
        if (key === "manual-nico-key") {
          return manualDeferred.promise;
        }
        if (key === "other-tab-gf-key") {
          return jsonResponse({ user: "gf" });
        }
      }
      if (req.url.pathname === "/v1/items") return jsonResponse({ items: [] });
      if (req.url.pathname === "/v1/jobs") return jsonResponse({ jobs: [] });
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<App />);
    await user.type(screen.getByLabelText("Household key"), "manual-nico-key");
    await user.click(screen.getByRole("button", { name: "Unlock Cookbook" }));

    window.localStorage.setItem(API_KEY_STORAGE_KEY, "other-tab-gf-key");

    await act(async () => {
      manualDeferred.resolve(jsonResponse({ user: "nico" }));
      await Promise.resolve();
    });

    expect(await screen.findByText("gf")).toBeInTheDocument();
    expect(window.localStorage.getItem(API_KEY_STORAGE_KEY)).toBe("other-tab-gf-key");
  });

  it("re-enables the sign-in form if a storage clear invalidates a pending submit", async () => {
    const user = userEvent.setup();
    const manualDeferred = makeDeferred<Response>();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/me") {
        return manualDeferred.promise;
      }
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<App />);
    await user.type(screen.getByLabelText("Household key"), "manual-key");
    await user.click(screen.getByRole("button", { name: "Unlock Cookbook" }));
    expect(screen.getByRole("button", { name: "Signing in..." })).toBeDisabled();

    act(() => {
      window.dispatchEvent(
        new StorageEvent("storage", {
          key: API_KEY_STORAGE_KEY,
          newValue: null,
        }),
      );
    });

    await act(async () => {
      manualDeferred.resolve(jsonResponse({ user: "nico" }));
      await Promise.resolve();
    });

    expect(screen.getByRole("button", { name: "Unlock Cookbook" })).toBeEnabled();
    expect(window.localStorage.getItem(API_KEY_STORAGE_KEY)).toBeNull();
  });

  it("signs in using the in-memory session key when localStorage writes throw", async () => {
    const user = userEvent.setup();
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("Storage full", "QuotaExceededError");
    });
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/me") {
        expect(req.headers.get("X-API-Key")).toBe("valid-nico-key");
        return jsonResponse({ user: "nico" });
      }
      if (req.url.pathname === "/v1/items") {
        expect(req.headers.get("X-API-Key")).toBe("valid-nico-key");
        return jsonResponse({ items: [makeItemSummary({ title: "Memory Session Pasta" })] });
      }
      if (req.url.pathname === "/v1/jobs") {
        expect(req.headers.get("X-API-Key")).toBe("valid-nico-key");
        return jsonResponse({ jobs: [] });
      }
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<App />);
    await user.type(screen.getByLabelText("Household key"), "valid-nico-key");
    await user.click(screen.getByRole("button", { name: "Unlock Cookbook" }));

    expect(await screen.findByText("nico")).toBeInTheDocument();
    expect(await screen.findByText("Memory Session Pasta")).toBeInTheDocument();
  });
});
