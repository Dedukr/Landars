import ProductNotFoundState from "@/components/product/ProductNotFoundState";

/** Shown (with a real 404 status) when the API says the product does not exist. */
export default function ProductNotFound() {
  return <ProductNotFoundState />;
}
