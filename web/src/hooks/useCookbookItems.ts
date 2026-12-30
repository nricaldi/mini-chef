import { useCallback, useEffect, useRef, useState } from "react";
import {
  extractApiErrorMessage,
  fetchRecipes,
  isAbortError,
  type ItemSummary,
} from "../api/client";

const SEARCH_DEBOUNCE_MS = 220;

export function useCookbookItems() {
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [loadedQuery, setLoadedQuery] = useState<string | null>(null);
  const [items, setItems] = useState<ItemSummary[] | null>(null);
  const [isFetching, setIsFetching] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);

  const debounceTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const requestSeqRef = useRef(0);

  useEffect(() => {
    if (debounceTimerRef.current !== null) {
      clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }

    if (query === debouncedQuery) {
      return;
    }

    debounceTimerRef.current = setTimeout(() => {
      debounceTimerRef.current = null;
      setDebouncedQuery(query);
    }, SEARCH_DEBOUNCE_MS);

    return () => {
      if (debounceTimerRef.current !== null) {
        clearTimeout(debounceTimerRef.current);
        debounceTimerRef.current = null;
      }
    };
  }, [query, debouncedQuery]);

  useEffect(() => {
    const controller = new AbortController();
    const seq = ++requestSeqRef.current;

    setIsFetching(true);
    setError(null);

    (async () => {
      try {
        const { data, error: apiError, response } = await fetchRecipes({
          q: debouncedQuery,
          signal: controller.signal,
        });

        if (controller.signal.aborted || seq !== requestSeqRef.current) {
          return;
        }

        if (response.status === 401) {
          return;
        }

        if (response.ok && data) {
          setItems(data.items);
          setLoadedQuery(debouncedQuery.trim());
          setError(null);
          return;
        }

        setError(
          extractApiErrorMessage(apiError, "Could not load recipes. Please try again."),
        );
      } catch (err) {
        if (controller.signal.aborted || isAbortError(err) || seq !== requestSeqRef.current) {
          return;
        }
        setError("Could not reach Mini Chef. Check your connection and try again.");
      } finally {
        if (!controller.signal.aborted && seq === requestSeqRef.current) {
          setIsFetching(false);
        }
      }
    })();

    return () => {
      controller.abort();
    };
  }, [debouncedQuery, refreshTick]);

  const clearQuery = useCallback(() => {
    if (debounceTimerRef.current !== null) {
      clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    setQuery("");
    setDebouncedQuery("");
  }, []);

  const refresh = useCallback(() => {
    setRefreshTick((prev) => prev + 1);
  }, []);

  return {
    query,
    setQuery,
    loadedQuery: loadedQuery ?? "",
    isResultsCurrent: loadedQuery === query.trim() && !isFetching,
    clearQuery,
    items,
    isInitialLoading: items === null && isFetching && !error,
    isSearching: items !== null && isFetching,
    error,
    refresh,
  };
}
