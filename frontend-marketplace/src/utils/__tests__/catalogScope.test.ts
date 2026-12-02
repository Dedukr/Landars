import { scopeProductsQueryString } from "@/utils/catalogScope";

describe("scopeProductsQueryString", () => {
  it("leaves a regular order's query alone", () => {
    expect(scopeProductsQueryString("limit=4&sort=name_asc")).toBe("limit=4&sort=name_asc");
    expect(scopeProductsQueryString("limit=4", null)).toBe("limit=4");
    expect(scopeProductsQueryString("limit=4", undefined)).toBe("limit=4");
  });

  it("adds the chosen holiday event to every listing", () => {
    const params = new URLSearchParams(scopeProductsQueryString("limit=4&search=cake", 3));
    expect(params.get("holiday_event")).toBe("3");
    expect(params.get("limit")).toBe("4");
    expect(params.get("search")).toBe("cake");
  });

  it("ignores ids that cannot be events (dev preview uses -1)", () => {
    expect(scopeProductsQueryString("limit=4", -1)).toBe("limit=4");
    expect(scopeProductsQueryString("limit=4", 0)).toBe("limit=4");
    expect(scopeProductsQueryString("limit=4", Number.NaN)).toBe("limit=4");
  });
});
