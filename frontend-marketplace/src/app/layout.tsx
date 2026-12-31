/**
 * The real root layouts are app/[locale]/layout.tsx (storefront, one per language) and
 * app/(staff)/layout.tsx (admin panel and festival, English). This file only exists so
 * that app/not-found.tsx has a parent; it renders nothing of its own.
 */
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return children;
}
