import { useCallback, useEffect, useState } from "react";
import { ChefHat, Loader2, RefreshCw } from "lucide-react";
import {
  API_KEY_STORAGE_KEY,
  clearStoredApiKey,
  extractApiErrorMessage,
  fetchMe,
  getActiveSessionKey,
  getStoredApiKey,
  isAbortError,
  isValidAsciiHeaderValue,
  setActiveSessionKey,
  setStoredApiKey,
  setUnauthorizedHandler,
} from "./api/client";
import { CookbookShell } from "./components/CookbookShell";
import { SignInScreen } from "./components/SignInScreen";

type SessionState =
  | { status: "checking" }
  | { status: "signed_out" }
  | { status: "bootstrap_error"; message: string }
  | { status: "signed_in"; user: string };

export default function App() {
  const [session, setSession] = useState<SessionState>(() =>
    getStoredApiKey() ? { status: "checking" } : { status: "signed_out" },
  );
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);
  const [bootstrapAttempt, setBootstrapAttempt] = useState(0);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setActiveSessionKey(null);
      setSessionNotice("Your household key is no longer valid. Please sign in again.");
      setSession({ status: "signed_out" });
    });
    return () => {
      setUnauthorizedHandler(null);
      setActiveSessionKey(null);
    };
  }, []);

  useEffect(() => {
    function handleStorageChange(event: StorageEvent) {
      if (event.key !== null && event.key !== API_KEY_STORAGE_KEY) {
        return;
      }
      const nextKey = getStoredApiKey();
      if (!nextKey) {
        setActiveSessionKey(null);
        setSessionNotice(null);
        setSession({ status: "signed_out" });
        return;
      }
      if (nextKey !== getActiveSessionKey()) {
        setActiveSessionKey(null);
        setSessionNotice(null);
        setBootstrapAttempt((prev) => prev + 1);
      }
    }

    window.addEventListener("storage", handleStorageChange);
    return () => {
      window.removeEventListener("storage", handleStorageChange);
    };
  }, []);

  useEffect(() => {
    const storedKey = getStoredApiKey();
    if (!storedKey) {
      setActiveSessionKey(null);
      setSession({ status: "signed_out" });
      return;
    }

    if (!isValidAsciiHeaderValue(storedKey)) {
      setActiveSessionKey(null);
      clearStoredApiKey();
      setSessionNotice("Saved household key was rejected. Please sign in again.");
      setSession({ status: "signed_out" });
      return;
    }

    const controller = new AbortController();
    setActiveSessionKey(null);
    setSession({ status: "checking" });

    (async () => {
      try {
        const { data, error, response } = await fetchMe({
          apiKey: storedKey,
          signal: controller.signal,
        });
        if (controller.signal.aborted) {
          return;
        }

        if (response.ok && data?.user) {
          setActiveSessionKey(storedKey);
          setSessionNotice(null);
          setSession({ status: "signed_in", user: data.user });
          return;
        }

        if (response.status === 401) {
          if (getStoredApiKey() === storedKey) {
            clearStoredApiKey();
          }
          setActiveSessionKey(null);
          setSessionNotice("Your household key is no longer valid. Please sign in again.");
          setSession({ status: "signed_out" });
          return;
        }

        setSession({
          status: "bootstrap_error",
          message: extractApiErrorMessage(
            error,
            "Could not reach Mini Chef. Check your connection and try again.",
          ),
        });
      } catch (error) {
        if (controller.signal.aborted || isAbortError(error)) {
          return;
        }
        setSession({
          status: "bootstrap_error",
          message: "Could not reach Mini Chef. Check your connection and try again.",
        });
      }
    })();

    return () => {
      controller.abort();
    };
  }, [bootstrapAttempt]);

  const handleSignedIn = useCallback((user: string, apiKey: string) => {
    setStoredApiKey(apiKey);
    setActiveSessionKey(apiKey);
    setSessionNotice(null);
    setSession({ status: "signed_in", user });
  }, []);

  const handleSignOut = useCallback(() => {
    setActiveSessionKey(null);
    clearStoredApiKey();
    setSessionNotice(null);
    setSession({ status: "signed_out" });
  }, []);

  if (session.status === "checking") {
    return (
      <main className="min-h-screen flex flex-col items-center justify-center gap-3 px-4 text-stone-600">
        <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-orange-600 text-amber-50 shadow-sm">
          <ChefHat className="h-6 w-6" aria-hidden="true" />
        </div>
        <div className="flex items-center gap-2 text-sm font-medium">
          <Loader2 className="h-4 w-4 animate-spin text-orange-600" aria-hidden="true" />
          <span>Opening your cookbook...</span>
        </div>
      </main>
    );
  }

  if (session.status === "bootstrap_error") {
    return (
      <main className="min-h-screen flex items-center justify-center px-4 py-10">
        <div className="w-full max-w-sm rounded-3xl border border-stone-200/90 bg-white/95 p-6 text-center shadow-sm sm:p-8">
          <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-amber-100 text-amber-700">
            <ChefHat className="h-6 w-6" aria-hidden="true" />
          </div>
          <h1 className="text-xl font-semibold text-stone-900">Unable to connect</h1>
          <p role="alert" className="mt-2 text-sm leading-relaxed text-stone-600">
            {session.message}
          </p>
          <div className="mt-6 space-y-2.5">
            <button
              type="button"
              onClick={() => setBootstrapAttempt((prev) => prev + 1)}
              className="flex w-full items-center justify-center gap-2 rounded-2xl bg-orange-600 px-4 py-3 text-sm font-medium text-white shadow-sm transition hover:bg-orange-700 focus:outline-none focus:ring-2 focus:ring-orange-500/40"
            >
              <RefreshCw className="h-4 w-4" aria-hidden="true" />
              <span>Try again</span>
            </button>
            <button
              type="button"
              onClick={handleSignOut}
              className="w-full rounded-2xl border border-stone-300 bg-white px-4 py-2.5 text-sm font-medium text-stone-700 transition hover:bg-stone-50 focus:outline-none focus:ring-2 focus:ring-stone-400/30"
            >
              Use a different key
            </button>
          </div>
        </div>
      </main>
    );
  }

  if (session.status === "signed_out") {
    return <SignInScreen sessionNotice={sessionNotice} onSignedIn={handleSignedIn} />;
  }

  return <CookbookShell user={session.user} onSignOut={handleSignOut} />;
}
