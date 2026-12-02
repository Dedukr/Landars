import type { Metadata, Viewport } from "next";
import "./globals.css";
import "./season.css";
import "./occasion.css";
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

export const metadata: Metadata = {
  title: {
    default:
      "Ukrainian, Slavic, European cuisine",
    template: "%s | Landar's Food",
  },
  description:
    "Homemade semi-prepared products, ready meals, sausages and meat products, fresh bakery items, and desserts.",
  icons: {
    icon: "/landars_food_logo.svg",
  },
};

export const viewport: Viewport = {
  themeColor: "#faf4e8",
  colorScheme: "light",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="overflow-x-hidden">
      <body className="antialiased flex flex-col min-h-screen overflow-x-hidden">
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
      </body>
    </html>
  );
}
