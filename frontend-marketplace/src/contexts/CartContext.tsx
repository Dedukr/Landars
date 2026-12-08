"use client";

import * as React from "react";
import {
  createContext,
  useContext,
  useState,
  useEffect,
  useCallback,
  useMemo,
  useLayoutEffect,
  useRef,
  type ReactNode,
} from "react";
import { toast } from "sonner";
import { useAuth } from "./AuthContext";
import { httpClient } from "@/utils/httpClient";
import { orderTypeErrorMessage } from "@/lib/holidayApi";
import { clearCartStorage, readCartSnapshot, writeCartSnapshot } from "@/utils/cartStorage";
import { getPersistedUserId } from "@/utils/persistedUser";

function readInitialCart(): CartItem[] {
  const userId = getPersistedUserId();
  if (!userId) return [];
  return readCartSnapshot(userId) ?? [];
}

interface CartResponse {
  items: Array<{
    id: number;
    product: number;
    product_name: string;
    product_price: string;
    quantity: string;
    total_price: string;
    added_date: string;
  }>;
  total_price: string;
  total_items: number;
}

export interface CartItem {
  productId: number;
  quantity: number;
}

interface CartContextType {
  cart: CartItem[];
  addToCart: (productId: number, quantity?: number) => void;
  removeFromCart: (productId: number) => void;
  removeItem: (productId: number) => void;
  updateQuantity: (productId: number, quantity: number) => void;
  clearCart: () => void;
  isLoading: boolean;
  /** Re-read the basket from the server (after it changed there, e.g. an order-type switch). */
  reloadCart: () => Promise<void>;
  /** Always empty — guest cart merge removed; kept for CartMergeNotification compat. */
  mergeConflicts: never[];
  lastMergeSummary: null;
}

const CartContext = createContext<CartContextType | undefined>(undefined);

export const CartProvider = ({ children }: { children: ReactNode }) => {
  // Start empty on both server and client so hydration matches, then show the saved
  // snapshot before the first paint (a layout effect runs before the browser paints).
  const [cart, setCart] = useState<CartItem[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const { user, token, loading: authLoading } = useAuth();
  const prevUserRef = useRef<typeof user | undefined>(undefined);

  useLayoutEffect(() => {
    const saved = readInitialCart();
    if (saved.length) setCart(saved);
  }, []);

  const persistCartSnapshot = useCallback(
    (items: CartItem[]) => {
      if (user?.id) {
        writeCartSnapshot(user.id, items);
      }
    },
    [user?.id]
  );

  const resetCartState = useCallback(() => {
    const userId = user?.id ?? getPersistedUserId() ?? undefined;
    setCart([]);
    clearCartStorage(userId);
  }, [user?.id]);

  const loadCartFromBackend = useCallback(async () => {
    if (!user || !token || authLoading) return;

    setIsLoading(true);
    try {
      const data = await httpClient.get<CartResponse>("/api/cart/");
      const syncedCart = data.items.map((item) => ({
        productId: item.product,
        quantity: parseFloat(item.quantity),
      }));
      setCart(syncedCart);
      persistCartSnapshot(syncedCart);
    } catch (error) {
      console.error("Failed to fetch cart:", error);
    } finally {
      setIsLoading(false);
    }
  }, [user, token, authLoading, persistCartSnapshot]);

  useEffect(() => {
    if (authLoading) return;

    if (user && token) {
      void loadCartFromBackend();
      return;
    }

    const wasAuthenticated =
      prevUserRef.current !== undefined && prevUserRef.current !== null;
    if (wasAuthenticated) {
      resetCartState();
    } else {
      setCart([]);
      clearCartStorage();
    }
  }, [user, token, authLoading, loadCartFromBackend, resetCartState]);

  useLayoutEffect(() => {
    const prev = prevUserRef.current;
    if (prev !== undefined && prev !== null && user === null) {
      resetCartState();
    }
    prevUserRef.current = user;
  }, [user, resetCartState]);

  useEffect(() => {
    const onLogout = () => resetCartState();
    window.addEventListener("user:logout", onLogout);
    window.addEventListener("auth:logout", onLogout);
    return () => {
      window.removeEventListener("user:logout", onLogout);
      window.removeEventListener("auth:logout", onLogout);
    };
  }, [resetCartState]);

  const addToCart = useCallback(
    async (productId: number, quantity: number = 1) => {
      if (!user || !token) return;

      setIsLoading(true);
      try {
        await httpClient.post("/api/cart/", {
          productId,
          quantity,
        });

        setCart((prev) => {
          const existing = prev.find((item) => item.productId === productId);
          const nextCart = existing
            ? prev.map((item) =>
                item.productId === productId
                  ? { ...item, quantity: item.quantity + quantity }
                  : item
              )
            : [...prev, { productId, quantity }];
          persistCartSnapshot(nextCart);
          return nextCart;
        });
      } catch (error) {
        // The server decides which products fit the basket's order type.
        const orderTypeMessage = orderTypeErrorMessage(error);
        if (orderTypeMessage) toast.error(orderTypeMessage);
        else console.error("Failed to add to cart:", error);
        await loadCartFromBackend();
      } finally {
        setIsLoading(false);
      }
    },
    [user, token, loadCartFromBackend, persistCartSnapshot]
  );

  const removeFromCart = useCallback(
    async (productId: number) => {
      if (!user || !token) return;

      const existing = cart.find((item) => item.productId === productId);
      if (!existing) return;

      const newQuantity = existing.quantity - 1;
      setIsLoading(true);
      try {
        let nextCart: CartItem[];
        if (newQuantity <= 0) {
          nextCart = cart.filter((item) => item.productId !== productId);
          setCart(nextCart);
          await httpClient.request("/api/cart/", {
            method: "DELETE",
            body: JSON.stringify({ productId }),
          });
        } else {
          nextCart = cart.map((item) =>
            item.productId === productId
              ? { ...item, quantity: newQuantity }
              : item
          );
          setCart(nextCart);
          await httpClient.patch("/api/cart/", {
            productId,
            quantity: newQuantity,
          });
        }
        persistCartSnapshot(nextCart);
      } catch (error) {
        console.error("Failed to remove from cart:", error);
        await loadCartFromBackend();
      } finally {
        setIsLoading(false);
      }
    },
    [user, token, cart, loadCartFromBackend, persistCartSnapshot]
  );

  const updateQuantity = useCallback(
    async (productId: number, quantity: number) => {
      if (!user || !token) return;

      const previousCart = [...cart];
      try {
        let nextCart: CartItem[];
        if (quantity <= 0) {
          nextCart = cart.filter((item) => item.productId !== productId);
        } else {
          const existing = cart.find((item) => item.productId === productId);
          nextCart = existing
            ? cart.map((item) =>
                item.productId === productId ? { ...item, quantity } : item
              )
            : [...cart, { productId, quantity }];
        }
        setCart(nextCart);

        if (quantity <= 0) {
          await httpClient.request("/api/cart/", {
            method: "DELETE",
            body: JSON.stringify({ productId }),
          });
        } else {
          await httpClient.post("/api/cart/", {
            productId,
            quantity,
            replace: true,
          });
        }
        persistCartSnapshot(nextCart);
      } catch (error) {
        const orderTypeMessage = orderTypeErrorMessage(error);
        if (orderTypeMessage) toast.error(orderTypeMessage);
        else console.error("Failed to update quantity:", error);
        setCart(previousCart);
      }
    },
    [user, token, cart, persistCartSnapshot]
  );

  const removeItem = useCallback(
    async (productId: number) => {
      if (!user || !token) return;

      setIsLoading(true);
      const previousCart = [...cart];
      try {
        const nextCart = cart.filter((item) => item.productId !== productId);
        setCart(nextCart);
        await httpClient.patch("/api/cart/", {
          productId,
          quantity: 0,
        });
        persistCartSnapshot(nextCart);
      } catch (error) {
        console.error("Failed to remove item from cart:", error);
        setCart(previousCart);
      } finally {
        setIsLoading(false);
      }
    },
    [user, token, cart, persistCartSnapshot]
  );

  const clearCart = useCallback(async () => {
    if (!user || !token) {
      resetCartState();
      return;
    }

    setIsLoading(true);
    const previousCart = [...cart];
    try {
      setCart([]);
      await httpClient.delete("/api/cart/");
      persistCartSnapshot([]);
    } catch (error) {
      const status =
        typeof error === "object" &&
        error !== null &&
        "response" in error &&
        (error as { response?: { status?: number } }).response?.status;

      if (status === 404) {
        console.warn("Cart already deleted on backend.");
        persistCartSnapshot([]);
      } else {
        console.error("Failed to clear cart:", error);
        setCart(previousCart);
      }
    } finally {
      setIsLoading(false);
    }
  }, [user, token, cart, resetCartState, persistCartSnapshot]);

  const contextValue = useMemo(
    () => ({
      cart,
      addToCart,
      removeFromCart,
      removeItem,
      updateQuantity,
      clearCart,
      isLoading,
      reloadCart: loadCartFromBackend,
      mergeConflicts: [] as never[],
      lastMergeSummary: null,
    }),
    [
      cart,
      addToCart,
      removeFromCart,
      removeItem,
      updateQuantity,
      clearCart,
      isLoading,
      loadCartFromBackend,
    ]
  );

  return React.createElement(CartContext.Provider, { value: contextValue }, children);
};

export function useCart() {
  const ctx = useContext(CartContext);
  if (!ctx) throw new Error("useCart must be used within a CartProvider");
  return ctx;
}
