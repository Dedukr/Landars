import fs from "fs";
import path from "path";
import { STOREFRONT_ROUTES, isStorefrontPath } from "../storefrontRoutes";

const APP_LOCALE_DIR = path.join(__dirname, "../../app/[locale]");

/** "/orders/[id]/" for app/[locale]/orders/[id]/page.tsx; route groups "(x)" do not count. */
function pageRoutes(dir: string, prefix = "/"): string[] {
  const routes: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.isFile() && entry.name === "page.tsx") routes.push(prefix);
    if (!entry.isDirectory() || entry.name === "__tests__" || entry.name.startsWith("_")) continue;
    if (entry.name.startsWith("[...")) continue; // the catch-all is the 404 page itself
    const segment = /^\(.*\)$/.test(entry.name) ? "" : `${entry.name}/`;
    routes.push(...pageRoutes(path.join(dir, entry.name), `${prefix}${segment}`));
  }
  return routes;
}

describe("storefront routes", () => {
  it("lists exactly the pages under app/[locale] (add new pages to STOREFRONT_ROUTES)", () => {
    expect([...STOREFRONT_ROUTES].sort()).toEqual(pageRoutes(APP_LOCALE_DIR).sort());
  });

  it("recognises pages with or without the trailing slash", () => {
    for (const p of ["/", "/shop/", "/shop", "/orders/", "/orders/42/", "/product/beef-pelmeni/"]) {
      expect(isStorefrontPath(p)).toBe(true);
    }
  });

  it("rejects everything else", () => {
    for (const p of ["/nope/", "/shop/extra/", "/product/", "/product/a/b/", "/orders/1/2/", "/about-us/"]) {
      expect(isStorefrontPath(p)).toBe(false);
    }
  });
});
