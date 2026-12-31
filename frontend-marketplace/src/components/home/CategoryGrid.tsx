"use client";

import React, { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { fetchCategoryGroups } from "@/lib/fetchCategoryGroups";
import ShelfSection from "@/components/home/ShelfSection";
import CategoryDisplayGrid from "@/components/categories/CategoryDisplayGrid";
import {
  buildShopCarouselCategories,
  type HomeDisplayCategory,
} from "@/lib/prepareHomeDisplayCategories";
import { fetchCategories } from "@/lib/fetchCategories";

export default function CategoryGrid() {
  const t = useTranslations("home.categories");
  const [categories, setCategories] = useState<HomeDisplayCategory[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([fetchCategories(), fetchCategoryGroups()])
      .then(([list, groups]) => {
        setCategories(buildShopCarouselCategories(list, groups));
      })
      .catch(() => setCategories([]))
      .finally(() => setLoading(false));
  }, []);

  return (
    <ShelfSection
      title={t("title")}
      subtitle={t("subtitle")}
      background="transparent"
      seeAllHref="/shop"
      seeAllLabel={t("seeAll")}
    >
      <CategoryDisplayGrid
        categories={categories}
        loading={loading}
        size="default"
        mode="link"
        ariaLabel={t("title")}
        mobileScrollbar
      />
    </ShelfSection>
  );
}
