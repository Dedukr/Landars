import Link from "next/link";
import "./globals.css";

/**
 * Last-resort 404 for addresses outside every root layout (a staff path that does not
 * exist, a stray file name). Storefront addresses get the localized
 * app/[locale]/not-found.tsx instead (via app/[locale]/[...rest]/page.tsx).
 */
export default function GlobalNotFound() {
  return (
    <html lang="en">
      <body className="antialiased flex min-h-screen items-center justify-center bg-[var(--background)] p-6 text-center">
        <div className="space-y-4">
          <h1 className="text-3xl font-semibold text-[var(--foreground)]">Page not found</h1>
          <p className="text-[var(--muted-foreground)]">
            The page you were looking for does not exist.
          </p>
          {/* "/" goes through the middleware, which picks the visitor's language. */}
          <Link
            href="/"
            className="inline-block rounded-lg bg-[var(--primary)] px-5 py-2.5 font-medium text-white"
          >
            Go to the shop
          </Link>
        </div>
      </body>
    </html>
  );
}
