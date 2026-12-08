import { buildCombinedCategoryShopHref } from "@/constants/homeCategoryGroups";

export interface ApiCategory {
  id: number;
  name: string;
  image_url?: string | null;
  products_count?: number | null;
  /** Units sold across the category's products (paid/ready/issued orders). */
  sold_quantity?: number | null;
  /** Units sold for the featured product (top seller in category). */
  top_seller_sold_quantity?: number | null;
}

export interface HomeDisplayCategory {
  id: number;
  name: string;
  image_url?: string | null;
  products_count?: number | null;
  /** When set, links to shop with all of these category filters */
  combinedCategoryIds?: number[];
  isCombined?: boolean;
  /** Tile represents a CategoryGroup (not a single ProductCategory). */
  isCategoryGroup?: boolean;
  /** Set when ``isCategoryGroup`` — used for ``?category_group=`` shop links. */
  categoryGroupId?: number;
  /** "Delivery by post" shortcut tile: links to ``/shop/?ships_by_post=1``. */
  shipsByPostFilter?: boolean;
  /** Storage shortcut tile ("Frozen"): links to ``/shop/?category_group=<id>``. */
  storageFilter?: ProductStorage;
}

/** ``Product.storage`` values from the API. */
export type ProductStorage = "frozen" | "ready";

export function isProductStorage(value: unknown): value is ProductStorage {
  return value === "frozen" || value === "ready";
}

export interface ApiCategoryGroup {
  id: number;
  name: string;
  description?: string | null;
  image_url?: string | null;
  category_ids: number[];
  category_names?: string[];
  products_count?: number;
  /** Set on storage shortcut groups (e.g. "Frozen"); such groups have no categories. */
  storage_filter?: string;
  /** Set on the "Delivery by post" shortcut group; it has no categories either. */
  ships_by_post?: boolean;
}

/** Best-selling categories first; equal sales (e.g. new categories at 0) A→Z. */
const sortBySales = (
  a: { name: string; sold_quantity?: number | null },
  b: { name: string; sold_quantity?: number | null }
) =>
  (b.sold_quantity ?? 0) - (a.sold_quantity ?? 0) ||
  a.name.localeCompare(b.name, undefined, { sensitivity: "base" });

/** Display-only id for a CategoryGroup tile/virtual parent row in the shop UI. */
export function shopFilterGroupParentId(groupId: number): number {
  return -groupId;
}

function normalizeCategoryName(name: string): string {
  return name.trim().toLowerCase();
}

/** Category ids that are parents (in the API tree) of a grouped category. */
function ancestorIdsOfGrouped<
  T extends { id: number; parent?: number | null },
>(groupedIds: Set<number>, categoryById: Map<number, T>): Set<number> {
  const ancestors = new Set<number>();

  for (const groupedId of groupedIds) {
    let current = categoryById.get(groupedId);
    while (current?.parent != null) {
      ancestors.add(current.parent);
      current = categoryById.get(current.parent);
    }
  }

  return ancestors;
}

/** True when ``catId`` has a descendant not assigned to any category group. */
function hasUngroupedDescendantInTree<
  T extends { id: number; parent?: number | null },
>(catId: number, groupedIds: Set<number>, categories: T[]): boolean {
  for (const child of categories) {
    if (child.parent !== catId) continue;
    if (!groupedIds.has(child.id)) {
      return true;
    }
    if (hasUngroupedDescendantInTree(child.id, groupedIds, categories)) {
      return true;
    }
  }
  return false;
}

function resolveFilterParent<
  T extends { id: number; parent?: number | null },
>(
  cat: T,
  groupedIds: Set<number>,
  groupedAncestorIds: Set<number>,
  categories: T[],
  categoryById: Map<number, T>
): number | null {
  let parent = cat.parent ?? null;

  while (parent != null) {
    if (groupedIds.has(parent)) {
      const parentCat = categoryById.get(parent);
      parent = parentCat?.parent ?? null;
      continue;
    }
    if (
      groupedAncestorIds.has(parent) &&
      !hasUngroupedDescendantInTree(parent, groupedIds, categories)
    ) {
      const parentCat = categoryById.get(parent);
      parent = parentCat?.parent ?? null;
      continue;
    }
    break;
  }

  return parent;
}

/** Drop grouped members superseded by the virtual group parent or a deeper member. */
function filterGroupMembersForDisplay<
  T extends { id: number; name: string; parent?: number | null },
>(
  members: T[],
  memberIds: number[],
  groupName: string,
  categoryById: Map<number, T>
): T[] {
  const memberIdSet = new Set(memberIds);
  const groupNameNorm = normalizeCategoryName(groupName);

  return members.filter((cat) => {
    if (normalizeCategoryName(cat.name) === groupNameNorm) {
      return false;
    }

    const hasGroupedDescendant = memberIds.some((otherId) => {
      if (otherId === cat.id) return false;
      let current = categoryById.get(otherId);
      while (current?.parent != null) {
        if (current.parent === cat.id) return true;
        if (!memberIdSet.has(current.parent)) break;
        current = categoryById.get(current.parent);
      }
      return false;
    });

    return !hasGroupedDescendant;
  });
}

/**
 * Shop-by-category tiles, on the home page and at the top of the shop: the shortcut tiles
 * first ("Delivery by post", then storage tiles such as "Frozen"), then one tile per
 * category, best sellers first. A storage tile is not a category: it applies the shop's
 * storage filter, so every frozen product is on it without being filed anywhere. The other
 * tiles are the child categories themselves, not the sections they are filed under.
 */
export function buildShopCarouselCategories(
  categories: ApiCategory[],
  groups: ApiCategoryGroup[] = []
): HomeDisplayCategory[] {
  return [
    ...buildPostTiles(groups),
    ...buildStorageTiles(groups),
    ...categories.map((c) => ({ ...c })).sort(sortBySales),
  ];
}

/** One tile per storage shortcut group (``storage_filter`` set, e.g. "Frozen"). */
export function buildStorageTiles(groups: ApiCategoryGroup[]): HomeDisplayCategory[] {
  return groups.flatMap((g) => {
    const storage = g.storage_filter;
    if (!isProductStorage(storage)) return [];
    return [
      {
        id: shopFilterGroupParentId(g.id),
        name: g.name,
        image_url: g.image_url ?? null,
        products_count: g.products_count ?? null,
        isCategoryGroup: true,
        categoryGroupId: g.id,
        storageFilter: storage,
      },
    ];
  });
}

/** One tile per "sent by post" shortcut group (``ships_by_post`` set). */
export function buildPostTiles(groups: ApiCategoryGroup[]): HomeDisplayCategory[] {
  return groups
    .filter((g) => g.ships_by_post === true && !isProductStorage(g.storage_filter))
    .map((g) => ({
      id: shopFilterGroupParentId(g.id),
      name: g.name,
      image_url: g.image_url ?? null,
      products_count: g.products_count ?? null,
      isCategoryGroup: true,
      categoryGroupId: g.id,
      shipsByPostFilter: true,
    }));
}

/** Extra fields on the virtual group rows of the shop filter panel. */
export interface ShopFilterGroupRowFields {
  /** Every category of the group: ticking the group row filters by all of them. */
  group_category_ids?: number[];
}

/**
 * Shop sidebar filter: each CategoryGroup is a virtual parent (negative id) with its
 * member categories nested directly underneath. A category in multiple groups appears
 * under each of those groups. Ungrouped categories stay as roots.
 *
 * Every category group is listed, and a group whose only category shares its name
 * (e.g. "Pelmeni & Varenyky") is a single row that filters by that category.
 * Shortcut groups (Frozen, Delivery by post) are left out: the panel already has
 * the "Fresh or frozen" and "Can be sent by post" controls for them.
 */
export function buildShopFilterPanelCategories<
  T extends { id: number; name: string; parent?: number | null },
>(
  categories: T[],
  groups: ApiCategoryGroup[]
): Array<T & { parent: number | null } & ShopFilterGroupRowFields> {
  type Row = T & { parent: number | null } & ShopFilterGroupRowFields;
  const categoryById = new Map(categories.map((c) => [c.id, c]));
  const groupedIds = new Set(groups.flatMap((g) => g.category_ids ?? []));
  const groupedAncestorIds = ancestorIdsOfGrouped(groupedIds, categoryById);
  const result: Row[] = [];

  const sortedGroups = [...groups].sort((a, b) =>
    a.name.localeCompare(b.name, undefined, { sensitivity: "base" })
  );

  for (const group of sortedGroups) {
    const virtualParentId = shopFilterGroupParentId(group.id);
    if (isProductStorage(group.storage_filter) || group.ships_by_post === true) continue;

    const memberIds = (group.category_ids ?? []).filter((id) => categoryById.has(id));
    if (memberIds.length === 0) continue;

    const members = memberIds
      .map((id) => categoryById.get(id))
      .filter((c): c is T => Boolean(c));

    const displayMembers = filterGroupMembersForDisplay(
      members,
      memberIds,
      group.name,
      categoryById
    );

    // The group row stands for all its categories, including a hidden namesake.
    result.push({
      id: virtualParentId,
      name: group.name,
      parent: null,
      group_category_ids: memberIds,
    } as Row);

    for (const member of displayMembers) {
      result.push({
        ...member,
        parent: virtualParentId,
      });
    }
  }

  for (const cat of categories) {
    if (groupedIds.has(cat.id)) continue;

    if (
      groupedAncestorIds.has(cat.id) &&
      !hasUngroupedDescendantInTree(cat.id, groupedIds, categories)
    ) {
      continue;
    }

    result.push({
      ...(cat as T),
      parent: resolveFilterParent(
        cat,
        groupedIds,
        groupedAncestorIds,
        categories,
        categoryById
      ),
    });
  }

  const visibleIds = new Set(result.map((c) => c.id));
  return result.filter((cat) => {
    if (cat.parent != null) return true;
    const hasChild = result.some((c) => c.parent === cat.id);
    if (!hasChild) return true;
    return result.some((c) => c.parent === cat.id && visibleIds.has(c.id));
  });
}

export function isShopFilterGroupHeaderRow(id: number): boolean {
  return id < 0;
}

export { buildCombinedCategoryShopHref };
