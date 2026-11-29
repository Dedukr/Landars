"use client";

import { useCallback, useEffect, useState } from "react";
import type { ProductDetail } from "@/components/product/types";
import { HttpStatusError } from "@/lib/jsonCache";
import {
  fetchProductDetail,
  optimisticVersion,
  PRODUCT_DETAIL_REVALIDATE_MS,
  peekProductDetail,
  productDetailAge,
  seedProductDetail,
} from "@/lib/productDetailClient";

export type ProductDetailStatus = "ready" | "loading" | "not_found" | "failed";

interface DetailState {
  product: ProductDetail | null;
  status: ProductDetailStatus;
  /** The product on screen is a preview built from the card's option row; the full
   *  record is still on its way. */
  pending: boolean;
}

function sameProduct(a: ProductDetail | null, b: ProductDetail | null): boolean {
  if (a === b) return true;
  if (!a || !b) return false;
  return JSON.stringify(a) === JSON.stringify(b);
}

/**
 * The product the page shows for ``productId`` — and how it gets there.
 *
 * Moving between versions of one card (another filling, size, frozen / ready) never
 * blanks the page: the previous version stays up until the next one is known, and the
 * next one is known immediately when it was prefetched or when its option row can stand
 * in for it. Only a first load with nothing to show reports ``loading``.
 */
export function useProductDetail(
  productId: number | null,
  initial: ProductDetail | null | undefined
) {
  const [state, setState] = useState<DetailState>(() => {
    if (initial && productId !== null && initial.id === productId) {
      if (typeof window !== "undefined") seedProductDetail(initial);
      return { product: initial, status: "ready", pending: false };
    }
    return {
      product: null,
      status: productId === null ? "not_found" : "loading",
      pending: false,
    };
  });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (productId === null) {
      setState({ product: null, status: "not_found", pending: false });
      return;
    }

    const controller = new AbortController();
    const cached = peekProductDetail(productId);

    if (cached) {
      setState((prev) =>
        prev.status === "ready" && !prev.pending && sameProduct(prev.product, cached)
          ? prev
          : { product: cached, status: "ready", pending: false }
      );
      const age = productDetailAge(productId) ?? 0;
      if (age > PRODUCT_DETAIL_REVALIDATE_MS) {
        // Stale-while-revalidate: it is already on screen, refresh it quietly.
        fetchProductDetail(productId, { signal: controller.signal, force: true })
          .then((fresh) =>
            setState((prev) =>
              sameProduct(prev.product, fresh)
                ? prev
                : { product: fresh, status: "ready", pending: false }
            )
          )
          .catch(() => {});
      }
      return () => controller.abort();
    }

    setState((prev) => {
      if (prev.product?.id === productId) {
        return prev.status === "ready" ? prev : { ...prev, status: "ready" };
      }
      const option = prev.product?.options?.find((o) => o.id === productId);
      if (prev.product && option) {
        return {
          product: optimisticVersion(prev.product, option),
          status: "ready",
          pending: true,
        };
      }
      return { product: null, status: "loading", pending: false };
    });

    fetchProductDetail(productId, { signal: controller.signal })
      .then((detail) => setState({ product: detail, status: "ready", pending: false }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof HttpStatusError && err.status === 404) {
          setState({ product: null, status: "not_found", pending: false });
          return;
        }
        // Keep a preview that is already on screen; otherwise report the failure.
        setState((prev) =>
          prev.product
            ? { ...prev, pending: false }
            : { product: null, status: "failed", pending: false }
        );
      });

    return () => controller.abort();
  }, [productId, attempt]);

  const retry = useCallback(() => {
    setState({ product: null, status: "loading", pending: false });
    setAttempt((n) => n + 1);
  }, []);

  return { ...state, retry };
}
