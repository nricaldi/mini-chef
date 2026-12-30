import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { CookbookShell } from "../components/CookbookShell";
import { extractRequestInfo, jsonResponse, makeItemSummary } from "./fixtures";

describe("Cookbook list rendering", () => {
  it("renders recipe details, needs_review badge only when needed, and safe external link", async () => {
    const readyItem = makeItemSummary({
      id: "ready-1",
      title: "Crispy Garlic Butter Pasta",
      status: "ready",
      ingredient_count: 1,
      step_count: 3,
      tags: ["pasta", "quick"],
      created_by: "nico",
      source_url: "https://www.instagram.com/reel/READY1/",
    });
    const reviewItem = makeItemSummary({
      id: "review-1",
      title: "Spicy Chili Noodles",
      summary: "Quantities eyeballed in the clip.",
      status: "needs_review",
      ingredient_count: 3,
      step_count: 1,
      tags: ["noodles"],
      created_by: "gf",
      source_url: "https://www.instagram.com/reel/REVIEW1/",
      thumbnail_url: "https://cdn.example.com/noodles.jpg",
    });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/items") {
        return jsonResponse({ items: [readyItem, reviewItem] });
      }
      if (req.url.pathname === "/v1/jobs") {
        return jsonResponse({ jobs: [] });
      }
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<CookbookShell user="nico" onSignOut={() => {}} />);

    expect(await screen.findByText("Crispy Garlic Butter Pasta")).toBeInTheDocument();
    expect(screen.getByText("Spicy Chili Noodles")).toBeInTheDocument();

    expect(screen.getAllByText("Needs review")).toHaveLength(1);
    expect(screen.getByText("1 ingredient")).toBeInTheDocument();
    expect(screen.getByText("3 steps")).toBeInTheDocument();
    expect(screen.getByText("3 ingredients")).toBeInTheDocument();
    expect(screen.getByText("1 step")).toBeInTheDocument();
    expect(screen.getByText("pasta")).toBeInTheDocument();
    expect(screen.getByText("quick")).toBeInTheDocument();
    expect(screen.getByText("noodles")).toBeInTheDocument();
    expect(screen.getByText("Saved by nico")).toBeInTheDocument();
    expect(screen.getByText("Saved by gf")).toBeInTheDocument();

    const reelLinks = screen.getAllByRole("link", { name: "Original Reel" });
    expect(reelLinks).toHaveLength(2);
    expect(reelLinks[0]).toHaveAttribute("href", "https://www.instagram.com/reel/READY1/");
    expect(reelLinks[0]).toHaveAttribute("target", "_blank");
    expect(reelLinks[0]).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("replaces broken thumbnails with a graceful fallback placeholder", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/items") {
        return jsonResponse({
          items: [
            makeItemSummary({
              title: "Broken Image Pasta",
              thumbnail_url: "https://cdn.example.com/missing.jpg",
            }),
          ],
        });
      }
      if (req.url.pathname === "/v1/jobs") {
        return jsonResponse({ jobs: [] });
      }
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<CookbookShell user="nico" onSignOut={() => {}} />);

    const img = await screen.findByRole("img", { name: "Broken Image Pasta" });
    fireEvent.error(img);

    expect(screen.queryByRole("img", { name: "Broken Image Pasta" })).not.toBeInTheDocument();
    expect(screen.getByTestId("recipe-thumbnail-fallback")).toBeInTheDocument();
  });

  it("renders empty cookbook state when there are no saved recipes", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/items") return jsonResponse({ items: [] });
      if (req.url.pathname === "/v1/jobs") return jsonResponse({ jobs: [] });
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<CookbookShell user="nico" onSignOut={() => {}} />);

    expect(await screen.findByText("Your cookbook is empty")).toBeInTheDocument();
  });

  it("renders zero-search-matches state with a working Clear search button", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/items") {
        const q = req.url.searchParams.get("q");
        return jsonResponse({
          items: q ? [] : [makeItemSummary({ title: "Garlic Pasta" })],
        });
      }
      if (req.url.pathname === "/v1/jobs") return jsonResponse({ jobs: [] });
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<CookbookShell user="nico" onSignOut={() => {}} />);

    expect(await screen.findByText("Garlic Pasta")).toBeInTheDocument();
    await user.type(screen.getByRole("searchbox", { name: "Search recipes" }), "truffle");

    expect(await screen.findByText("No matching recipes")).toBeInTheDocument();
    const clearButtons = screen.getAllByRole("button", { name: "Clear search" });
    await user.click(clearButtons[clearButtons.length - 1]);

    expect(await screen.findByText("Garlic Pasta")).toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: "Search recipes" })).toHaveValue("");
  });
});
