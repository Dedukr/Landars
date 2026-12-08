import {
  buildShopCarouselCategories,
  buildShopFilterPanelCategories,
  shopFilterGroupParentId,
  type ApiCategory,
  type ApiCategoryGroup,
} from "@/lib/prepareHomeDisplayCategories";

describe("buildShopCarouselCategories", () => {
  const categories: ApiCategory[] = [
    { id: 1, name: "Meat Snacks", products_count: 5 },
    { id: 2, name: "Pork Fat", products_count: 2 },
    { id: 3, name: "Bakery", products_count: 10 },
  ];

  it("shows every category as its own tile (no group aggregation)", () => {
    const display = buildShopCarouselCategories(categories);
    expect(display).toHaveLength(3);
    expect(display.some((c) => c.isCategoryGroup)).toBe(false);
    expect(display.map((c) => c.id).sort()).toEqual([1, 2, 3]);
  });

  it("sorts categories without sales A to Z", () => {
    const display = buildShopCarouselCategories(categories);
    expect(display.map((c) => c.name)).toEqual([
      "Bakery",
      "Meat Snacks",
      "Pork Fat",
    ]);
  });

  it("keeps every child category as a tile even when a section contains it", () => {
    const groups: ApiCategoryGroup[] = [
      { id: 6, name: "Meat & BBQ", category_ids: [1, 2], products_count: 7 },
    ];
    const display = buildShopCarouselCategories(categories, groups);

    // Sections are navigation only: no tile for "Meat & BBQ", all three shelves stay.
    expect(display.some((c) => c.isCategoryGroup)).toBe(false);
    expect(display.map((c) => c.id).sort()).toEqual([1, 2, 3]);
  });
});

describe("buildShopFilterPanelCategories", () => {
  const categories = [
    { id: 1, name: "Delivery by post", parent: null },
    { id: 2, name: "Meat Snacks", parent: 1 },
    { id: 3, name: "Sausages and Barbecue", parent: null },
    { id: 4, name: "Fresh Sausages", parent: 3 },
  ];

  const groups = [
    {
      id: 1,
      name: "Post delivery",
      category_ids: [1, 2],
      category_names: ["Delivery by post", "Meat Snacks"],
    },
  ];

  it("nests group members under a virtual parent and keeps ungrouped categories", () => {
    const panel = buildShopFilterPanelCategories(categories, groups);

    expect(panel.find((c) => c.id === shopFilterGroupParentId(1))).toMatchObject({
      name: "Post delivery",
      parent: null,
    });
    expect(panel.find((c) => c.id === 2)).toMatchObject({
      parent: shopFilterGroupParentId(1),
    });
    expect(panel.find((c) => c.id === 3)).toMatchObject({
      name: "Sausages and Barbecue",
      parent: null,
    });
    expect(panel.find((c) => c.id === 4)).toMatchObject({
      parent: 3,
    });
    expect(panel.find((c) => c.id === 1)).toBeUndefined();
  });

  it("keeps a parent category when it has ungrouped children", () => {
    const panel = buildShopFilterPanelCategories(
      [
        { id: 1, name: "Delivery by post", parent: null },
        { id: 2, name: "Meat Snacks", parent: 10 },
        { id: 10, name: "Sausages and Barbecue", parent: null },
        { id: 11, name: "Fresh Sausages", parent: 10 },
      ],
      [
        {
          id: 1,
          name: "Delivery by post",
          category_ids: [2],
          category_names: ["Meat Snacks"],
        },
      ]
    );

    expect(panel.find((c) => c.id === 10)).toMatchObject({
      name: "Sausages and Barbecue",
      parent: null,
    });
    expect(panel.find((c) => c.id === 11)).toMatchObject({
      parent: 10,
    });
    expect(panel.find((c) => c.id === 2)).toMatchObject({
      parent: shopFilterGroupParentId(1),
    });
  });

  it("does not show a standalone parent when only its children are grouped", () => {
    const panel = buildShopFilterPanelCategories(
      [
        { id: 1, name: "Delivery by post", parent: null },
        { id: 2, name: "Meat Snacks", parent: 1 },
        { id: 3, name: "Pork Fat", parent: 1 },
      ],
      [
        {
          id: 1,
          name: "Delivery by post",
          category_ids: [2, 3],
          category_names: ["Meat Snacks", "Pork Fat"],
        },
      ]
    );

    expect(panel.filter((c) => c.parent == null).map((c) => c.name)).toEqual([
      "Delivery by post",
    ]);
    expect(panel.find((c) => c.id === 1)).toBeUndefined();
  });

  it("shows a category under every group it belongs to", () => {
    const flatCategories = [
      { id: 1, name: "Meat Snacks" },
      { id: 2, name: "Pork Fat" },
      { id: 3, name: "Bakery" },
    ];
    const twoGroups: ApiCategoryGroup[] = [
      { id: 1, name: "Group A", category_ids: [1] },
      { id: 2, name: "Group B", category_ids: [1, 2] },
    ];
    const panel = buildShopFilterPanelCategories(flatCategories, twoGroups);

    const cat1Rows = panel.filter((c) => c.id === 1);
    expect(cat1Rows).toHaveLength(2);
    expect(cat1Rows.map((c) => c.parent).sort()).toEqual(
      [shopFilterGroupParentId(1), shopFilterGroupParentId(2)].sort()
    );
    expect(panel.find((c) => c.id === 2)).toMatchObject({
      parent: shopFilterGroupParentId(2),
    });
    expect(panel.find((c) => c.id === 3)).toMatchObject({ parent: null });
    expect(panel.some((c) => c.id === 1 && c.parent == null)).toBe(false);
  });

  it("skips a group whose members are not in the category list", () => {
    const panel = buildShopFilterPanelCategories(
      [
        { id: 1, name: "Meat Snacks" },
        { id: 2, name: "Pork Fat" },
        { id: 3, name: "Bakery" },
      ],
      [{ id: 9, name: "Ghost group", category_ids: [999] }]
    );
    expect(panel.some((c) => c.id === shopFilterGroupParentId(9))).toBe(false);
    expect(panel).toHaveLength(3);
  });
});

describe("storage shortcut tiles", () => {
  const categories: ApiCategory[] = [
    { id: 1, name: "Varenyky", products_count: 9 },
    { id: 2, name: "Soups", products_count: 8 },
  ];
  const groups: ApiCategoryGroup[] = [
    { id: 2, name: "Frozen", category_ids: [], products_count: 57, storage_filter: "frozen" },
    { id: 5, name: "Pelmeni & Varenyky", category_ids: [1] },
  ];

  it("gives a storage group a shortcut tile that applies the storage filter", () => {
    const display = buildShopCarouselCategories(categories, groups);
    expect(display.map((c) => c.name)).toEqual(["Frozen", "Soups", "Varenyky"]);
    expect(display[0]).toMatchObject({
      id: shopFilterGroupParentId(2),
      storageFilter: "frozen",
      products_count: 57,
    });
  });

  it("leaves storage groups out of the sidebar (the storage filter covers them)", () => {
    const rows = buildShopFilterPanelCategories(categories, groups);
    expect(rows.some((r) => r.name === "Frozen")).toBe(false);
    expect(rows.some((r) => r.name === "Pelmeni & Varenyky")).toBe(true);
  });
});

describe("shortcut tiles with child categories", () => {
  const categories: ApiCategory[] = [
    { id: 1, name: "Varenyky", products_count: 9 },
    { id: 2, name: "Soups", products_count: 8 },
  ];
  const groups: ApiCategoryGroup[] = [
    { id: 5, name: "Pelmeni & Varenyky", category_ids: [1] },
    {
      id: 7,
      name: "Delivery by post",
      category_ids: [],
      products_count: 4,
      image_url: "https://cdn.test/post.jpg",
      ships_by_post: true,
    },
    { id: 2, name: "Frozen", category_ids: [], products_count: 57, storage_filter: "frozen" },
  ];

  it("leads with Delivery by post, then Frozen, then the child categories", () => {
    const display = buildShopCarouselCategories(categories, groups);
    expect(display.map((c) => c.name)).toEqual([
      "Delivery by post",
      "Frozen",
      "Soups",
      "Varenyky",
    ]);
  });

  it("marks the post tile so it links to the sent-by-post listing", () => {
    const tile = buildShopCarouselCategories(categories, groups)[0];
    expect(tile).toMatchObject({
      id: shopFilterGroupParentId(7),
      shipsByPostFilter: true,
      isCategoryGroup: true,
      categoryGroupId: 7,
      products_count: 4,
      image_url: "https://cdn.test/post.jpg",
    });
  });

  it("shows no post tile when no group is a post shortcut", () => {
    const display = buildShopCarouselCategories(categories, [groups[0], groups[2]]);
    expect(display.some((c) => c.shipsByPostFilter)).toBe(false);
  });

  it("leaves the post group out of the sidebar (the post checkbox covers it)", () => {
    const rows = buildShopFilterPanelCategories(categories, groups);
    expect(rows.some((r) => r.name === "Delivery by post")).toBe(false);
  });
});

describe("buildShopFilterPanelCategories lists every group and category", () => {
  const categories = [
    { id: 6, name: "Pelmeni & Varenyky" },
    { id: 10, name: "Bakery" },
    { id: 21, name: "Desserts" },
    { id: 30, name: "Gift boxes" },
  ];
  const groups: ApiCategoryGroup[] = [
    { id: 5, name: "Pelmeni & Varenyky", category_ids: [6] },
    { id: 7, name: "Bakery & Desserts", category_ids: [10, 21] },
    { id: 2, name: "Frozen", category_ids: [], storage_filter: "frozen" },
    { id: 8, name: "Delivery by post", category_ids: [], ships_by_post: true },
  ];

  const panel = buildShopFilterPanelCategories(categories, groups);
  const row = (id: number) => panel.find((c) => c.id === id);

  it("shows every category group as a row, but not the shortcut groups", () => {
    expect(
      panel.filter((c) => c.id < 0).map((c) => c.name)
    ).toEqual(["Bakery & Desserts", "Pelmeni & Varenyky"]);
  });

  it("keeps a group whose only category shares its name, filtering by that category", () => {
    expect(row(shopFilterGroupParentId(5))).toMatchObject({
      name: "Pelmeni & Varenyky",
      parent: null,
      group_category_ids: [6],
    });
    // No duplicate "Pelmeni & Varenyky" line nested under itself.
    expect(row(6)).toBeUndefined();
  });

  it("has no Frozen or Delivery by post row", () => {
    expect(row(shopFilterGroupParentId(2))).toBeUndefined();
    expect(row(shopFilterGroupParentId(8))).toBeUndefined();
  });

  it("lists every category somewhere: under its group, through its group row, or alone", () => {
    const reachable = new Set<number>();
    for (const r of panel) {
      if (r.id > 0) reachable.add(r.id);
      for (const id of r.group_category_ids ?? []) reachable.add(id);
    }
    expect(Array.from(reachable).sort((a, b) => a - b)).toEqual([6, 10, 21, 30]);
    expect(row(10)).toMatchObject({ parent: shopFilterGroupParentId(7) });
    expect(row(30)).toMatchObject({ parent: null });
  });
});

describe("category tile order", () => {
  it("puts the best-selling categories first, equal sales A to Z", () => {
    const display = buildShopCarouselCategories([
      { id: 1, name: "Soups", sold_quantity: 402 },
      { id: 2, name: "Pelmeni & Varenyky", sold_quantity: 6112 },
      { id: 3, name: "Sides", sold_quantity: 0 },
      { id: 4, name: "Bakery" },
      { id: 5, name: "Desserts", sold_quantity: 2958 },
    ]);
    expect(display.map((c) => c.name)).toEqual([
      "Pelmeni & Varenyky",
      "Desserts",
      "Soups",
      "Bakery",
      "Sides",
    ]);
  });
});
