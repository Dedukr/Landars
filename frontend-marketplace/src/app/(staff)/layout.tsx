import type { Metadata, Viewport } from "next";
import { NextIntlClientProvider } from "next-intl";
import en from "../../../messages/en.json";
import "../globals.css";
import "../season.css";
import "../occasion.css";
import SiteShell from "@/components/SiteShell";
import { TITLE_TEMPLATE } from "@/i18n/metadata";

/**
 * Root layout of the staff pages (admin panel, festival till and menu). They stay in
 * English and outside the language routing; the shared header and footer render in
 * English here, and API calls from these pages carry no site language.
 */
export const metadata: Metadata = {
  title: {
    default: en.metadata.defaultTitle,
    template: TITLE_TEMPLATE,
  },
  description: en.metadata.description,
  icons: { icon: "/landars_food_logo.svg" },
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  themeColor: "#faf4e8",
  colorScheme: "light",
};

export default function StaffLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="overflow-x-hidden">
      <body className="antialiased flex flex-col min-h-screen overflow-x-hidden">
        <NextIntlClientProvider locale="en" messages={en} timeZone="Europe/London">
          <SiteShell>{children}</SiteShell>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
