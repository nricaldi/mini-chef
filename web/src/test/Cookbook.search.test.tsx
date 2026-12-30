import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CookbookShell } from "../components/CookbookShell";
import {
  extractRequestInfo,
  jsonResponse,
  makeDeferred,
  makeItemSummary,
} from "./fixtures";

describe("Cookbook debounced search and stale-response protection", () => {
  it("debounces typing and clears back to the full list immediately", async () => {
    vi.useFakeTimers();
    const itemQueries: Array<string | null> = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/items") {
        expect(req.url.searchParams.get("type")).toBe("recipe");
        itemQueries.push(req.url.searchParams.get("q"));
        return jsonResponse({
          items: [makeItemSummary({ title: req.url.searchParams.get("q") ? "Garlic Noodles" : "All Recipes" })],
        });
      }
      if (req.url.pathname === "/v1/jobs") {
        return jsonResponse({ jobs: [] });
      }
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<CookbookShell user="nico" onSignOut={() => {}} />);
    await act(async () => {
      await Promise.resolve();
    });

    expect(screen.getByText("All Recipes")).toBeInTheDocument();
    expect(itemQueries).toEqual([null]);

    const searchInput = screen.getByRole("searchbox", { name: "Search recipes" });
    fireEvent.change(searchInput, { target: { value: "g" } });
    fireEvent.change(searchInput, { target: { value: "gar" } });
    fireEvent.change(searchInput, { target: { value: "garlic" } });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(150);
    });
    expect(itemQueries).toEqual([null]);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(100);
    });
    expect(itemQueries).toEqual([null, "garlic"]);
    expect(screen.getByText("Garlic Noodles")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    await act(async () => {
      await Promise.resolve();
    });
    expect(itemQueries).toEqual([null, "garlic", null]);
    expect(screen.getByText("All Recipes")).toBeInTheDocument();
  });

  it("ignores stale responses that resolve after a newer search request", async () => {
    vi.useFakeTimers();
    const pastaDeferred = makeDeferred<Response>();
    const garlicDeferred = makeDeferred<Response>();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/items") {
        const q = req.url.searchParams.get("q");
        if (!q) {
          return jsonResponse({ items: [makeItemSummary({ id: "init", title: "Initial Dish" })] });
        }
        if (q === "pasta") {
          return pastaDeferred.promise;
        }
        if (q === "garlic") {
          return garlicDeferred.promise;
        }
      }
      if (req.url.pathname === "/v1/jobs") {
        return jsonResponse({ jobs: [] });
      }
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<CookbookShell user="nico" onSignOut={() => {}} />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(screen.getByText("Initial Dish")).toBeInTheDocument();

    const searchInput = screen.getByRole("searchbox", { name: "Search recipes" });
    fireEvent.change(searchInput, { target: { value: "pasta" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    fireEvent.change(searchInput, { target: { value: "garlic" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    await act(async () => {
      garlicDeferred.resolve(
        jsonResponse({ items: [makeItemSummary({ id: "g1", title: "Garlic Soup" })] }),
      );
      await Promise.resolve();
    });
    expect(screen.getByText("Garlic Soup")).toBeInTheDocument();

    await act(async () => {
      pastaDeferred.resolve(
        jsonResponse({ items: [makeItemSummary({ id: "p1", title: "Stale Pasta" })] }),
      );
      await Promise.resolve();
    });
    expect(screen.getByText("Garlic Soup")).toBeInTheDocument();
    expect(screen.queryByText("Stale Pasta")).not.toBeInTheDocument();
  });

  it("does not show stale empty states for a new or cleared query while pending", async () => {
    vi.useFakeTimers();
    const secondDeferred = makeDeferred<Response>();
    const clearDeferred = makeDeferred<Response>();
    let emptyQueryCalls = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/items") {
        const q = req.url.searchParams.get("q");
        if (q === "truffle") {
          return jsonResponse({ items: [] });
        }
        if (q === "garlic") {
          return secondDeferred.promise;
        }
        if (!q) {
          emptyQueryCalls += 1;
          if (emptyQueryCalls === 1) {
            return jsonResponse({ items: [makeItemSummary({ id: "init", title: "Initial Dish" })] });
          }
          return clearDeferred.promise;
        }
      }
      if (req.url.pathname === "/v1/jobs") {
        return jsonResponse({ jobs: [] });
      }
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<CookbookShell user="nico" onSignOut={() => {}} />);
    await act(async () => {
      await Promise.resolve();
    });

    const searchInput = screen.getByRole("searchbox", { name: "Search recipes" });
    fireEvent.change(searchInput, { target: { value: "truffle" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    expect(screen.getByText("No matching recipes")).toBeInTheDocument();

    fireEvent.change(searchInput, { target: { value: "garlic" } });
    expect(screen.queryByText("No matching recipes")).not.toBeInTheDocument();
    expect(screen.getByText("Searching recipes...")).toBeInTheDocument();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    expect(screen.queryByText("No matching recipes")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(screen.queryByText("Your cookbook is empty")).not.toBeInTheDocument();
    expect(screen.getByText("Searching recipes...")).toBeInTheDocument();

    await act(async () => {
      secondDeferred.resolve(jsonResponse({ items: [] }));
      await Promise.resolve();
    });
    expect(screen.queryByText("Your cookbook is empty")).not.toBeInTheDocument();

    await act(async () => {
      clearDeferred.resolve(
        jsonResponse({ items: [makeItemSummary({ id: "init", title: "Initial Dish" })] }),
      );
      await Promise.resolve();
    });
    expect(screen.getByText("Initial Dish")).toBeInTheDocument();
  });
});
