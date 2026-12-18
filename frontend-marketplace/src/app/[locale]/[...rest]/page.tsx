import { notFound } from "next/navigation";

/**
 * Any address under /en, /ru or /ua that is not a page lands here and shows the
 * "page not found" page ([locale]/not-found.tsx) in that language, inside the shop's
 * header and footer. The middleware sets the 404 status (see i18n/storefrontRoutes.ts).
 */
export default function CatchAllNotFound() {
  notFound();
}
