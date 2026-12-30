import { Loader2, Search, X } from "lucide-react";

interface SearchBarProps {
  value: string;
  isSearching: boolean;
  onChange: (value: string) => void;
  onClear: () => void;
}

export function SearchBar({ value, isSearching, onChange, onClear }: SearchBarProps) {
  return (
    <div className="relative">
      <Search
        className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-stone-400"
        aria-hidden="true"
      />
      <input
        type="search"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        aria-label="Search recipes"
        placeholder="Search recipes or ingredients..."
        className="w-full rounded-2xl border border-stone-300 bg-white/95 py-2.5 pl-10 pr-20 text-base text-stone-900 placeholder:text-stone-400 shadow-xs focus:border-orange-500 focus:outline-none focus:ring-2 focus:ring-orange-500/20 sm:text-sm [&::-webkit-search-cancel-button]:hidden"
      />
      <div className="absolute right-2 top-1/2 flex -translate-y-1/2 items-center gap-1">
        {isSearching ? (
          <Loader2
            className="h-4 w-4 animate-spin text-stone-400"
            aria-label="Searching"
          />
        ) : null}
        {value.length > 0 ? (
          <button
            type="button"
            onClick={onClear}
            aria-label="Clear search"
            className="rounded-xl p-1.5 text-stone-500 transition hover:bg-stone-100 hover:text-stone-800 focus:outline-none focus:ring-2 focus:ring-orange-500/30"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        ) : null}
      </div>
    </div>
  );
}
