import { localeFromPathname, stripLocalePrefix } from "../locales";

describe("localeFromPathname", () => {
  it("reads the language from the first segment (Ukrainian is /ua)", () => {
    expect(localeFromPathname("/en/shop")).toBe("en");
    expect(localeFromPathname("/ru")).toBe("ru");
    expect(localeFromPathname("/ua/product/x")).toBe("uk");
  });

  it("is null for staff pages and look-alikes", () => {
    expect(localeFromPathname("/admin-panel")).toBeNull();
    expect(localeFromPathname("/uk/shop")).toBeNull();
    expect(localeFromPathname("/russia")).toBeNull();
    expect(localeFromPathname(null)).toBeNull();
  });
});

describe("stripLocalePrefix", () => {
  it("removes the prefix and keeps query and hash", () => {
    expect(stripLocalePrefix("/ru/orders/5")).toBe("/orders/5");
    expect(stripLocalePrefix("/ua")).toBe("/");
    expect(stripLocalePrefix("/en?next=1")).toBe("/?next=1");
    expect(stripLocalePrefix("/ru/shop/?category=3#top")).toBe("/shop/?category=3#top");
  });

  it("leaves other paths unchanged", () => {
    expect(stripLocalePrefix("/orders")).toBe("/orders");
    expect(stripLocalePrefix("/rus/x")).toBe("/rus/x");
    expect(stripLocalePrefix("/")).toBe("/");
  });
});
