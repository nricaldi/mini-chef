import { useState } from "react";
import { AlertTriangle, ExternalLink, UtensilsCrossed } from "lucide-react";
import type { ItemSummary } from "../api/client";
import { formatCount, getSafeHttpUrl } from "../utils/format";

interface RecipeCardProps {
  item: ItemSummary;
}

export function RecipeCard({ item }: RecipeCardProps) {
  const [failedThumbnailUrl, setFailedThumbnailUrl] = useState<string | null>(null);

  const safeThumbnailUrl = item.thumbnail_url ? getSafeHttpUrl(item.thumbnail_url) : null;
  const showThumbnail = safeThumbnailUrl !== null && failedThumbnailUrl !== safeThumbnailUrl;
  const safeSourceUrl = getSafeHttpUrl(item.source_url);
  const tags = item.tags ?? [];

  return (
    <article className="flex flex-col overflow-hidden rounded-3xl border border-stone-200/90 bg-white shadow-sm">
      <div className="relative aspect-[16/10] w-full overflow-hidden bg-amber-50">
        {showThumbnail ? (
          <img
            src={safeThumbnailUrl}
            alt={item.title}
            loading="lazy"
            onError={() => setFailedThumbnailUrl(safeThumbnailUrl)}
            className="h-full w-full object-cover"
          />
        ) : (
          <div
            data-testid="recipe-thumbnail-fallback"
            className="flex h-full w-full items-center justify-center bg-gradient-to-br from-amber-50 via-orange-50 to-stone-100 text-orange-400"
          >
            <UtensilsCrossed className="h-10 w-10" aria-hidden="true" />
          </div>
        )}
      </div>

      <div className="flex flex-1 flex-col p-4">
        <div className="flex items-start justify-between gap-2">
          <h2 className="text-base font-semibold leading-snug text-stone-900">
            {item.title}
          </h2>
          {item.status === "needs_review" ? (
            <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800">
              <AlertTriangle className="h-3 w-3" aria-hidden="true" />
              <span>Needs review</span>
            </span>
          ) : null}
        </div>

        {item.summary ? (
          <p className="mt-1.5 line-clamp-2 text-sm leading-relaxed text-stone-600">
            {item.summary}
          </p>
        ) : null}

        <div className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs font-medium text-stone-500">
          <span>{formatCount(item.ingredient_count, "ingredient", "ingredients")}</span>
          <span aria-hidden="true">·</span>
          <span>{formatCount(item.step_count, "step", "steps")}</span>
          <span aria-hidden="true">·</span>
          <span>Saved by {item.created_by}</span>
        </div>

        {tags.length > 0 ? (
          <ul className="mt-3 flex flex-wrap gap-1.5" aria-label="Tags">
            {tags.map((tag) => (
              <li
                key={tag}
                className="rounded-full bg-stone-100 px-2.5 py-0.5 text-xs text-stone-700"
              >
                {tag}
              </li>
            ))}
          </ul>
        ) : null}

        {safeSourceUrl ? (
          <div className="mt-auto pt-4">
            <a
              href={safeSourceUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-orange-700 transition hover:text-orange-800 hover:underline focus:outline-none focus:ring-2 focus:ring-orange-500/30"
            >
              <span>Original Reel</span>
              <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
            </a>
          </div>
        ) : null}
      </div>
    </article>
  );
}
