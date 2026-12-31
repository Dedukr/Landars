"use client";

import React from "react";
import { useTranslations } from "next-intl";
import { usePathname } from "@/i18n/navigation";
import { useAuth } from "@/contexts/AuthContext";
import { getAuthUrl } from "@/utils/authHelpers";
import NotAuthenticatedState from "@/components/NotAuthenticatedState";
import OrdersSignedIn from "./OrdersSignedIn";

export default function OrdersPage() {
  const pathname = usePathname();
  const { user } = useAuth();
  const t = useTranslations("orders.page");

  if (!user) {
    return (
      <NotAuthenticatedState
        title={t("signInTitle")}
        description={t("signInText")}
        signInHref={getAuthUrl({ next: pathname })}
        showShopLink
      />
    );
  }

  return <OrdersSignedIn />;
}
