import { notFound } from "next/navigation";
import { setRequestLocale } from "next-intl/server";
import ProductPageClient from "./ProductPageClient";
import { fetchProductForServer } from "@/lib/serverProduct";
import { permanentRedirect } from "@/i18n/navigation";
import type { Locale } from "@/i18n/locales";

type ProductPageProps = {
  params: Promise<{ id: string; locale: Locale }>;
};

/**
 * The product is fetched on the server (the same cached request ``generateMetadata``
 * makes), so the page arrives with the dish already in it instead of loading it after
 * the script boots. If that fetch fails the client component loads it itself.
 */
export default async function ProductPage({ params }: ProductPageProps) {
  const { id, locale } = await params;
  setRequestLocale(locale);
  const { product, notFound: missing } = await fetchProductForServer(id, locale);
  // Unknown or switched-off product: answer 404 (search engines drop the URL) rather
  // than a 200 page that says "not found".
  if (missing) notFound();
  // An old link (numeric id, or the address before a rename) goes to the current address.
  if (product?.slug && product.slug !== id) {
    permanentRedirect({ href: `/product/${product.slug}/`, locale });
  }
  return <ProductPageClient key={id} routeId={id} initialProduct={product} />;
}
