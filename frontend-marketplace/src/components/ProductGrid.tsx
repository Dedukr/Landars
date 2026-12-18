import React, {
  useEffect,
  useState,
  useCallback,
  useMemo,
  useRef,
} from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/contexts/AuthContext";
import { useCart } from "@/contexts/CartContext";
import { useSeason } from "@/contexts/SeasonContext";
import { useWishlist } from "@/contexts/WishlistContext";
import SignInPopup, { type SignInPopupVariant } from "./SignInPopup";
import { Button } from "@/components/ui/Button";
import { useInView } from "react-intersection-observer";
import type { ShopListingFilters } from "@/types/shop-filters";
import type { ApiCategoryGroup } from "@/lib/prepareHomeDisplayCategories";
import ShopProductTile from "@/components/shop/ShopProductTile";
import { ShopProductCardSkeleton } from "@/components/shop/ShopProductCardSkeleton";
import { ShopEmptyState, ShopErrorState } from "@/components/shop/ShopListingStates";
import {
  SHOP_CATEGORY_SORT,
  SHOP_INITIAL_SORT,
} from "@/components/shop/shop-sort-options";
import {
  buildShopProductsQueryString,
  fetchShopProductsPage,
  peekShopProductsPage,
  prefetchShopProductImages,
  prefetchShopProductsPage,
  shopCategoryFilterIsEmpty,
  SHOP_PAGE_SIZE,
  type ShopCatalogProduct,
  type ShopProductsPage,
  type ShopProductsQuery,
} from "@/lib/shopCatalogClient";
import { shouldSkipPrefetch, whenIdle } from "@/lib/jsonCache";

export type ShopListingMeta = {
  loading: boolean;
  error: boolean;
  totalCount: number;
  loadedCount: number;
  displayedCount: number;
  hasMoreRemote: boolean;
};

interface ProductGridProps {
  filters: ShopListingFilters;
  search?: string;
  categoryGroups?: ApiCategoryGroup[];
  categoriesLoading?: boolean;
  onListingMeta?: (meta: ShopListingMeta) => void;
}

const SKELETON_COUNT = 8;
const SEARCH_DEBOUNCE_MS = 300;

const ProductGrid: React.FC<ProductGridProps> = ({
  filters,
  search,
  categoryGroups = [],
  categoriesLoading = false,
  onListingMeta,
}) => {
  const sort =
    filters.categories.length > 0 ? SHOP_CATEGORY_SORT : SHOP_INITIAL_SORT;

  const [products, setProducts] = useState<ShopCatalogProduct[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  // True while the first page of the *current* query is on its way. The previous
  // query's cards stay on screen (dimmed) until it lands, so changing a filter swaps
  // only the cards that differ instead of blanking the whole listing.
  const [refreshing, setRefreshing] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const t = useTranslations("shop.grid");
  /** Internal failure code (not shown); the UI shows its own error state. */
  const [listError, setListError] = useState<string | null>(null);
  const [debouncedSearch, setDebouncedSearch] = useState(search ?? "");

  const fetchGenerationRef = useRef(0);
  const productsLengthRef = useRef(0);
  const listingAbortRef = useRef<AbortController | null>(null);
  const paginationAbortRef = useRef<AbortController | null>(null);

  const invalidateListingFetch = useCallback(() => {
    fetchGenerationRef.current += 1;
    listingAbortRef.current?.abort();
    listingAbortRef.current = null;
    paginationAbortRef.current?.abort();
    paginationAbortRef.current = null;
    setLoadingMore(false);
    return fetchGenerationRef.current;
  }, []);

  const { user } = useAuth();
  const { occasion } = useSeason();
  const occasionId = occasion?.id ?? null;
  const { cart, addToCart, removeFromCart } = useCart();
  const { wishlist, addToWishlist, removeFromWishlist } = useWishlist();
  const [signInPopupVariant, setSignInPopupVariant] =
    useState<SignInPopupVariant | null>(null);

  // The basket and wishlist are read once here and handed to the tiles as shared lookups;
  // each tile compares only its own product ids (see ``ShopProductTile``), so a change
  // re-renders the tile it concerns instead of the whole listing. The action wrappers
  // are stable and always call the latest context functions.
  const quantityById = useMemo(
    () => new Map(cart.map((item) => [item.productId, item.quantity] as const)),
    [cart]
  );
  const wishlistIds = useMemo(() => new Set(wishlist), [wishlist]);
  const actionsRef = useRef({ addToCart, removeFromCart, addToWishlist, removeFromWishlist });
  useEffect(() => {
    actionsRef.current = { addToCart, removeFromCart, addToWishlist, removeFromWishlist };
  }, [addToCart, removeFromCart, addToWishlist, removeFromWishlist]);
  const stableAddToCart = useCallback(
    (id: number, quantity?: number) => actionsRef.current.addToCart(id, quantity),
    []
  );
  const stableRemoveFromCart = useCallback(
    (id: number) => actionsRef.current.removeFromCart(id),
    []
  );
  const stableAddToWishlist = useCallback(
    (id: number) => actionsRef.current.addToWishlist(id),
    []
  );
  const stableRemoveFromWishlist = useCallback(
    (id: number) => actionsRef.current.removeFromWishlist(id),
    []
  );

  const handleRequireSignIn = useCallback((variant: SignInPopupVariant) => {
    setSignInPopupVariant(variant);
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(
      () => setDebouncedSearch(search ?? ""),
      SEARCH_DEBOUNCE_MS
    );
    return () => window.clearTimeout(timer);
  }, [search]);

  const categoryFilterPending =
    filters.categories.length > 0 && categoriesLoading;

  const emptyCategoryFilter = useMemo(
    () => shopCategoryFilterIsEmpty(filters, categoryGroups),
    [filters, categoryGroups]
  );

  const firstPageQuery = useMemo<ShopProductsQuery>(
    () => ({
      filters,
      sort,
      search: debouncedSearch,
      limit: SHOP_PAGE_SIZE,
      offset: 0,
      categoryGroups,
      occasionId,
    }),
    [filters, sort, debouncedSearch, categoryGroups, occasionId]
  );

  // What the API is actually asked for. Two filter states that resolve to the same
  // request (for instance the category groups arriving after a ?category_group= link
  // was already resolved) must not trigger a second fetch, so the effect below keys on
  // this string rather than on the filter objects.
  const queryKey = useMemo(
    () => buildShopProductsQueryString(firstPageQuery),
    [firstPageQuery]
  );

  const queryRef = useRef(firstPageQuery);
  useEffect(() => {
    queryRef.current = firstPageQuery;
  }, [firstPageQuery]);

  useEffect(() => {
    productsLengthRef.current = products.length;
  }, [products.length]);

  const showFirstPage = useCallback((page: ShopProductsPage) => {
    setTotalCount(page.count);
    setProducts(page.results);
    setListError(null);
    setRefreshing(false);
    prefetchShopProductImages(page.results);
  }, []);

  const clearListing = useCallback(() => {
    setProducts([]);
    setTotalCount(0);
    setListError(null);
    setRefreshing(false);
  }, []);

  const loadFirstPage = useCallback(
    async (query: ShopProductsQuery, generation: number, signal: AbortSignal) => {
      try {
        const page = await fetchShopProductsPage(query, signal);
        if (generation !== fetchGenerationRef.current) return;
        showFirstPage(page);
      } catch (err) {
        if (err instanceof Error && err.name === "AbortError") return;
        if (generation !== fetchGenerationRef.current) return;
        console.error("Error loading shop products:", err);
        setListError("load_failed");
        setProducts([]);
        setTotalCount(0);
        setRefreshing(false);
      }
    },
    [showFirstPage]
  );

  useEffect(() => {
    if (categoryFilterPending) return;

    const generation = invalidateListingFetch();

    if (emptyCategoryFilter) {
      clearListing();
      return;
    }

    const query = queryRef.current;

    // Seen a moment ago (or prefetched): swap in the same frame, no loading state.
    const cachedPage = peekShopProductsPage(query);
    if (cachedPage) {
      showFirstPage(cachedPage);
      return;
    }

    const controller = new AbortController();
    listingAbortRef.current = controller;
    setRefreshing(true);
    setListError(null);
    void loadFirstPage(query, generation, controller.signal);

    return () => {
      controller.abort();
      if (listingAbortRef.current === controller) {
        listingAbortRef.current = null;
      }
    };
  }, [
    queryKey,
    categoryFilterPending,
    emptyCategoryFilter,
    invalidateListingFetch,
    clearListing,
    showFirstPage,
    loadFirstPage,
  ]);

  const loadMorePage = useCallback(
    async (offset: number, generation: number, signal: AbortSignal) => {
      const page = await fetchShopProductsPage(
        { ...queryRef.current, offset },
        signal
      );
      if (generation !== fetchGenerationRef.current) return;
      setTotalCount(page.count);
      setProducts((prev) => [...prev, ...page.results]);
    },
    []
  );

  const hasMoreRemote = products.length < totalCount;

  const loadMore = useCallback(async () => {
    if (refreshing || loadingMore || !hasMoreRemote || emptyCategoryFilter) {
      return;
    }

    const generation = fetchGenerationRef.current;
    const offset = productsLengthRef.current;

    paginationAbortRef.current?.abort();
    const controller = new AbortController();
    paginationAbortRef.current = controller;

    setLoadingMore(true);
    try {
      await loadMorePage(offset, generation, controller.signal);
    } catch (err) {
      if (err instanceof Error && err.name === "AbortError") return;
      if (generation !== fetchGenerationRef.current) return;
      console.error("Error loading more products:", err);
    } finally {
      if (paginationAbortRef.current === controller) {
        paginationAbortRef.current = null;
      }
      if (generation === fetchGenerationRef.current) {
        setLoadingMore(false);
      }
    }
  }, [refreshing, loadingMore, hasMoreRemote, emptyCategoryFilter, loadMorePage]);

  const { ref: loadMoreRef, inView } = useInView({
    threshold: 0.1,
    rootMargin: "400px",
    triggerOnce: false,
  });

  useEffect(() => {
    if (inView && hasMoreRemote && !refreshing && !loadingMore) {
      void loadMore();
    }
  }, [inView, hasMoreRemote, refreshing, loadingMore, loadMore]);

  // The next page is fetched while the visitor is still reading the first one, so
  // scrolling to the end of the grid finds it already in the cache.
  useEffect(() => {
    if (!hasMoreRemote || refreshing || loadingMore || shouldSkipPrefetch()) return;
    return whenIdle(() =>
      prefetchShopProductsPage({ ...queryRef.current, offset: productsLengthRef.current })
    );
  }, [hasMoreRemote, refreshing, loadingMore, products.length]);

  const retry = useCallback(() => {
    const generation = invalidateListingFetch();

    if (emptyCategoryFilter) {
      clearListing();
      return;
    }

    const controller = new AbortController();
    listingAbortRef.current = controller;
    setRefreshing(true);
    setListError(null);
    void loadFirstPage(queryRef.current, generation, controller.signal);
  }, [emptyCategoryFilter, clearListing, loadFirstPage, invalidateListingFetch]);

  const isBlockingLoad = refreshing || categoryFilterPending;
  // Cards of the previous query stay up (dimmed) while the new first page loads.
  const showSkeleton = isBlockingLoad && products.length === 0;
  const isUpdating = isBlockingLoad && products.length > 0;
  const showBlockingError = Boolean(listError && !isBlockingLoad);
  const showEmpty = !isBlockingLoad && !showBlockingError && totalCount === 0;

  const showingFrom = products.length ? 1 : 0;
  const showingTo = products.length;

  useEffect(() => {
    onListingMeta?.({
      loading: isBlockingLoad,
      error: Boolean(listError && !isBlockingLoad),
      totalCount,
      loadedCount: products.length,
      displayedCount: products.length,
      hasMoreRemote,
    });
  }, [
    onListingMeta,
    isBlockingLoad,
    listError,
    totalCount,
    products.length,
    hasMoreRemote,
  ]);

  function handleClearFiltersViaEvent() {
    if (typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent("clear-filters"));
    }
  }

  return (
    <section aria-label={t("label")} aria-busy={isBlockingLoad}>
      <div className="mb-6 flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between text-sm tabular-nums">
        <p style={{ color: "var(--muted-foreground)" }} role="status" aria-live="polite">
          {isBlockingLoad ? (
            <span className="inline-flex items-center gap-2">
              <span
                className="inline-block size-4 rounded-full animate-spin border-2 shrink-0"
                style={{
                  borderColor: "var(--sidebar-border)",
                  borderTopColor: "var(--accent)",
                }}
                aria-hidden
              />
              {isUpdating ? t("updating") : t("loading")}
            </span>
          ) : showBlockingError ? (
            <span style={{ color: "var(--destructive)" }}>{t("error")}</span>
          ) : totalCount === 0 ? (
            <span>{t("none")}</span>
          ) : (
            <span>
              {t.rich(hasMoreRemote ? "showingMore" : "showing", {
                from: String(showingFrom),
                to: String(showingTo),
                total: String(totalCount),
                b: (chunks) => (
                  <span style={{ fontWeight: 700, color: "var(--foreground)" }}>{chunks}</span>
                ),
              })}
            </span>
          )}
        </p>
      </div>

      {showBlockingError && (
        <div className="mb-10">
          <ShopErrorState onRetry={retry} />
        </div>
      )}

      {showEmpty && (
        <div className="mb-10">
          <ShopEmptyState onResetFilters={handleClearFiltersViaEvent} />
        </div>
      )}

      {!showBlockingError && (
        <div
          className={[
            "grid grid-cols-2 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3 sm:gap-6 transition-opacity duration-200",
            isUpdating ? "opacity-50" : "opacity-100",
          ].join(" ")}
        >
          {showSkeleton
            ? Array.from({ length: SKELETON_COUNT }).map((_, i) => (
                <ShopProductCardSkeleton key={i} />
              ))
            : products.map((product) => (
                <ShopProductTile
                  key={product.id}
                  product={product}
                  user={user}
                  onRequireSignIn={handleRequireSignIn}
                  quantityById={quantityById}
                  wishlistIds={wishlistIds}
                  addToCart={stableAddToCart}
                  removeFromCart={stableRemoveFromCart}
                  addToWishlist={stableAddToWishlist}
                  removeFromWishlist={stableRemoveFromWishlist}
                />
              ))}
        </div>
      )}

      {hasMoreRemote && !showBlockingError && !isBlockingLoad && (
        <div className="flex justify-center py-8">
          <Button
            variant="outline"
            onClick={() => void loadMore()}
            disabled={loadingMore}
            className="px-8 py-3"
          >
            {loadingMore ? t("loadingShort") : t("showMore")}
          </Button>
        </div>
      )}

      {hasMoreRemote && !showBlockingError && !isBlockingLoad && (
        <div ref={loadMoreRef} className="flex justify-center py-4">
          <div className="text-sm" style={{ color: "var(--muted-foreground)" }}>
            {loadingMore ? t("loadingMore") : t("scrollMore")}
          </div>
        </div>
      )}

      {!hasMoreRemote && products.length > 0 && !showBlockingError && !isBlockingLoad && (
        <div className="flex justify-center py-8">
          <div className="text-sm" style={{ color: "var(--muted-foreground)" }}>
            {t("end")}
          </div>
        </div>
      )}

      <SignInPopup
        isOpen={signInPopupVariant !== null}
        variant={signInPopupVariant ?? "wishlist"}
        onClose={() => setSignInPopupVariant(null)}
      />
    </section>
  );
};

export default ProductGrid;
