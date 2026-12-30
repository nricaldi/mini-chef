import { AlertCircle, Loader2, RefreshCw, X } from "lucide-react";
import type { JobResponse } from "../api/client";
import { formatShortSourceUrl, JOB_STAGE_LABELS } from "../utils/format";

interface ImportJobsBannerProps {
  activeJobs: JobResponse[];
  failedJobs: JobResponse[];
  pollError: string | null;
  onDismissFailed: (jobId: string) => void;
  onRetryPoll: () => void;
}

export function ImportJobsBanner({
  activeJobs,
  failedJobs,
  pollError,
  onDismissFailed,
  onRetryPoll,
}: ImportJobsBannerProps) {
  if (activeJobs.length === 0 && failedJobs.length === 0 && !pollError) {
    return null;
  }

  return (
    <section aria-label="Import status" className="space-y-2.5">
      {activeJobs.length > 0 ? (
        <div aria-live="polite" className="space-y-2">
          {activeJobs.map((job) => (
            <div
              key={job.id}
              className="flex items-center gap-3 rounded-2xl border border-orange-200 bg-orange-50/90 px-4 py-3 text-stone-900"
            >
              <Loader2
                className="h-4 w-4 shrink-0 animate-spin text-orange-600"
                aria-hidden="true"
              />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold text-orange-950">
                  {JOB_STAGE_LABELS[job.stage]}
                </p>
                <p className="truncate text-xs text-orange-800/85">
                  {formatShortSourceUrl(job.source_url)} · {job.created_by}
                </p>
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {failedJobs.map((job) => (
        <div
          key={job.id}
          role="alert"
          className="flex items-start gap-3 rounded-2xl border border-red-200 bg-red-50 px-4 py-3 text-red-950"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" aria-hidden="true" />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold">Import failed</p>
            <p className="mt-0.5 text-sm text-red-800">
              {job.error_message?.trim() || "Could not extract a usable recipe from this Reel."}
            </p>
            <p className="mt-1 truncate text-xs text-red-700/80">
              {formatShortSourceUrl(job.source_url)}
            </p>
          </div>
          <button
            type="button"
            onClick={() => onDismissFailed(job.id)}
            aria-label="Dismiss failed import"
            className="inline-flex shrink-0 items-center gap-1 rounded-xl px-2 py-1 text-xs font-medium text-red-800 transition hover:bg-red-100 focus:outline-none focus:ring-2 focus:ring-red-400/40"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Dismiss</span>
          </button>
        </div>
      ))}

      {pollError ? (
        <div
          role="status"
          className="flex items-center justify-between gap-3 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-900"
        >
          <span>{pollError}</span>
          <button
            type="button"
            onClick={onRetryPoll}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-amber-300 bg-white px-2.5 py-1 text-xs font-medium text-amber-900 transition hover:bg-amber-100 focus:outline-none focus:ring-2 focus:ring-amber-400/40"
          >
            <RefreshCw className="h-3 w-3" aria-hidden="true" />
            <span>Retry</span>
          </button>
        </div>
      ) : null}
    </section>
  );
}
