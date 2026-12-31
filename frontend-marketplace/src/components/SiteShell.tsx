import Header from "@/components/Header";
import Footer from "@/components/Footer";
import AuthWrapper from "@/components/AuthWrapper";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { CartProvider } from "@/contexts/CartContext";
import { AuthProvider } from "@/contexts/AuthContext";
import { WishlistProvider } from "@/contexts/WishlistContext";
import { SeasonProvider } from "@/contexts/SeasonContext";
import CartMergeNotification from "@/components/CartMergeNotification";
import SeasonAtmosphere from "@/components/holiday/SeasonAtmosphere";
import OrderTypeBand from "@/components/holiday/OrderTypeBand";
import { Toaster } from "sonner";

/**
 * Providers, header and footer shared by both root layouts: the storefront
 * (app/[locale]/layout.tsx) and the English staff pages (app/(staff)/layout.tsx).
 */
export default function SiteShell({ children }: { children: React.ReactNode }) {
  return (
    <ErrorBoundary>
      <AuthProvider>
        <AuthWrapper>
          <CartProvider>
            <SeasonProvider>
              <WishlistProvider>
                <Header />
                <OrderTypeBand />
                <SeasonAtmosphere />
                <CartMergeNotification />
                <main className="flex-1">{children}</main>
                <Footer />
                <Toaster richColors position="top-right" />
              </WishlistProvider>
            </SeasonProvider>
          </CartProvider>
        </AuthWrapper>
      </AuthProvider>
    </ErrorBoundary>
  );
}
