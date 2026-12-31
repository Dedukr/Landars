import { createNavigation } from "next-intl/navigation";
import { routing } from "./routing";

/**
 * Locale-aware drop-ins for next/link and next/navigation, for storefront code.
 *
 * `Link href="/shop"` renders /ru/shop on a Russian page; `usePathname()` returns the
 * address without its language ("/shop"), so path comparisons stay as they were.
 * Staff pages (admin panel, festival) keep using next/link and next/navigation.
 */
export const { Link, redirect, usePathname, useRouter, getPathname, permanentRedirect } =
  createNavigation(routing);
