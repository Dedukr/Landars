import createMiddleware from "next-intl/middleware";
import { NextResponse, type NextRequest } from "next/server";
import { routing } from "./i18n/routing";
import { localeFromPathname, stripLocalePrefix } from "./i18n/locales";
import { isStorefrontPath } from "./i18n/storefrontRoutes";

/**
 * Puts every storefront address under its language (/en, /ru, /ua) and remembers an
 * explicit choice in the NEXT_LOCALE cookie. See src/i18n/routing.ts for the rules.
 */
const handleI18nRouting = createMiddleware(routing);

export default function middleware(request: NextRequest) {
  // Ukrainian lives under /ua (the country code people expect), but "/uk/..." is the
  // language code someone may type: send it to the same page under /ua.
  const typed = request.nextUrl.pathname.match(/^\/uk(\/.*)?$/);
  if (typed) {
    const url = request.nextUrl.clone();
    url.pathname = `/ua${typed[1] ?? "/"}`;
    return NextResponse.redirect(url, 308);
  }

  const response = handleI18nRouting(request);
  // Language redirects ("/" -> "/en/", browser language, cookie) go out as they are.
  if (response.status >= 300 && response.status < 400) return response;

  const { pathname } = request.nextUrl;
  if (!localeFromPathname(pathname) || isStorefrontPath(stripLocalePrefix(pathname))) {
    return response;
  }

  // An address under a language that is not a page: render it as usual (the catch-all
  // shows the "page not found" page in that language) but answer with status 404.
  // Keep next-intl's own rewrite (/ua/... is served by /uk/...) and its cookie.
  const target = response.headers.get("x-middleware-rewrite") ?? request.url;
  const notFound = NextResponse.rewrite(new URL(target, request.url), { status: 404 });
  for (const cookie of response.cookies.getAll()) notFound.cookies.set(cookie);
  return notFound;
}

export const config = {
  // Everything except: Django (/api, /pay, /admin), staff pages that stay English
  // (/admin-panel, /festival, /festival-menu), Next internals and files (anything with a dot).
  matcher: [
    "/((?!(?:api|pay|admin|admin-panel|festival|festival-menu)(?:/|$)|_next|_vercel|.*\\..*).*)",
  ],
};
