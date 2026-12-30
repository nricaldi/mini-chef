import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { CookbookShell } from "../components/CookbookShell";
import { extractRequestInfo, jsonResponse, makeItemSummary, makeJobResponse } from "./fixtures";

describe("Reel URL import and live progress polling", () => {
  it("shows server 422 error inline and preserves user input", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/items") return jsonResponse({ items: [] });
      if (req.url.pathname === "/v1/jobs") return jsonResponse({ jobs: [] });
      if (req.url.pathname === "/v1/ingest") {
        const body = (await req.readJson()) as Record<string, unknown>;
        expect(body.target_type).toBe("recipe");
        expect(typeof body.idempotency_key).toBe("string");
        expect(body).not.toHaveProperty("note");
        return jsonResponse(
          { detail: "Unsupported URL. Only Instagram Reel URLs are supported." },
          422,
        );
      }
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<CookbookShell user="nico" onSignOut={() => {}} />);

    const urlInput = await screen.findByLabelText("Paste an Instagram Reel URL");
    await user.type(urlInput, "https://example.com/not-a-reel");
    await user.click(screen.getByRole("button", { name: "Import Reel" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Unsupported URL. Only Instagram Reel URLs are supported.",
    );
    expect(urlInput).toHaveValue("https://example.com/not-a-reel");
  });

  it("polls active job stages on 202, refreshes recipes on succeeded, and stops polling", async () => {
    vi.useFakeTimers();
    let jobPollCount = 0;
    let itemsFetchCount = 0;

    const jobResponses = [
      [],
      [makeJobResponse({ id: "job-42", status: "queued", stage: "queued" })],
      [makeJobResponse({ id: "job-42", status: "running", stage: "fetching_media" })],
      [makeJobResponse({ id: "job-42", status: "running", stage: "transcribing" })],
      [makeJobResponse({ id: "job-42", status: "running", stage: "reading_frames" })],
      [makeJobResponse({ id: "job-42", status: "running", stage: "extracting" })],
      [makeJobResponse({ id: "job-42", status: "succeeded", stage: "done", item_id: "new-1" })],
    ];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/items") {
        itemsFetchCount += 1;
        return jsonResponse({
          items:
            itemsFetchCount >= 2
              ? [makeItemSummary({ id: "new-1", title: "Freshly Imported Pasta" })]
              : [],
        });
      }
      if (req.url.pathname === "/v1/jobs") {
        expect(req.url.searchParams.get("limit")).toBe("10");
        const nextJobs = jobResponses[Math.min(jobPollCount, jobResponses.length - 1)];
        jobPollCount += 1;
        return jsonResponse({ jobs: nextJobs });
      }
      if (req.url.pathname === "/v1/ingest") {
        return jsonResponse({ job_id: "job-42", status: "queued", stage: "queued" }, 202);
      }
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<CookbookShell user="nico" onSignOut={() => {}} />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(screen.getByText("Your cookbook is empty")).toBeInTheDocument();
    expect(jobPollCount).toBe(1);

    const urlInput = screen.getByLabelText("Paste an Instagram Reel URL");
    fireEvent.change(urlInput, { target: { value: "https://www.instagram.com/reel/NEWREEL/" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Import Reel" }));
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(urlInput).toHaveValue("");
    expect(screen.getByText("Queued...")).toBeInTheDocument();

    const expectedStages = [
      "Fetching Reel...",
      "Listening to audio...",
      "Reading on-screen text...",
      "Building recipe...",
    ];
    for (const stageLabel of expectedStages) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1500);
      });
      expect(screen.getByText(stageLabel)).toBeInTheDocument();
    }

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500);
    });
    expect(screen.getByText("Freshly Imported Pasta")).toBeInTheDocument();
    expect(screen.queryByText("Building recipe...")).not.toBeInTheDocument();

    const settledPollCount = jobPollCount;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000);
    });
    expect(jobPollCount).toBe(settledPollCount);
  });

  it("displays failed job error clearly and allows dismissing it", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = extractRequestInfo(input, init);
      if (req.url.pathname === "/v1/items") return jsonResponse({ items: [] });
      if (req.url.pathname === "/v1/jobs") {
        return jsonResponse({
          jobs: [
            makeJobResponse({
              id: "job-fail-1",
              status: "failed",
              stage: "failed",
              error_message: "Media is unavailable or private.",
            }),
          ],
        });
      }
      throw new Error(`Unexpected request: ${req.url.pathname}`);
    });

    render(<CookbookShell user="nico" onSignOut={() => {}} />);

    expect(await screen.findByText("Media is unavailable or private.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Dismiss failed import" }));
    expect(screen.queryByText("Media is unavailable or private.")).not.toBeInTheDocument();
  });
});
