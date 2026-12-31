"use client";

import React, { useState, useEffect, useMemo } from "react";
import { useTranslations } from "next-intl";
import { useLocaleTag } from "@/i18n/useLocaleTag";
import {
  type ShopListingFilters,
  type ShopStorageFilter,
  SHOP_PRICE_MAX_UNLIMITED,
} from "@/types/shop-filters";
import { Button } from "@/components/ui/Button";
import {
  isShopFilterGroupHeaderRow,
  type ShopFilterGroupRowFields,
} from "@/lib/prepareHomeDisplayCategories";

export interface ShopCategoryRecord extends ShopFilterGroupRowFields {
  id: number;
  name: string;
  parent?: number | null;
  image_url?: string | null;
  products_count?: number | null;
  /** Units sold across the category's products; orders the category tiles. */
  sold_quantity?: number | null;
  top_seller_sold_quantity?: number | null;
}

const STORAGE_OPTIONS: Array<{
  value: ShopStorageFilter;
  labelKey: "storageAll" | "storageFrozen" | "storageFresh";
}> = [
  { value: "", labelKey: "storageAll" },
  { value: "frozen", labelKey: "storageFrozen" },
  { value: "ready", labelKey: "storageFresh" },
];

interface ShopFilterPanelContentProps {
  filters: ShopListingFilters;
  setFilters: React.Dispatch<React.SetStateAction<ShopListingFilters>>;
  categories: ShopCategoryRecord[];
  categoriesLoading: boolean;
}

export function ShopFilterPanelContent({
  filters,
  setFilters,
  categories,
  categoriesLoading,
}: ShopFilterPanelContentProps) {
  const t = useTranslations("shop.filters");
  const localeTag = useLocaleTag();
  const [collapseCategory, setCollapseCategory] = useState(true);
  const [collapseStorage, setCollapseStorage] = useState(true);
  const [collapsePrice, setCollapsePrice] = useState(true);
  const [minStr, setMinStr] = useState(
    filters.price[0] > 0 ? String(filters.price[0]) : ""
  );
  const [maxStr, setMaxStr] = useState(
    filters.price[1] < SHOP_PRICE_MAX_UNLIMITED ? String(filters.price[1]) : ""
  );

  useEffect(() => {
    setMinStr(filters.price[0] > 0 ? String(filters.price[0]) : "");
    setMaxStr(
      filters.price[1] < SHOP_PRICE_MAX_UNLIMITED ? String(filters.price[1]) : ""
    );
  }, [filters.price]);

  const membersByParentId = useMemo(() => {
    const map: Record<number, ShopCategoryRecord[]> = {};
    for (const cat of categories) {
      if (cat.parent == null) continue;
      const parentId = cat.parent;
      if (!map[parentId]) map[parentId] = [];
      map[parentId].push(cat);
    }
    for (const parentId of Object.keys(map)) {
      map[Number(parentId)].sort((a, b) => a.name.localeCompare(b.name, localeTag));
    }
    return map;
  }, [categories, localeTag]);

  const rootCategories = useMemo(
    () =>
      categories
        .filter((cat) => cat.parent == null)
        .sort((a, b) => {
          const aGroup = isShopFilterGroupHeaderRow(a.id);
          const bGroup = isShopFilterGroupHeaderRow(b.id);
          if (aGroup !== bGroup) return aGroup ? -1 : 1;
          return a.name.localeCompare(b.name, localeTag);
        }),
    [categories, localeTag]
  );

  /** Category ids a row stands for: a group's categories, a parent's children. */
  function getChildIds(cat: ShopCategoryRecord): number[] {
    const ids = new Set(cat.group_category_ids ?? []);
    for (const child of membersByParentId[cat.id] ?? []) ids.add(child.id);
    return Array.from(ids);
  }

  function isRowChecked(cat: ShopCategoryRecord): boolean {
    const childIds = getChildIds(cat);
    if (childIds.length > 0) {
      return childIds.every((id) => filters.categories.includes(id));
    }
    return filters.categories.includes(cat.id);
  }

  function handleCategoryTreeChange(cat: ShopCategoryRecord, isChecked: boolean) {
    const childIds = getChildIds(cat);
    let newCategories = [...filters.categories];

    if (childIds.length > 0) {
      if (isChecked) {
        newCategories = newCategories.filter((id) => !childIds.includes(id));
      } else {
        newCategories = Array.from(new Set([...newCategories, ...childIds]));
      }
    } else {
      if (isChecked) {
        newCategories = newCategories.filter((id) => id !== cat.id);
      } else {
        newCategories = Array.from(new Set([...newCategories, cat.id]));
      }
    }
    setFilters((prev) => ({ ...prev, categories: newCategories }));
  }

  function renderCategoryCheckbox(cat: ShopCategoryRecord, options?: { nested?: boolean }) {
    const isChecked = isRowChecked(cat);
    const isGroup = isShopFilterGroupHeaderRow(cat.id);
    return (
      <label
        className={`flex items-start gap-2.5 cursor-pointer py-1.5 text-sm ${
          options?.nested ? "pl-1" : ""
        }`}
      >
        <input
          type="checkbox"
          className="mt-1 rounded shrink-0"
          style={{ accentColor: "var(--primary)" }}
          checked={isChecked}
          onChange={() => handleCategoryTreeChange(cat, isChecked)}
          aria-labelledby={`cat-label-${cat.parent ?? "root"}-${cat.id}`}
        />
        <span
          id={`cat-label-${cat.parent ?? "root"}-${cat.id}`}
          className={isGroup ? "font-semibold" : undefined}
        >
          {cat.name}
        </span>
      </label>
    );
  }

  function renderNestedMembers(parentId: number, depth = 0): React.ReactNode {
    const members = membersByParentId[parentId] ?? [];
    if (members.length === 0) return null;

    return (
      <div
        className="mt-0.5 mb-2 space-y-0.5 border-l-2 pl-3"
        style={{
          marginLeft: depth > 0 ? 12 : 8,
          borderColor: "var(--sidebar-border)",
        }}
      >
        {members.map((cat) => {
          const subMembers = membersByParentId[cat.id];
          return (
            <div key={`${parentId}-${cat.id}`}>
              {renderCategoryCheckbox(cat, { nested: true })}
              {subMembers && subMembers.length > 0
                ? renderNestedMembers(cat.id, depth + 1)
                : null}
            </div>
          );
        })}
      </div>
    );
  }

  function applyPrice() {
    const minParsed = parseFloat(minStr);
    const maxParsed = parseFloat(maxStr);

    const minFinal =
      Number.isFinite(minParsed) && minParsed >= 0 ? minParsed : 0;

    let maxFinal = SHOP_PRICE_MAX_UNLIMITED;
    if (maxStr.trim() !== "") {
      if (!Number.isFinite(maxParsed) || maxParsed <= 0) {
        return;
      }
      maxFinal = maxParsed;
    }

    if (
      maxFinal !== SHOP_PRICE_MAX_UNLIMITED &&
      maxFinal <= minFinal
    ) {
      return;
    }

    setFilters((prev) => ({
      ...prev,
      price: [minFinal, maxFinal],
    }));
  }

  function clearPriceFilter() {
    setMinStr("");
    setMaxStr("");
    setFilters((prev) => ({
      ...prev,
      price: [0, SHOP_PRICE_MAX_UNLIMITED],
    }));
  }

  const priceFiltered =
    filters.price[0] > 0 || filters.price[1] < SHOP_PRICE_MAX_UNLIMITED;

  return (
    <div className="space-y-6">
      <div>
        <button
          type="button"
          className="w-full flex justify-between items-center font-semibold text-sm mb-2 py-1 rounded-lg hover:opacity-90 outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]"
          style={{ color: "var(--foreground)" }}
          onClick={() => setCollapseStorage((v) => !v)}
          aria-expanded={collapseStorage}
        >
          {t("storageTitle")}
          <span className="text-xs font-normal opacity-70">
            {collapseStorage ? t("hide") : t("show")}
          </span>
        </button>
        {collapseStorage && (
          <fieldset className="flex flex-col gap-0.5 pl-1 py-1">
            <legend className="sr-only">{t("storageTitle")}</legend>
            {STORAGE_OPTIONS.map((option) => (
              <label
                key={option.value || "all"}
                className="flex items-center gap-2.5 cursor-pointer py-1.5 text-sm"
              >
                <input
                  type="radio"
                  name="shop-storage"
                  className="shrink-0"
                  style={{ accentColor: "var(--primary)" }}
                  checked={filters.storage === option.value}
                  onChange={() =>
                    setFilters((prev) => ({ ...prev, storage: option.value, storageTile: false }))
                  }
                />
                <span>{t(option.labelKey)}</span>
              </label>
            ))}
            <label className="flex items-center gap-2.5 cursor-pointer py-1.5 mt-1 text-sm">
              <input
                type="checkbox"
                className="rounded shrink-0"
                style={{ accentColor: "var(--primary)" }}
                checked={filters.shipsByPost}
                onChange={(e) =>
                  setFilters((prev) => ({ ...prev, shipsByPost: e.target.checked }))
                }
              />
              <span>{t("byPost")}</span>
            </label>
          </fieldset>
        )}
      </div>

      <div className="h-px" style={{ background: "var(--sidebar-border)" }} role="presentation" />

      <div>
        <button
          type="button"
          className="w-full flex justify-between items-center font-semibold text-sm mb-2 py-1 rounded-lg hover:opacity-90 outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]"
          style={{ color: "var(--foreground)" }}
          onClick={() => setCollapseCategory((v) => !v)}
          aria-expanded={collapseCategory}
        >
          {t("categoriesTitle")}
          <span className="text-xs font-normal opacity-70">
            {collapseCategory ? t("hide") : t("show")}
          </span>
        </button>
        {collapseCategory && (
          <div className="flex flex-col gap-0.5 pl-1 rounded-lg py-2">
            {categoriesLoading ? (
              <p className="text-sm animate-pulse" style={{ color: "var(--muted-foreground)" }}>
                {t("categoriesLoading")}
              </p>
            ) : categories.length === 0 ? (
              <p className="text-sm" style={{ color: "var(--muted-foreground)" }}>
                {t("categoriesEmpty")}
              </p>
            ) : (
              rootCategories.map((cat) => {
                const members = membersByParentId[cat.id];
                return (
                  <div key={cat.id} className="block w-full">
                    {renderCategoryCheckbox(cat)}
                    {members && members.length > 0 ? renderNestedMembers(cat.id) : null}
                  </div>
                );
              })
            )}
          </div>
        )}
      </div>

      <div className="h-px" style={{ background: "var(--sidebar-border)" }} role="presentation" />

      <div>
        <button
          type="button"
          className="w-full flex justify-between items-center font-semibold text-sm mb-3 py-1 rounded-lg hover:opacity-90 outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]"
          style={{ color: "var(--foreground)" }}
          onClick={() => setCollapsePrice((v) => !v)}
          aria-expanded={collapsePrice}
        >
          {t("priceTitle")}
          <span className="text-xs font-normal opacity-70">
            {collapsePrice ? t("hide") : t("show")}
          </span>
        </button>
        {collapsePrice && (
          <div className="space-y-3">
            <p className="text-xs leading-relaxed" style={{ color: "var(--muted-foreground)" }}>
              {t("priceHint")}
            </p>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="shop-price-min" className="text-xs font-medium block mb-1" style={{ color: "var(--muted-foreground)" }}>
                  {t("priceMin")}
                </label>
                <input
                  id="shop-price-min"
                  type="number"
                  inputMode="decimal"
                  min={0}
                  step={0.01}
                  placeholder="0"
                  value={minStr}
                  onChange={(e) => setMinStr(e.target.value)}
                  className="w-full rounded-lg px-3 py-2.5 text-sm outline-none focus:ring-2 focus:ring-[var(--ring)]"
                  style={{
                    border: "1px solid var(--sidebar-border)",
                    background: "var(--background)",
                    color: "var(--foreground)",
                  }}
                />
              </div>
              <div>
                <label htmlFor="shop-price-max" className="text-xs font-medium block mb-1" style={{ color: "var(--muted-foreground)" }}>
                  {t("priceMax")}
                </label>
                <input
                  id="shop-price-max"
                  type="number"
                  inputMode="decimal"
                  min={0}
                  step={0.01}
                  placeholder={t("priceAny")}
                  value={maxStr}
                  onChange={(e) => setMaxStr(e.target.value)}
                  className="w-full rounded-lg px-3 py-2.5 text-sm outline-none focus:ring-2 focus:ring-[var(--ring)]"
                  style={{
                    border: "1px solid var(--sidebar-border)",
                    background: "var(--background)",
                    color: "var(--foreground)",
                  }}
                />
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button type="button" size="sm" variant="primary" onClick={applyPrice}>
                {t("applyPrice")}
              </Button>
              {priceFiltered && (
                <Button type="button" size="sm" variant="outline" onClick={clearPriceFilter}>
                  {t("clearPrice")}
                </Button>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
