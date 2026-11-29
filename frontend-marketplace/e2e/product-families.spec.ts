import { expect, test, type Page } from "@playwright/test";

/**
 * One card per dish with a filling / frozen-ready picker. The API is mocked so the
 * spec is deterministic and needs no backend.
 */

const option = (
  id: number,
  filling: string,
  storage: "frozen" | "ready",
  price: string
) => ({
  id,
  name: `Dumplings stuffed with ${filling}`,
  filling,
  size: "",
  storage,
  storage_label: storage === "frozen" ? "Frozen" : "Ready to eat",
  price,
  description: `${filling} dumplings`,
  primary_image: null,
  promo_group: "",
  ships_by_post: false,
});

const options = [
  option(7, "Chicken", "frozen", "11.00"),
  option(51, "Lamb", "frozen", "13.00"),
  option(259, "Beef", "frozen", "12.00"),
  option(300, "Beef", "ready", "16.00"),
];

const family = {
  id: 1,
  name: "Pelmeni (Dumplings)",
  filling_label: "Filling",
  size_label: "Size",
  fallback_image: null,
};

const listRow = (o: (typeof options)[number]) => ({
  id: o.id,
  name: o.name,
  description: o.description,
  price: o.price,
  categories: ["Pelmeni (Dumplings)"],
  primary_image: null,
  images: [],
  sold_quantity: 10,
  sold_orders_count: 5,
  promo_group: "",
  promo: null,
  storage: o.storage,
  storage_label: o.storage_label,
  ships_by_post: false,
  filling: o.filling,
  size: "",
  family,
  options,
});

async function mockCatalog(page: Page) {
  await page.route("**/api/products/?**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        results: [listRow(options[1])],
        count: 1,
        next: null,
        previous: null,
      }),
    });
  });
  await page.route("**/api/categories/**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: "[]" })
  );
  await page.route("**/api/category-groups/**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: "[]" })
  );
}

test.describe("@product-families shop card", () => {
  test("shows one card with the family title and switches filling and storage", async ({ page }) => {
    await mockCatalog(page);
    await page.goto("/shop/", { waitUntil: "domcontentloaded" });

    await expect(page.getByRole("heading", { name: "Pelmeni (Dumplings)" })).toBeVisible();
    await expect(page.getByText("£13.00")).toBeVisible();

    const filling = page.getByRole("radiogroup", { name: "Filling" });
    await expect(filling.getByRole("radio", { name: "Lamb" })).toHaveAttribute("aria-checked", "true");

    await filling.getByRole("radio", { name: "Chicken" }).click();
    await expect(page.getByText("£11.00")).toBeVisible();

    await filling.getByRole("radio", { name: "Beef" }).click();
    await expect(page.getByText("£12.00")).toBeVisible();

    await page.getByRole("radio", { name: "Ready to eat" }).click();
    await expect(page.getByText("£16.00")).toBeVisible();
    await expect(filling.getByRole("radio", { name: "Beef" })).toHaveAttribute("aria-checked", "true");
  });

  test("a filling that exists only frozen jumps to the nearest combination", async ({ page }) => {
    await mockCatalog(page);
    await page.goto("/shop/", { waitUntil: "domcontentloaded" });

    const filling = page.getByRole("radiogroup", { name: "Filling" });
    await filling.getByRole("radio", { name: "Beef" }).click();
    await page.getByRole("radio", { name: "Ready to eat" }).click();
    await expect(page.getByText("£16.00")).toBeVisible();

    // Lamb is sold frozen only: choosing it while on Ready switches to Frozen Lamb.
    await filling.getByRole("radio", { name: "Lamb" }).click();
    await expect(page.getByText("£13.00")).toBeVisible();
    await expect(page.getByRole("radio", { name: "Frozen" })).toHaveAttribute("aria-checked", "true");
  });

  test("the card link opens the selected version's page", async ({ page }) => {
    await mockCatalog(page);
    await page.goto("/shop/", { waitUntil: "domcontentloaded" });
    await page.getByRole("radiogroup", { name: "Filling" }).getByRole("radio", { name: "Chicken" }).click();
    await expect(page.getByRole("link", { name: "View details" })).toHaveAttribute("href", "/product/7/");
  });

  test("no horizontal overflow on a phone", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await mockCatalog(page);
    await page.goto("/shop/", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("heading", { name: "Pelmeni (Dumplings)" })).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 1
    );
    expect(overflow).toBe(false);
  });
});
