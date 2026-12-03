/** Page address of a product: its slug, or the numeric id for data that has none yet. */
export function productHref(product: { id: number; slug?: string | null }): string {
  return `/product/${product.slug || product.id}/`;
}
