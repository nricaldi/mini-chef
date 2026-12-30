import { type FormEvent, useState } from "react";
import { Link2, Loader2, Plus } from "lucide-react";

interface ReelImportFormProps {
  isSubmitting: boolean;
  submitError: string | null;
  onSubmit: (url: string) => Promise<boolean>;
  onClearError: () => void;
}

export function ReelImportForm({
  isSubmitting,
  submitError,
  onSubmit,
  onClearError,
}: ReelImportFormProps) {
  const [url, setUrl] = useState("");
  const trimmed = url.trim();

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!trimmed || isSubmitting) {
      return;
    }

    const accepted = await onSubmit(trimmed);
    if (accepted) {
      setUrl("");
    }
  }

  return (
    <section
      aria-label="Import Instagram Reel"
      className="rounded-3xl border border-stone-200/90 bg-white/95 p-4 shadow-sm sm:p-5"
    >
      <form onSubmit={handleSubmit} noValidate>
        <label
          htmlFor="reel-url"
          className="block text-sm font-semibold text-stone-900"
        >
          Paste an Instagram Reel URL
        </label>
        <div className="mt-2.5 flex flex-col gap-2.5 sm:flex-row">
          <div className="relative flex-1">
            <Link2
              className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-stone-400"
              aria-hidden="true"
            />
            <input
              id="reel-url"
              name="reel-url"
              type="text"
              inputMode="url"
              value={url}
              onChange={(event) => {
                setUrl(event.target.value);
                if (submitError) {
                  onClearError();
                }
              }}
              placeholder="https://www.instagram.com/reel/..."
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              disabled={isSubmitting}
              className="w-full rounded-2xl border border-stone-300 bg-stone-50/70 py-3 pl-10 pr-3.5 text-base text-stone-900 placeholder:text-stone-400 focus:border-orange-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-orange-500/20 disabled:opacity-60"
            />
          </div>
          <button
            type="submit"
            disabled={!trimmed || isSubmitting}
            className="inline-flex shrink-0 items-center justify-center gap-2 rounded-2xl bg-orange-600 px-5 py-3 text-base font-medium text-white shadow-sm transition hover:bg-orange-700 focus:outline-none focus:ring-2 focus:ring-orange-500/40 disabled:cursor-not-allowed disabled:bg-stone-300 disabled:text-stone-500 sm:text-sm"
          >
            {isSubmitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                <span>Importing...</span>
              </>
            ) : (
              <>
                <Plus className="h-4 w-4" aria-hidden="true" />
                <span>Import Reel</span>
              </>
            )}
          </button>
        </div>

        {submitError ? (
          <p
            role="alert"
            className="mt-3 rounded-2xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-800"
          >
            {submitError}
          </p>
        ) : null}
      </form>
    </section>
  );
}
