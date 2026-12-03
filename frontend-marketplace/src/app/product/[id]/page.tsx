import { notFound, permanentRedirect } from "next/navigation";
import ProductPageClient from "./ProductPageClient";
import { fetchProductForServer } from "@/lib/serverProduct";

type ProductPageProps = {
  params: Promise<{ id: string }>;
};

/**
 * The product is fetched on the server (the same cached request ``generateMetadata``
 * makes), so the page arrives with the dish already in it instead of loading it after
 * the script boots. If that fetch fails the client component loads it itself.
 */
export default async function ProductPage({ params }: ProductPageProps) {
  const { id } = await params;
  const { product, notFound: missing } = await fetchProductForServer(id);
  // Unknown or switched-off product: answer 404 (search engines drop the URL) rather
  // than a 200 page that says "not found".
  if (missing) notFound();
  // An old link (numeric id, or the address before a rename) goes to the current address.
  if (product?.slug && product.slug !== id) permanentRedirect(`/product/${product.slug}/`);
  return <ProductPageClient key={id} routeId={id} initialProduct={product} />;
}
