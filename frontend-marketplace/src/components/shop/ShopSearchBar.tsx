"use client";

import React, { useState, useRef, useId, useCallback, useEffect } from "react";
import { useTranslations } from "next-intl";
import { Search, X } from "lucide-react";
import { scopeProductsQueryString } from "@/utils/catalogScope";
import { useSeason } from "@/contexts/SeasonContext";
import { cn } from "@/lib/utils";
import { fetchJsonCached } from "@/lib/jsonCache";

interface ProductSearchResponse {
  results: Array<{ id: number; name: string; family?: { name: string } | null }>;
}

const SUGGESTION_DEBOUNCE_MS = 180;

interface ShopSearchBarProps {
  search: string;
  setSearch: (v: string) => void;
  mobileFilterSlot?: React.ReactNode;
  children?: React.ReactNode;
  className?: string;
}

export function ShopSearchBar({
  search,
  setSearch,
  mobileFilterSlot,
  children,
  className,
}: ShopSearchBarProps) {
  const t = useTranslations("shop.search");
  const listboxId = useId();
  const { occasion } = useSeason();
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [showSuggestions, setShowSuggestions] = useState(false);
  const [activeSuggestionIndex, setActiveSuggestionIndex] = useState(-1);
  const suggestionPickRef = useRef(false);
  const fetchSeqRef = useRef(0);
  const suggestionTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const cancelPendingSuggestions = useCallback(() => {
    if (suggestionTimerRef.current) clearTimeout(suggestionTimerRef.current);
    suggestionTimerRef.current = null;
    fetchSeqRef.current += 1;
  }, []);

  useEffect(() => cancelPendingSuggestions, [cancelPendingSuggestions]);

  const closeSuggestions = useCallback(() => {
    setShowSuggestions(false);
    setActiveSuggestionIndex(-1);
  }, []);

  const applySuggestionAndSearch = useCallback(
    (s: string) => {
      cancelPendingSuggestions();
      setSearch(s);
      setSuggestions([]);
      closeSuggestions();
      if (typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("product-search", { detail: s }));
      }
    },
    [setSearch, closeSuggestions, cancelPendingSuggestions]
  );

  function handleSearchChange(e: React.ChangeEvent<HTMLInputElement>) {
    const value = e.target.value;
    setSearch(value);
    cancelPendingSuggestions();
    const seq = fetchSeqRef.current;

    const isMobileViewport =
      typeof window !== "undefined" &&
      window.matchMedia("(max-width: 767px)").matches;

    if (isMobileViewport || value.length <= 1) {
      setSuggestions([]);
      closeSuggestions();
      return;
    }

    // One request per pause in typing, not per keystroke; answers already seen (typing
    // and deleting back and forth) come from the shared cache.
    suggestionTimerRef.current = setTimeout(async () => {
      const qs = scopeProductsQueryString(
        new URLSearchParams({
          search: value,
          sort: "name_asc",
          limit: "8",
          offset: "0",
          collapse_variants: "1",
        }).toString(),
        occasion?.id
      );
      try {
        const data = await fetchJsonCached<ProductSearchResponse | ProductSearchResponse["results"]>(
          `/api/products/?${qs}`
        );
        if (seq !== fetchSeqRef.current) return;
        const results = Array.isArray(data) ? data : data.results ?? [];
        // A card is named after its dish ("Pelmeni"), not after whichever filling is listed.
        const names = [...new Set(results.map((p) => p.family?.name ?? p.name))];
        setSuggestions(names);
        setShowSuggestions(true);
        setActiveSuggestionIndex(names.length ? 0 : -1);
      } catch {
        /* suggestions are a convenience: stay silent on failure */
      }
    }, SUGGESTION_DEBOUNCE_MS);
  }

  function handleComboboxBlur(e: React.FocusEvent<HTMLDivElement>) {
    if (suggestionPickRef.current) {
      suggestionPickRef.current = false;
      return;
    }
    const next = e.relatedTarget as Node | null;
    if (next && e.currentTarget.contains(next)) return;
    closeSuggestions();
  }

  function handleInputKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    const open = showSuggestions && suggestions.length > 0;

    if (e.key === "ArrowDown") {
      if (suggestions.length > 0) {
        e.preventDefault();
        setShowSuggestions(true);
        setActiveSuggestionIndex((i) => {
          if (!open) return 0;
          return Math.min(i < 0 ? 0 : i + 1, suggestions.length - 1);
        });
      }
      return;
    }

    if (e.key === "ArrowUp") {
      if (open && suggestions.length > 0) {
        e.preventDefault();
        setActiveSuggestionIndex((i) => {
          const cur = i < 0 ? 0 : i;
          return Math.max(cur - 1, 0);
        });
      }
      return;
    }

    if (e.key === "Escape") {
      if (open) {
        e.preventDefault();
        closeSuggestions();
      }
      return;
    }

    if (e.key === "Enter") {
      if (
        open &&
        activeSuggestionIndex >= 0 &&
        activeSuggestionIndex < suggestions.length
      ) {
        e.preventDefault();
        applySuggestionAndSearch(suggestions[activeSuggestionIndex]);
      }
    }
  }

  const expanded = Boolean(showSuggestions && suggestions.length > 0);

  return (
    <div className={cn("flex flex-col gap-4", className)}>
      <div className="md:hidden flex items-stretch gap-2">
        <div
          className="relative flex-1 min-w-0 rounded-full border p-1 shadow-2xl backdrop-blur-xl"
          style={{
            borderColor: "color-mix(in srgb, var(--accent) 30%, var(--sidebar-border))",
            background:
              "linear-gradient(165deg, color-mix(in srgb, var(--card-bg) 86%, white 14%) 0%, color-mix(in srgb, var(--card-bg) 90%, transparent) 100%)",
            boxShadow:
              "0 10px 30px color-mix(in srgb, var(--accent) 20%, transparent), inset 0 1px 0 color-mix(in srgb, white 55%, transparent)",
          }}
        >
          <div className="relative" onBlur={handleComboboxBlur}>
            <label htmlFor="shop-search-input-mobile" className="sr-only">
              {t("label")}
            </label>
            <Search
              className="pointer-events-none absolute left-4 top-1/2 -translate-y-1/2 h-4 w-4"
              style={{ color: "var(--muted-foreground)" }}
              aria-hidden
            />
            <input
              id="shop-search-input-mobile"
              type="search"
              role="combobox"
              aria-autocomplete="list"
              aria-expanded={expanded}
              aria-controls={expanded ? listboxId : undefined}
              aria-activedescendant={
                expanded && activeSuggestionIndex >= 0
                  ? `shop-search-opt-${activeSuggestionIndex}`
                  : undefined
              }
              autoComplete="off"
              value={search}
              onChange={handleSearchChange}
              placeholder={t("placeholderShort")}
              className="w-full rounded-full py-3 pr-12 pl-11 text-[16px] outline-none transition-[box-shadow] focus:ring-2 focus:ring-[var(--ring)]"
              style={{
                border: "1px solid color-mix(in srgb, var(--accent) 18%, var(--sidebar-border))",
                background: "color-mix(in srgb, var(--card-bg) 92%, transparent)",
                color: "var(--foreground)",
                WebkitTextSizeAdjust: "100%",
              }}
              onFocus={() => suggestions.length > 0 && setShowSuggestions(true)}
              onKeyDown={handleInputKeyDown}
            />
            {search.length > 0 && (
              <button
                type="button"
                aria-label={t("clear")}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1.5 rounded-full transition-opacity hover:opacity-80 outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]"
                style={{ color: "var(--muted-foreground)" }}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => {
                  setSearch("");
                  setSuggestions([]);
                  closeSuggestions();
                }}
              >
                <X className="h-4 w-4" aria-hidden />
              </button>
            )}
            {expanded && (
              <ul
                id={listboxId}
                role="listbox"
                aria-label={t("suggestions")}
                className="absolute z-[70] bottom-[calc(100%+0.45rem)] max-h-60 w-full overflow-y-auto rounded-2xl border py-1 shadow-xl"
                style={{
                  background: "var(--card-bg)",
                  borderColor: "var(--sidebar-border)",
                  boxShadow: "var(--card-shadow)",
                }}
              >
                {suggestions.slice(0, 8).map((s, i) => {
                  const highlighted = activeSuggestionIndex === i;
                  return (
                    <li key={`${s}-${i}`} role="presentation">
                      <div
                        id={`shop-search-opt-${i}`}
                        role="option"
                        tabIndex={-1}
                        aria-selected={highlighted}
                        className="w-full text-left px-4 py-2.5 text-sm cursor-pointer hover:opacity-90"
                        style={{
                          color: "var(--foreground)",
                          ...(highlighted
                            ? {
                                background: "var(--sidebar-bg)",
                                outline: "2px solid var(--ring)",
                                outlineOffset: -2,
                              }
                            : {}),
                        }}
                        onMouseEnter={() => setActiveSuggestionIndex(i)}
                        onMouseDown={(e) => {
                          e.preventDefault();
                          suggestionPickRef.current = true;
                          applySuggestionAndSearch(s);
                        }}
                      >
                        {s}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </div>
        {mobileFilterSlot}
      </div>

      <div className="hidden md:flex flex-col sm:flex-row gap-3 sm:items-center sm:gap-4">
        <div
          className="relative flex-1 w-full min-w-0"
          onBlur={handleComboboxBlur}
        >
          <label htmlFor="shop-search-input-desktop" className="sr-only">
            {t("label")}
          </label>
          <Search
            className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4"
            style={{ color: "var(--muted-foreground)" }}
            aria-hidden
          />
          <input
            id="shop-search-input-desktop"
            type="search"
            role="combobox"
            aria-autocomplete="list"
            aria-expanded={expanded}
            aria-controls={expanded ? listboxId : undefined}
            aria-activedescendant={
              expanded && activeSuggestionIndex >= 0
                ? `shop-search-opt-${activeSuggestionIndex}`
                : undefined
            }
            autoComplete="off"
            value={search}
            onChange={handleSearchChange}
            placeholder={t("placeholder")}
            className="w-full rounded-xl py-3 pr-12 pl-11 text-sm outline-none transition-[box-shadow] focus:ring-2 focus:ring-[var(--ring)]"
            style={{
              border: "1px solid var(--sidebar-border)",
              background: "var(--card-bg)",
              color: "var(--foreground)",
            }}
            onFocus={() => suggestions.length > 0 && setShowSuggestions(true)}
            onKeyDown={handleInputKeyDown}
          />
          {search.length > 0 && (
            <button
              type="button"
              aria-label={t("clear")}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1.5 rounded-lg transition-opacity hover:opacity-80 outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]"
              style={{ color: "var(--muted-foreground)" }}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => {
                setSearch("");
                setSuggestions([]);
                closeSuggestions();
              }}
            >
              <X className="h-4 w-4" aria-hidden />
            </button>
          )}
          {expanded && (
            <ul
              id={listboxId}
              role="listbox"
              aria-label={t("suggestions")}
              className="absolute z-[60] mt-1 max-h-60 w-full overflow-y-auto rounded-xl border py-1 shadow-lg"
              style={{
                background: "var(--card-bg)",
                borderColor: "var(--sidebar-border)",
                boxShadow: "var(--card-shadow)",
              }}
            >
              {suggestions.slice(0, 8).map((s, i) => {
                const highlighted = activeSuggestionIndex === i;
                return (
                  <li key={`${s}-${i}`} role="presentation">
                    <div
                      id={`shop-search-opt-${i}`}
                      role="option"
                      tabIndex={-1}
                      aria-selected={highlighted}
                      className="w-full text-left px-4 py-2.5 text-sm cursor-pointer hover:opacity-90"
                      style={{
                        color: "var(--foreground)",
                        ...(highlighted
                          ? {
                              background: "var(--sidebar-bg)",
                              outline: "2px solid var(--ring)",
                              outlineOffset: -2,
                            }
                          : {}),
                      }}
                      onMouseEnter={() => setActiveSuggestionIndex(i)}
                      onMouseDown={(e) => {
                        e.preventDefault();
                        suggestionPickRef.current = true;
                        applySuggestionAndSearch(s);
                      }}
                    >
                      {s}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </div>
      {children}
    </div>
  );
}
