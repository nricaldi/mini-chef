import { type FormEvent, useEffect, useRef, useState } from "react";
import { ChefHat, Eye, EyeOff, KeyRound, Loader2 } from "lucide-react";
import {
  extractApiErrorMessage,
  fetchMe,
  getStoredApiKey,
  isAbortError,
  isValidAsciiHeaderValue,
} from "../api/client";

interface SignInScreenProps {
  sessionNotice?: string | null;
  getSessionEpoch: () => number;
  onSignedIn: (
    user: string,
    apiKey: string,
    startedEpoch: number,
    initialStoredKey: string | null,
  ) => void;
}

export function SignInScreen({
  sessionNotice,
  getSessionEpoch,
  onSignedIn,
}: SignInScreenProps) {
  const [keyInput, setKeyInput] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submitControllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      submitControllerRef.current?.abort();
      submitControllerRef.current = null;
    };
  }, []);

  const trimmedInput = keyInput.trim();

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!trimmedInput || isSubmitting) {
      return;
    }

    if (!isValidAsciiHeaderValue(trimmedInput)) {
      setError("Invalid household key. Double-check the key and try again.");
      return;
    }

    submitControllerRef.current?.abort();
    const controller = new AbortController();
    submitControllerRef.current = controller;
    const startedEpoch = getSessionEpoch();
    const initialStoredKey = getStoredApiKey();

    setIsSubmitting(true);
    setError(null);

    try {
      const { data, error: apiError, response } = await fetchMe({
        apiKey: trimmedInput,
        signal: controller.signal,
      });
      if (controller.signal.aborted || startedEpoch !== getSessionEpoch()) {
        return;
      }

      if (response.ok && data?.user) {
        onSignedIn(data.user, trimmedInput, startedEpoch, initialStoredKey);
        return;
      }

      if (response.status === 401) {
        setError("Invalid household key. Double-check the key and try again.");
        return;
      }

      setError(
        extractApiErrorMessage(
          apiError,
          "Could not reach Mini Chef. Check your connection and try again.",
        ),
      );
    } catch (err) {
      if (
        controller.signal.aborted ||
        isAbortError(err) ||
        startedEpoch !== getSessionEpoch()
      ) {
        return;
      }
      setError("Could not reach Mini Chef. Check your connection and try again.");
    } finally {
      if (submitControllerRef.current === controller) {
        submitControllerRef.current = null;
        setIsSubmitting(false);
      }
    }
  }

  return (
    <main className="min-h-screen flex items-center justify-center px-4 py-10">
      <div className="w-full max-w-sm rounded-3xl border border-stone-200/90 bg-white/95 p-6 shadow-sm sm:p-8">
        <div className="flex flex-col items-center text-center">
          <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-orange-600 text-amber-50 shadow-sm">
            <ChefHat className="h-7 w-7" aria-hidden="true" />
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-stone-900">Mini Chef</h1>
          <p className="mt-1.5 text-sm leading-relaxed text-stone-600">
            Enter your household key once to unlock the shared cookbook and import Instagram Reels.
          </p>
        </div>

        {sessionNotice ? (
          <div
            role="status"
            className="mt-5 rounded-2xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-sm text-amber-900"
          >
            {sessionNotice}
          </div>
        ) : null}

        <form onSubmit={handleSubmit} className="mt-6 space-y-4" noValidate>
          <div>
            <label
              htmlFor="household-key"
              className="block text-sm font-medium text-stone-800"
            >
              Household key
            </label>
            <div className="relative mt-1.5">
              <KeyRound
                className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-stone-400"
                aria-hidden="true"
              />
              <input
                id="household-key"
                name="household-key"
                type={showKey ? "text" : "password"}
                value={keyInput}
                onChange={(event) => {
                  setKeyInput(event.target.value);
                  if (error) {
                    setError(null);
                  }
                }}
                placeholder="Paste your key"
                autoComplete="current-password"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                disabled={isSubmitting}
                className="w-full rounded-2xl border border-stone-300 bg-stone-50/70 py-3 pl-10 pr-12 text-base text-stone-900 placeholder:text-stone-400 focus:border-orange-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-orange-500/20 disabled:opacity-60"
              />
              <button
                type="button"
                onClick={() => setShowKey((prev) => !prev)}
                aria-label={showKey ? "Hide key" : "Show key"}
                aria-pressed={showKey}
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded-xl p-2 text-stone-500 transition hover:bg-stone-200/60 hover:text-stone-700 focus:outline-none focus:ring-2 focus:ring-orange-500/30"
              >
                {showKey ? (
                  <EyeOff className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <Eye className="h-4 w-4" aria-hidden="true" />
                )}
              </button>
            </div>
          </div>

          {error ? (
            <p
              role="alert"
              className="rounded-2xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-800"
            >
              {error}
            </p>
          ) : null}

          <button
            type="submit"
            disabled={!trimmedInput || isSubmitting}
            className="flex w-full items-center justify-center gap-2 rounded-2xl bg-orange-600 px-4 py-3 text-base font-medium text-white shadow-sm transition hover:bg-orange-700 focus:outline-none focus:ring-2 focus:ring-orange-500/40 disabled:cursor-not-allowed disabled:bg-stone-300 disabled:text-stone-500"
          >
            {isSubmitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                <span>Signing in...</span>
              </>
            ) : (
              <span>Unlock Cookbook</span>
            )}
          </button>
        </form>
      </div>
    </main>
  );
}
