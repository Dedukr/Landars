import { activeShelfSection, isWholeSection } from "@/lib/shopShelves";
import type { ApiCategoryGroup } from "@/lib/prepareHomeDisplayCategories";

const group = (id: number, ids: number[], extra: Partial<ApiCategoryGroup> = {}): ApiCategoryGroup => ({
  id,
  name: `Section ${id}`,
  category_ids: ids,
  ...extra,
});

describe("activeShelfSection", () => {
  const groups = [
    group(3, [25, 33, 8, 4]),
    group(5, [6]),
    group(2, [], { storage_filter: "frozen" }),
  ];

  it("returns the section when the whole section is selected", () => {
    expect(activeShelfSection(groups, [25, 33, 8, 4])?.id).toBe(3);
  });

  it("returns the section for a single shelf of it", () => {
    expect(activeShelfSection(groups, [33])?.id).toBe(3);
  });

  it("is null with no selection, for one-shelf sections and for unknown shelves", () => {
    expect(activeShelfSection(groups, [])).toBeNull();
    expect(activeShelfSection(groups, [6])).toBeNull();
    expect(activeShelfSection(groups, [999])).toBeNull();
  });

  it("is null when the selection spans several sections", () => {
    expect(activeShelfSection(groups, [25, 6])).toBeNull();
  });

  it("tells the whole section from one shelf", () => {
    expect(isWholeSection(groups[0], [4, 8, 33, 25])).toBe(true);
    expect(isWholeSection(groups[0], [33])).toBe(false);
  });
});
