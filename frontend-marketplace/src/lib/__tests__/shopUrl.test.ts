import { replaceShopUrl } from "@/lib/shopUrl";

describe("replaceShopUrl", () => {
  afterEach(() => jest.restoreAllMocks());

  it("rewrites the address with history.replaceState (no router navigation)", () => {
    const spy = jest.spyOn(window.history, "replaceState");
    replaceShopUrl("/shop/?category=5");
    expect(spy).toHaveBeenCalledWith(null, "", "/shop/?category=5");
    expect(window.location.pathname + window.location.search).toBe("/shop/?category=5");
  });

  it("does nothing when the address is already right", () => {
    window.history.replaceState(null, "", "/shop/?q=soup");
    const spy = jest.spyOn(window.history, "replaceState");
    replaceShopUrl("/shop/?q=soup");
    expect(spy).not.toHaveBeenCalled();
  });
});
