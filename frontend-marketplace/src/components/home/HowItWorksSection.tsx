import React from "react";
import { useTranslations } from "next-intl";
import { Search, ShoppingCart, ClipboardList } from "lucide-react";

const STEPS = [
  { step: "01", icon: Search, key: "browse" },
  { step: "02", icon: ShoppingCart, key: "basket" },
  { step: "03", icon: ClipboardList, key: "order" },
] as const;

export default function HowItWorksSection() {
  const t = useTranslations("home.howItWorks");
  const steps = STEPS.map(({ step, icon, key }) => ({
    step,
    icon,
    title: t(`${key}.title`),
    description: t(`${key}.description`),
  }));
  return (
    <section
      id="how-it-works"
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

        {/* Steps */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6 md:gap-8 relative">
          {/* Connector line on desktop */}
          <div
            className="hidden md:block absolute top-10 left-[16.5%] right-[16.5%] h-px"
            style={{ background: "var(--sidebar-border)" }}
          />

          {steps.map(({ step, icon: Icon, title, description }, index) => (
            <div
              key={step}
              className="relative flex flex-col items-center text-center p-6 rounded-2xl border transition-shadow hover:shadow-md"
              style={{
                background: "var(--card-bg)",
                borderColor: "var(--sidebar-border)",
                boxShadow: "var(--card-shadow)",
              }}
            >
              {/* Step icon with number */}
              <div className="relative mb-5">
                <div
                  className="w-16 h-16 rounded-2xl flex items-center justify-center"
                  style={{ background: "var(--sidebar-bg)" }}
                >
                  <Icon className="w-7 h-7" style={{ color: "var(--accent)" }} />
                </div>
                <span
                  className="absolute -top-2 -right-2 w-6 h-6 rounded-full text-[10px] font-extrabold flex items-center justify-center text-white"
                  style={{ background: "var(--accent)" }}
                >
                  {index + 1}
                </span>
              </div>

              <h3
                className="text-lg font-semibold mb-2"
                style={{ color: "var(--foreground)" }}
              >
                {title}
              </h3>
              <p
                className="text-sm leading-relaxed"
                style={{ color: "var(--muted-foreground)" }}
              >
                {description}
              </p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
