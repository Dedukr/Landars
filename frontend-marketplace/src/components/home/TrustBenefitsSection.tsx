import React from "react";
import { useTranslations } from "next-intl";
import {
  Leaf,
  Truck,
  Heart,
  Smartphone,
  MessageCircle,
  Star,
} from "lucide-react";

const BENEFITS = [
  { icon: Leaf, key: "fresh" },
  { icon: Truck, key: "delivery" },
  { icon: Heart, key: "recipes" },
  { icon: Smartphone, key: "mobile" },
  { icon: MessageCircle, key: "service" },
  { icon: Star, key: "simple" },
] as const;

export default function TrustBenefitsSection() {
  const t = useTranslations("home.benefits");
  const benefits = BENEFITS.map(({ icon, key }) => ({
    icon,
    title: t(`${key}.title`),
    description: t(`${key}.description`),
  }));
  return (
    <section
      className="py-16 md:py-20"
      style={{
        background: "var(--background)",
        borderBottom: "1px solid var(--sidebar-border)",
      }}
    >
      <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8">
        {/* Header */}
        <div className="text-center mb-12">
          <p
            className="text-xs font-semibold uppercase tracking-widest mb-2"
            style={{ color: "var(--accent)" }}
          >
            {t("eyebrow")}
          </p>
          <h2
            className="text-3xl sm:text-4xl font-bold"
            style={{ color: "var(--foreground)" }}
          >
            {t("title")}
          </h2>
          <p
            className="mt-3 text-base max-w-md mx-auto"
            style={{ color: "var(--muted-foreground)" }}
          >
            {t("intro")}
          </p>
        </div>

        {/* Benefits grid */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
          {benefits.map(({ icon: Icon, title, description }) => (
            <div
              key={title}
              className="flex gap-4 p-5 rounded-2xl border transition-shadow hover:shadow-md"
              style={{
                background: "var(--card-bg)",
                borderColor: "var(--sidebar-border)",
                boxShadow: "var(--card-shadow)",
              }}
            >
              <div
                className="flex-shrink-0 w-11 h-11 rounded-xl flex items-center justify-center mt-0.5"
                style={{ background: "var(--sidebar-bg)" }}
              >
                <Icon className="w-5 h-5" style={{ color: "var(--accent)" }} />
              </div>
              <div>
                <h3
                  className="font-semibold text-sm mb-1"
                  style={{ color: "var(--foreground)" }}
                >
                  {title}
                </h3>
                <p
                  className="text-xs leading-relaxed"
                  style={{ color: "var(--muted-foreground)" }}
                >
                  {description}
                </p>
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
