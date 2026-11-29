"use client";

import React, { useMemo } from "react";
import type { ApiCategoryGroup } from "@/lib/prepareHomeDisplayCategories";
import { activeShelfSection, isWholeSection } from "@/lib/shopShelves";
import { cn } from "@/lib/utils";
import type { ShopCategoryRecord } from "./ShopFilterPanelContent";

interface ShopShelfRowProps {
  groups: ApiCategoryGroup[];
  categories: ShopCategoryRecord[];
  selectedIds: number[];
  /** Same signature as the tile grid: category ids, plus the group id for a whole section. */
  onSelect: (categoryIds: number[], categoryGroupId?: number) => void;
}

/**
 * Second row under the section tiles: the shelves of the chosen section.
 * "All" shows the whole section; a shelf narrows it. Renders nothing for a section
 * with a single shelf, for the Frozen shortcut, and when no section is chosen.
 */
export function ShopShelfRow({ groups, categories, selectedIds, onSelect }: ShopShelfRowProps) {
  const section = useMemo(() => activeShelfSection(groups, selectedIds), [groups, selectedIds]);
  const shelves = useMemo(() => {
    if (!section) return [];
    const byId = new Map(categories.map((c) => [c.id, c]));
    return section.category_ids
      .map((id) => byId.get(id))
      .filter((c): c is ShopCategoryRecord => Boolean(c));
  }, [section, categories]);

  if (!section || shelves.length < 2) return null;

  const whole = isWholeSection(section, selectedIds);

  const chip = (selected: boolean, label: string, count: number | null | undefined, onClick: () => void, key: string) => (
    <button
      key={key}
      type="button"
      aria-pressed={selected}
      onClick={onClick}
      className={cn(
        "shrink-0 inline-flex items-center gap-1.5 rounded-full border px-3.5 min-h-[40px] text-[13px] font-semibold",
        "transition-[background-color,color,border-color,box-shadow] duration-200",
        "outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] focus-visible:ring-offset-2",
        !selected && "hover:border-[var(--accent)]"
      )}
      style={{
        background: selected ? "var(--primary)" : "var(--card-bg)",
        color: selected ? "#fff" : "var(--foreground)",
        borderColor: selected ? "var(--primary)" : "var(--sidebar-border)",
        boxShadow: selected
          ? "inset 0 0 0 1px color-mix(in srgb, var(--accent) 60%, transparent), 0 8px 14px -10px rgba(0,0,0,.5)"
          : "none",
      }}
    >
      <span>{label}</span>
      {typeof count === "number" ? (
        <span
          className="tabular-nums text-[11px] font-semibold"
          style={{ color: selected ? "var(--accent)" : "var(--muted-foreground)" }}
        >
          {count}
        </span>
      ) : null}
    </button>
  );

  return (
    <nav
      aria-label={`${section.name} shelves`}
      className="mb-5 -mx-1 flex gap-2 overflow-x-auto px-1 pb-1 [scrollbar-width:none]"
    >
      {chip(whole, "All", null, () => onSelect(section.category_ids, section.id), "all")}
      {shelves.map((shelf) =>
        chip(
          !whole && selectedIds.length === 1 && selectedIds[0] === shelf.id,
          shelf.name,
          shelf.products_count,
          () => onSelect([shelf.id]),
          String(shelf.id)
        )
      )}
    </nav>
  );
}
