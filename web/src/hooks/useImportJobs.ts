import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  extractApiErrorMessage,
  fetchJob,
  fetchRecentJobs,
  isAbortError,
  submitReelIngest,
  type JobResponse,
} from "../api/client";
import { createIdempotencyKey } from "../utils/format";

const POLL_INTERVAL_MS = 1500;
const MAX_CONSECUTIVE_POLL_ERRORS = 5;
const RECENT_JOBS_LIMIT = 10;

interface UseImportJobsOptions {
  onJobSucceeded: () => void;
}

export function useImportJobs({ onJobSucceeded }: UseImportJobsOptions) {
  const [jobs, setJobs] = useState<JobResponse[]>([]);
  const [dismissedFailedIds, setDismissedFailedIds] = useState<Set<string>>(() => new Set());
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [pollError, setPollError] = useState<string | null>(null);

  const onJobSucceededRef = useRef(onJobSucceeded);
  onJobSucceededRef.current = onJobSucceeded;

  const isMountedRef = useRef(true);
  const trackedActiveJobIdsRef = useRef<Set<string>>(new Set());
  const pendingSubmissionRef = useRef<{ url: string; idempotencyKey: string } | null>(null);
  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pollControllerRef = useRef<AbortController | null>(null);
  const jobsSeqRef = useRef(0);
  const consecutivePollErrorsRef = useRef(0);

  const clearPollTimer = useCallback(() => {
    if (pollTimerRef.current !== null) {
      clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  const pollJobsNow = useCallback(async () => {
    clearPollTimer();
    pollControllerRef.current?.abort();

    const controller = new AbortController();
    pollControllerRef.current = controller;
    const seq = ++jobsSeqRef.current;

    try {
      const { data, error: apiError, response } = await fetchRecentJobs(
        RECENT_JOBS_LIMIT,
        controller.signal,
      );

      if (!isMountedRef.current || controller.signal.aborted || seq !== jobsSeqRef.current) {
        return;
      }

      if (response.status === 401) {
        return;
      }

      if (!response.ok || !data) {
        consecutivePollErrorsRef.current += 1;
        if (
          trackedActiveJobIdsRef.current.size > 0 &&
          consecutivePollErrorsRef.current < MAX_CONSECUTIVE_POLL_ERRORS
        ) {
          pollTimerRef.current = setTimeout(() => {
            void pollJobsNow();
          }, POLL_INTERVAL_MS);
          return;
        }
        setPollError(
          extractApiErrorMessage(apiError, "Could not check import progress right now."),
        );
        return;
      }

      const mergedJobs = [...data.jobs];
      const returnedIds = new Set(data.jobs.map((job) => job.id));
      const missingTrackedIds = Array.from(trackedActiveJobIdsRef.current).filter(
        (id) => !returnedIds.has(id),
      );
      let missingPollError: string | null = null;
      let missingHasTransientFailure = false;

      if (missingTrackedIds.length > 0) {
        const missingResults = await Promise.all(
          missingTrackedIds.map(async (jobId) => {
            try {
              const result = await fetchJob(jobId, controller.signal);
              return { jobId, result, threw: false as const };
            } catch (err) {
              return { jobId, err, threw: true as const };
            }
          }),
        );

        if (!isMountedRef.current || controller.signal.aborted || seq !== jobsSeqRef.current) {
          return;
        }

        for (const entry of missingResults) {
          if (entry.threw) {
            if (!isAbortError(entry.err)) {
              missingHasTransientFailure = true;
              missingPollError =
                "Could not check import progress. Check your connection and retry.";
            }
            continue;
          }

          const { data: jobData, error: jobApiError, response: jobResponse } = entry.result;
          if (jobResponse.status === 401) {
            return;
          }
          if (jobResponse.ok && jobData) {
            mergedJobs.push(jobData);
            continue;
          }
          if (jobResponse.status === 404) {
            trackedActiveJobIdsRef.current.delete(entry.jobId);
            continue;
          }
          missingHasTransientFailure = true;
          missingPollError = extractApiErrorMessage(
            jobApiError,
            "Could not check import progress right now.",
          );
        }
      }

      let shouldRefreshCookbook = false;
      let hasActive = false;

      for (const job of mergedJobs) {
        if (job.status === "queued" || job.status === "running") {
          hasActive = true;
          trackedActiveJobIdsRef.current.add(job.id);
        } else if (job.status === "succeeded") {
          if (trackedActiveJobIdsRef.current.has(job.id)) {
            shouldRefreshCookbook = true;
            trackedActiveJobIdsRef.current.delete(job.id);
          }
        } else if (job.status === "failed") {
          trackedActiveJobIdsRef.current.delete(job.id);
        }
      }

      setJobs(mergedJobs);

      if (shouldRefreshCookbook) {
        onJobSucceededRef.current();
      }

      if (missingHasTransientFailure) {
        consecutivePollErrorsRef.current += 1;
        if (
          trackedActiveJobIdsRef.current.size > 0 &&
          consecutivePollErrorsRef.current < MAX_CONSECUTIVE_POLL_ERRORS
        ) {
          setPollError(null);
          pollTimerRef.current = setTimeout(() => {
            void pollJobsNow();
          }, POLL_INTERVAL_MS);
          return;
        }
        setPollError(missingPollError);
        return;
      }

      consecutivePollErrorsRef.current = 0;
      setPollError(null);

      if (hasActive) {
        pollTimerRef.current = setTimeout(() => {
          void pollJobsNow();
        }, POLL_INTERVAL_MS);
      }
    } catch (err) {
      if (!isMountedRef.current || controller.signal.aborted || isAbortError(err) || seq !== jobsSeqRef.current) {
        return;
      }
      consecutivePollErrorsRef.current += 1;
      if (
        trackedActiveJobIdsRef.current.size > 0 &&
        consecutivePollErrorsRef.current < MAX_CONSECUTIVE_POLL_ERRORS
      ) {
        pollTimerRef.current = setTimeout(() => {
          void pollJobsNow();
        }, POLL_INTERVAL_MS);
        return;
      }
      setPollError("Could not check import progress. Check your connection and retry.");
    }
  }, [clearPollTimer]);

  useEffect(() => {
    isMountedRef.current = true;
    void pollJobsNow();

    return () => {
      isMountedRef.current = false;
      clearPollTimer();
      pollControllerRef.current?.abort();
    };
  }, [clearPollTimer, pollJobsNow]);

  const submitReel = useCallback(
    async (rawUrl: string): Promise<boolean> => {
      const trimmed = rawUrl.trim();
      if (!trimmed) {
        return false;
      }

      const idempotencyKey =
        pendingSubmissionRef.current?.url === trimmed
          ? pendingSubmissionRef.current.idempotencyKey
          : createIdempotencyKey();
      pendingSubmissionRef.current = { url: trimmed, idempotencyKey };

      setIsSubmitting(true);
      setSubmitError(null);

      try {
        const { data, error: apiError, response } = await submitReelIngest(trimmed, idempotencyKey);
        if (!isMountedRef.current) {
          return false;
        }

        if (response.status < 500) {
          pendingSubmissionRef.current = null;
        }

        if (response.status === 401) {
          return false;
        }

        if (response.status === 202 && data) {
          if (data.status === "queued" || data.status === "running") {
            trackedActiveJobIdsRef.current.add(data.job_id);
          } else if (data.status === "succeeded") {
            onJobSucceededRef.current();
          }
          consecutivePollErrorsRef.current = 0;
          setPollError(null);
          void pollJobsNow();
          return true;
        }

        setSubmitError(
          extractApiErrorMessage(apiError, "Could not import that URL. Please check it and try again."),
        );
        return false;
      } catch {
        if (!isMountedRef.current) {
          return false;
        }
        setSubmitError("Could not reach Mini Chef. Check your connection and try again.");
        return false;
      } finally {
        if (isMountedRef.current) {
          setIsSubmitting(false);
        }
      }
    },
    [pollJobsNow],
  );

  const clearSubmitError = useCallback(() => {
    setSubmitError(null);
  }, []);

  const dismissFailedJob = useCallback((jobId: string) => {
    setDismissedFailedIds((prev) => {
      const next = new Set(prev);
      next.add(jobId);
      return next;
    });
  }, []);

  const retryPoll = useCallback(() => {
    consecutivePollErrorsRef.current = 0;
    setPollError(null);
    void pollJobsNow();
  }, [pollJobsNow]);

  const activeJobs = useMemo(
    () => jobs.filter((job) => job.status === "queued" || job.status === "running"),
    [jobs],
  );

  const failedJobs = useMemo(
    () =>
      jobs.filter(
        (job) => job.status === "failed" && !dismissedFailedIds.has(job.id),
      ),
    [jobs, dismissedFailedIds],
  );

  return {
    activeJobs,
    failedJobs,
    isSubmitting,
    submitError,
    pollError,
    submitReel,
    clearSubmitError,
    dismissFailedJob,
    retryPoll,
  };
}
