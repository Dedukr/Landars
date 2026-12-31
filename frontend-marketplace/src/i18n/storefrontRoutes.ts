/**
 * Every storefront page, as its address without the language ("/shop/", "/product/[id]/").
 *
 * The middleware answers any other address under /en, /ru or /ua with the localized
 * "page not found" page and a real 404 status, so search engines drop dead links. Next
 * cannot do that by itself here: notFound() in app/[locale]/[...rest] renders the right
 * page but keeps status 200. `storefrontRoutes.test.ts` keeps this list equal to the
 * page.tsx files under app/[locale], so a new page cannot be forgotten.
 */
export const STOREFRONT_ROUTES = [
  "/",
  "/about/",
  "/auth/",
  "/cart/",
  "/checkout/",
  "/contact/",
  "/orders/",
  "/orders/[id]/",
  "/product/[id]/",
  "/profile/",
  "/reset-password/",
  "/reviews/",
  "/shop/",
  "/verify-email/",
  "/wishlist/",
] as const;

const PATTERNS = STOREFRONT_ROUTES.map(
  (route) => new RegExp(`^${route.replace(/\[[^\]/]+\]/g, "[^/]+")}$`),
);

/** True when `path` (without language, query or hash) is one of the storefront pages. */
export function isStorefrontPath(path: string): boolean {
  const withSlash = path.endsWith("/") ? path : `${path}/`;
  return PATTERNS.some((pattern) => pattern.test(withSlash));
}
