import { BookOpen, ChefHat, Loader2, LogOut, RefreshCw, SearchX } from "lucide-react";
import { useCookbookItems } from "../hooks/useCookbookItems";
import { useImportJobs } from "../hooks/useImportJobs";
import { ImportJobsBanner } from "./ImportJobsBanner";
import { RecipeCard } from "./RecipeCard";
import { ReelImportForm } from "./ReelImportForm";
import { SearchBar } from "./SearchBar";

interface CookbookShellProps {
  user: string;
  onSignOut: () => void;
}

export function CookbookShell({ user, onSignOut }: CookbookShellProps) {
  const {
    query,
    setQuery,
    loadedQuery,
    isResultsCurrent,
    clearQuery,
    items,
    isInitialLoading,
    isSearching,
    error: itemsError,
    refresh: refreshRecipes,
  } = useCookbookItems();

  const {
    activeJobs,
    failedJobs,
    isSubmitting,
    submitError,
    pollError,
    submitReel,
    clearSubmitError,
    dismissFailedJob,
    retryPoll,
  } = useImportJobs({
    onJobSucceeded: refreshRecipes,
  });

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-10 border-b border-stone-200/80 bg-[#fffaf3]/90 backdrop-blur">
        <div className="mx-auto flex max-w-3xl items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-orange-600 text-amber-50 shadow-xs">
              <ChefHat className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h1 className="text-lg font-semibold leading-tight tracking-tight text-stone-900">
                Mini Chef
              </h1>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <span className="rounded-full bg-stone-200/75 px-2.5 py-1 text-xs font-medium text-stone-700">
              {user}
            </span>
            <button
              type="button"
              onClick={onSignOut}
              className="inline-flex items-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium text-stone-700 transition hover:bg-stone-50 focus:outline-none focus:ring-2 focus:ring-orange-500/30"
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Sign out</span>
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-3xl space-y-5 px-4 py-5 sm:px-6">
        <ReelImportForm
          isSubmitting={isSubmitting}
          submitError={submitError}
          onSubmit={submitReel}
          onClearError={clearSubmitError}
        />

        <ImportJobsBanner
          activeJobs={activeJobs}
          failedJobs={failedJobs}
          pollError={pollError}
          onDismissFailed={dismissFailedJob}
          onRetryPoll={retryPoll}
        />

        <section aria-label="Shared cookbook" className="space-y-4">
          <div className="flex items-center justify-between gap-3">
            <h2 className="text-base font-semibold text-stone-900">Shared Cookbook</h2>
            {items !== null ? (
              <span className="text-xs font-medium text-stone-500">
                {items.length} {items.length === 1 ? "recipe" : "recipes"}
              </span>
            ) : null}
          </div>

          <SearchBar
            value={query}
            isSearching={isSearching}
            onChange={setQuery}
            onClear={clearQuery}
          />

          {isInitialLoading ? (
            <div
              className="grid grid-cols-1 gap-4 sm:grid-cols-2"
              aria-label="Loading recipes"
            >
              {[0, 1].map((idx) => (
                <div
                  key={idx}
                  className="overflow-hidden rounded-3xl border border-stone-200/80 bg-white shadow-sm"
                >
                  <div className="aspect-[16/10] w-full animate-pulse bg-stone-200/70" />
                  <div className="space-y-2.5 p-4">
                    <div className="h-4 w-2/3 animate-pulse rounded-lg bg-stone-200/80" />
                    <div className="h-3 w-full animate-pulse rounded-lg bg-stone-100" />
                    <div className="h-3 w-1/2 animate-pulse rounded-lg bg-stone-100" />
                  </div>
                </div>
              ))}
            </div>
          ) : null}

          {itemsError ? (
            <div
              role="alert"
              className="flex flex-col items-start gap-3 rounded-3xl border border-red-200 bg-red-50 p-5 text-red-900 sm:flex-row sm:items-center sm:justify-between"
            >
              <p className="text-sm">{itemsError}</p>
              <button
                type="button"
                onClick={refreshRecipes}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-red-300 bg-white px-3 py-1.5 text-xs font-medium text-red-900 transition hover:bg-red-100 focus:outline-none focus:ring-2 focus:ring-red-400/40"
              >
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Retry</span>
              </button>
            </div>
          ) : null}

          {!isInitialLoading && !itemsError && items?.length === 0 ? (
            !isResultsCurrent ? (
              <div
                aria-live="polite"
                className="flex flex-col items-center rounded-3xl border border-dashed border-stone-200 bg-white/60 px-6 py-12 text-center text-stone-500"
              >
                <Loader2 className="h-6 w-6 animate-spin text-orange-500" aria-hidden="true" />
                <p className="mt-3 text-sm font-medium">Searching recipes...</p>
              </div>
            ) : loadedQuery ? (
              <div className="flex flex-col items-center rounded-3xl border border-dashed border-stone-300 bg-white/75 px-6 py-12 text-center">
                <SearchX className="h-8 w-8 text-stone-400" aria-hidden="true" />
                <h3 className="mt-3 text-base font-semibold text-stone-900">
                  No matching recipes
                </h3>
                <p className="mt-1 text-sm text-stone-600">
                  Nothing matched &ldquo;{loadedQuery}&rdquo;. Try another title or ingredient.
                </p>
                <button
                  type="button"
                  onClick={clearQuery}
                  className="mt-4 rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-xs font-medium text-stone-700 transition hover:bg-stone-50 focus:outline-none focus:ring-2 focus:ring-orange-500/30"
                >
                  Clear search
                </button>
              </div>
            ) : (
              <div className="flex flex-col items-center rounded-3xl border border-dashed border-stone-300 bg-white/75 px-6 py-12 text-center">
                <BookOpen className="h-8 w-8 text-orange-400" aria-hidden="true" />
                <h3 className="mt-3 text-base font-semibold text-stone-900">
                  Your cookbook is empty
                </h3>
                <p className="mt-1 max-w-xs text-sm text-stone-600">
                  Paste an Instagram Reel URL above to save your first recipe.
                </p>
              </div>
            )
          ) : null}

          {!isInitialLoading && items && items.length > 0 ? (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              {items.map((item) => (
                <RecipeCard key={item.id} item={item} />
              ))}
            </div>
          ) : null}
        </section>
      </main>
    </div>
  );
}
