import type { ApiCategoryGroup } from "@/lib/prepareHomeDisplayCategories";

/**
 * The section (category group) whose shelves should be offered as a second row of
 * chips: every selected category belongs to it and it has more than one shelf.
 * Sections with a single shelf (and the Frozen shortcut) never show the row.
 */
export function activeShelfSection(
  groups: ApiCategoryGroup[],
  selectedIds: readonly number[]
): ApiCategoryGroup | null {
  if (selectedIds.length === 0) return null;
  return (
    groups.find(
      (group) =>
        !group.storage_filter &&
        group.category_ids.length >= 2 &&
        selectedIds.every((id) => group.category_ids.includes(id))
    ) ?? null
  );
}

/** True when the selection is the whole section rather than one shelf. */
export function isWholeSection(
  group: ApiCategoryGroup,
  selectedIds: readonly number[]
): boolean {
  return (
    selectedIds.length === group.category_ids.length &&
    group.category_ids.every((id) => selectedIds.includes(id))
  );
}
