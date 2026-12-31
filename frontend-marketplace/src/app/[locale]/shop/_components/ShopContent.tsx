"use client";

import React, { useEffect, useState, useCallback, useMemo, useRef } from "react";
import { useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import ProductGrid from "@/components/ProductGrid";
import CategoryDisplayGrid from "@/components/categories/CategoryDisplayGrid";
import { ShopSearchBar } from "@/components/shop/ShopSearchBar";
import {
  ShopDesktopFilterAside,
  ShopMobileFiltersTrigger,
} from "@/components/shop/ShopDesktopFilterAside";
import { ShopMobileFilterDrawer } from "@/components/shop/ShopMobileFilterDrawer";
import { ShopFilterPanelContent } from "@/components/shop/ShopFilterPanelContent";
import OfferPills from "@/components/offers/OfferPills";
import OccasionPicker from "@/components/holiday/OccasionPicker";
import { useSeason } from "@/contexts/SeasonContext";
import type { ShopCategoryRecord } from "@/components/shop/ShopFilterPanelContent";
import {
  type ShopListingFilters,
  type ShopStorageFilter,
  EMPTY_SHOP_FILTERS,
  SHOP_PRICE_MAX_UNLIMITED,
} from "@/types/shop-filters";
import {
  parseShopCategoryParams,
  parseShopShipsByPostParam,
  parseShopStorageParam,
  shopCategoryGroupIdFromParams,
  buildShopListingHref,
} from "@/lib/parseShopCategoryParams";
import { fetchCategoryGroups, peekCategoryGroups } from "@/lib/fetchCategoryGroups";
import { fetchCategories, peekCategories } from "@/lib/fetchCategories";
import { replaceShopUrl } from "@/lib/shopUrl";
import {
  selectCategoryTile,
  toggleStorageTile,
  togglePostTile,
  shopListingHrefForFilters,
  type TileSelection,
} from "@/lib/shopTileSelection";
import {
  buildShopCarouselCategories,
  buildShopFilterPanelCategories,
  type ApiCategory,
} from "@/lib/prepareHomeDisplayCategories";
import { prefetchCategoryImages } from "@/lib/shopCatalogClient";

// Typing in the search box re-renders ShopContent on every keystroke. These parts do not
// depend on the text, so they are memoized and skipped while the visitor types.
const MemoCategoryDisplayGrid = React.memo(CategoryDisplayGrid);
const MemoShopDesktopFilterAside = React.memo(ShopDesktopFilterAside);

function sameIds(a: number[], b: number[]): boolean {
  return a.length === b.length && a.every((id, i) => id === b[i]);
}

export default function ShopContent() {
  const t = useTranslations("shop");
  const searchParams = useSearchParams();
  const { occasion, cartIsPost } = useSeason();

  const initialSearchFromUrl = searchParams.get("q") ?? "";
  const urlParamsKey = searchParams.toString();

  const [filters, setFilters] = useState<ShopListingFilters>({
    ...EMPTY_SHOP_FILTERS,
    categories: parseShopCategoryParams(searchParams),
    storage: parseShopStorageParam(searchParams),
    // A "Frozen" tile link carries both its group and its storage, so the first request is
    // already filtered (the group is confirmed once the groups load, see below).
    storageTile:
      shopCategoryGroupIdFromParams(searchParams) != null &&
      parseShopStorageParam(searchParams) !== "",
    shipsByPost: parseShopShipsByPostParam(searchParams),
  });

  const [search, setSearch] = useState(initialSearchFromUrl);
  const [filterDrawerOpen, setFilterDrawerOpen] = useState(false);

  // Shelves and groups seen earlier in this tab are shown at once when the visitor
  // comes back to the shop (no skeleton row, no repeat request).
  const [categories, setCategories] = useState<ShopCategoryRecord[]>(
    () => peekCategories() ?? []
  );
  const [categoryGroups, setCategoryGroups] = useState<
    Awaited<ReturnType<typeof fetchCategoryGroups>>
  >(() => peekCategoryGroups() ?? []);
  const [categoriesLoading, setCategoriesLoading] = useState(
    () => peekCategories() === undefined || peekCategoryGroups() === undefined
  );

  const previousSearchRef = useRef(search);

  useEffect(() => {
    let cancelled = false;

    async function loadCategoryData() {
      try {
        const [categoryRecords, groups] = await Promise.all([
          fetchCategories(),
          fetchCategoryGroups(),
        ]);

        if (cancelled) return;
        setCategories(categoryRecords);
        setCategoryGroups(groups);
      } catch {
        if (!cancelled) {
          setCategories([]);
          setCategoryGroups([]);
        }
      } finally {
        if (!cancelled) setCategoriesLoading(false);
      }
    }

    void loadCategoryData();
    return () => {
      cancelled = true;
    };
  }, []);

  const displayCategories = useMemo(() => {
    const apiList: ApiCategory[] = categories.map((c) => ({
      id: c.id,
      name: c.name,
      image_url: c.image_url ?? null,
      products_count: c.products_count ?? null,
      sold_quantity: c.sold_quantity ?? null,
      top_seller_sold_quantity: c.top_seller_sold_quantity ?? null,
    }));
    return buildShopCarouselCategories(apiList, categoryGroups);
  }, [categories, categoryGroups]);

  const filterPanelCategories = useMemo(
    () => buildShopFilterPanelCategories(categories, categoryGroups),
    [categories, categoryGroups]
  );

  /** Apply category (and search) filters when arriving from home carousel or other links. */
  useEffect(() => {
    let cancelled = false;
    const params = new URLSearchParams(urlParamsKey);
    const searchFromUrl = params.get("q") ?? "";

    async function applyFromUrl() {
      let categoryIds = parseShopCategoryParams(params);
      let storage = parseShopStorageParam(params);
      let storageTile = false;

      if (!categoryIds.length) {
        const groupId = shopCategoryGroupIdFromParams(params);
        if (groupId) {
          const groups = await fetchCategoryGroups();
          const group = groups.find((g) => g.id === groupId);
          if (group?.storage_filter === "frozen" || group?.storage_filter === "ready") {
            // The "Frozen" tile (and old "Frozen products" links, ?category_group=2).
            storage = group.storage_filter;
            storageTile = true;
          } else if (group?.category_ids?.length) {
            categoryIds = [...group.category_ids];
          }
        }
      }

      if (cancelled) return;
      const shipsByPost = parseShopShipsByPostParam(params);
      // Our own URL updates (below) echo back through the search params: keep the
      // current state object when nothing differs so nothing downstream re-renders.
      setFilters((prev) =>
        sameIds(prev.categories, categoryIds) &&
        prev.storage === storage &&
        prev.storageTile === storageTile &&
        prev.shipsByPost === shipsByPost
          ? prev
          : { ...prev, categories: categoryIds, storage, storageTile, shipsByPost }
      );
      setSearch(searchFromUrl);
    }

    void applyFromUrl();
    return () => {
      cancelled = true;
    };
  }, [urlParamsKey]);

  useEffect(() => {
    if (categories.length > 0) {
      prefetchCategoryImages(categories);
    }
  }, [categories]);

  useEffect(() => {
    function handleGlobalSearch(e: CustomEvent<string>) {
      if (e.detail !== undefined) setSearch(e.detail);
    }
    function handleClearFilters() {
      setFilters(EMPTY_SHOP_FILTERS);
      setSearch("");
      replaceShopUrl("/shop/");
    }

    window.addEventListener(
      "product-search",
      handleGlobalSearch as EventListener
    );
    window.addEventListener("clear-filters", handleClearFilters as EventListener);

    return () => {
      window.removeEventListener(
        "product-search",
        handleGlobalSearch as EventListener
      );
      window.removeEventListener(
        "clear-filters",
        handleClearFilters as EventListener
      );
    };
  }, []);

  useEffect(() => {
    const prev = previousSearchRef.current;
    previousSearchRef.current = search;

    if (typeof window === "undefined") return;
    if (!search.trim()) return;
    if (search === prev) return;

    window.scrollTo({ top: 0, behavior: "smooth" });
  }, [search]);

  const hasActiveFilters =
    filters.categories.length > 0 ||
    filters.storage !== "" ||
    filters.shipsByPost ||
    filters.price[0] > 0 ||
    filters.price[1] < SHOP_PRICE_MAX_UNLIMITED ||
    filters.inStock ||
    search.length > 0;

  // The handlers read the latest search / filters through a ref so their identity never
  // changes: otherwise every keystroke would give the memoized sections a new prop.
  const urlContextRef = useRef({
    search,
    storage: filters.storage,
    storageTile: filters.storageTile,
    shipsByPost: filters.shipsByPost,
    categories: filters.categories,
  });
  useEffect(() => {
    urlContextRef.current = {
      search,
      storage: filters.storage,
      storageTile: filters.storageTile,
      shipsByPost: filters.shipsByPost,
      categories: filters.categories,
    };
  }, [search, filters.storage, filters.storageTile, filters.shipsByPost, filters.categories]);

  /**
   * Apply a tile choice and keep the address in step with it, so a reload or a shared link
   * matches the list. A storage tile is written as its group plus its storage
   * (``?category_group=2&storage=frozen``): the storage filters the very first request,
   * the group tells a reload that the tile (not the panel) set it.
   */
  const applyTiles = useCallback(
    (next: TileSelection, options: { categoryGroupId?: number } = {}) => {
      setFilters((prev) => ({ ...prev, ...next }));
      const q = urlContextRef.current.search || undefined;
      replaceShopUrl(
        buildShopListingHref({
          categoryIds: options.categoryGroupId ? undefined : next.categories,
          categoryGroupId: options.categoryGroupId,
          storage: next.storage,
          shipsByPost: next.shipsByPost,
          q,
        })
      );
    },
    []
  );

  const handleCategorySelect = useCallback(
    (categoryIds: number[], categoryGroupId?: number) => {
      // Choosing a category switches the other tiles ("Delivery by post", "Frozen") off.
      applyTiles(selectCategoryTile(urlContextRef.current, categoryIds), { categoryGroupId });
    },
    [applyTiles]
  );

  /** "Delivery by post" tile: a switch against the other tiles. */
  const handleShipsByPostSelect = useCallback(() => {
    applyTiles(togglePostTile(urlContextRef.current));
  }, [applyTiles]);

  /** "Frozen" tile: a tile like a category, carried by the storage filter. */
  const handleStorageSelect = useCallback(
    (storage: Exclude<ShopStorageFilter, "">, categoryGroupId?: number) => {
      const next = toggleStorageTile(urlContextRef.current, storage);
      applyTiles(next, { categoryGroupId: next.storageTile ? categoryGroupId : undefined });
    },
    [applyTiles]
  );

  /**
   * The filter panel changes filters directly; this setter also writes the address right
   * away, so a reload or a shared link shows the same list. It works out the next state
   * itself (from the latest filters) instead of flagging a later effect, so a change that
   * the URL does not carry (the price) cannot leave a stale flag behind.
   */
  const filtersRef = useRef(filters);
  useEffect(() => {
    filtersRef.current = filters;
  }, [filters]);
  const groupsRef = useRef(categoryGroups);
  useEffect(() => {
    groupsRef.current = categoryGroups;
  }, [categoryGroups]);
  const setPanelFilters = useCallback<React.Dispatch<React.SetStateAction<ShopListingFilters>>>(
    (update) => {
      const next = typeof update === "function" ? update(filtersRef.current) : update;
      filtersRef.current = next;
      setFilters(next);
      replaceShopUrl(
        shopListingHrefForFilters(next, urlContextRef.current.search, groupsRef.current)
      );
    },
    []
  );

  const resetAll = useCallback(() => {
    setFilters(EMPTY_SHOP_FILTERS);
    setSearch("");
    replaceShopUrl("/shop/");
  }, []);

  return (
    <div className="min-h-screen pb-16 sm:pb-10" style={{ background: "var(--background)" }}>
      <ShopMobileFilterDrawer
        open={filterDrawerOpen}
        onClose={() => setFilterDrawerOpen(false)}
      >
        <ShopFilterPanelContent
          filters={filters}
          setFilters={setPanelFilters}
          categories={filterPanelCategories}
          categoriesLoading={categoriesLoading}
        />
      </ShopMobileFilterDrawer>

      <div
        className="border-b"
        style={{ borderColor: "var(--sidebar-border)" }}
      >
        <div className="flex w-full justify-center overflow-x-auto px-2.5 py-2.5 min-[340px]:px-3 min-[380px]:px-4 md:px-6 lg:mx-auto lg:max-w-7xl lg:px-8 [scrollbar-width:none]">
          <OfferPills nowrap />
        </div>
      </div>

      <div className="px-3 sm:px-5 lg:px-10 pt-4 sm:pt-6 lg:content-offset-md">
        <div
          className="rounded-2xl border px-4 py-5 sm:px-6 sm:py-6 shadow-sm mb-8"
          style={{
            background: "var(--card-bg)",
            borderColor: "var(--sidebar-border)",
            boxShadow: "var(--card-shadow)",
          }}
        >
          {/* Order type: only rendered while Christmas / New Year ordering is open */}
          <OccasionPicker
            compact
            row
            selected={occasion}
            isPost={cartIsPost}
          />

          <div className="mb-6">
            <MemoCategoryDisplayGrid
              categories={displayCategories}
              loading={categoriesLoading}
              size="compact"
              mode="filter"
              activeCategoryIds={filters.categories}
              activeShipsByPost={filters.shipsByPost}
              onShipsByPostSelect={handleShipsByPostSelect}
              activeStorage={filters.storageTile ? filters.storage : ""}
              onStorageSelect={handleStorageSelect}
              onCategorySelect={handleCategorySelect}
              ariaLabel={t("filters.byCategory")}
            />
          </div>

          <ShopSearchBar
            search={search}
            setSearch={setSearch}
            mobileFilterSlot={
              <ShopMobileFiltersTrigger onClick={() => setFilterDrawerOpen(true)} />
            }
          />

          <div className="mt-4 flex flex-col md:flex-row md:items-start gap-8 lg:gap-10">
            <MemoShopDesktopFilterAside
              filters={filters}
              setFilters={setPanelFilters}
              categories={filterPanelCategories}
              categoriesLoading={categoriesLoading}
            />

            <div className="flex-1 min-w-0 w-full">
              {hasActiveFilters && (
                <div className="flex justify-end mb-4">
                  <button
                    type="button"
                    className="text-sm font-semibold px-3 py-2 rounded-lg border transition-opacity hover:opacity-90 outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]"
                    style={{
                      borderColor: "var(--sidebar-border)",
                      color: "var(--accent)",
                      background: "var(--sidebar-bg)",
                    }}
                    onClick={resetAll}
                  >
                    {t("resetFilters")}
                  </button>
                </div>
              )}

              <ProductGrid
                filters={filters}
                search={search}
                categoryGroups={categoryGroups}
                categoriesLoading={categoriesLoading}
              />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
