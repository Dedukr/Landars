import {
  activeAxes,
  distinctValues,
  isValueAvailable,
  resolveSelection,
} from "@/lib/productOptions";
import type { ProductOption } from "@/components/product/types";

let nextId = 1;
const opt = (
  filling: string,
  storage: "frozen" | "ready",
  size = "",
  id = nextId++
): ProductOption => ({
  id,
  name: `${filling} ${size}`.trim(),
  filling,
  size,
  storage,
  storage_label: storage === "frozen" ? "Frozen" : "Ready to eat",
  price: "10.00",
});

describe("activeAxes / distinctValues", () => {
  it("shows only axes with a real choice", () => {
    const options = [opt("Beef", "frozen"), opt("Lamb", "frozen")];
    expect(activeAxes(options)).toEqual(["filling"]);
  });

  it("detects storage, filling and size together", () => {
    const options = [
      opt("Meat", "frozen", "Mini"),
      opt("Meat", "ready", "Regular"),
      opt("Cabbage", "ready", "Mini"),
    ];
    expect(activeAxes(options)).toEqual(["storage", "filling", "size"]);
  });

  it("puts ready before frozen and ignores empty values", () => {
    const options = [opt("A", "frozen"), opt("B", "ready")];
    expect(distinctValues(options, "storage")).toEqual(["ready", "frozen"]);
    expect(distinctValues([opt("", "ready")], "filling")).toEqual([]);
  });
});

describe("resolveSelection", () => {
  const beefF = opt("Beef", "frozen", "", 1);
  const beefR = opt("Beef", "ready", "", 2);
  const lambF = opt("Lamb", "frozen", "", 3);
  const chickenR = opt("Chicken", "ready", "", 4);
  const options = [beefF, beefR, lambF, chickenR];

  it("keeps the storage type when the filling changes", () => {
    expect(resolveSelection(options, beefF, "filling", "Lamb")).toBe(lambF);
  });

  it("keeps the filling when the storage changes", () => {
    expect(resolveSelection(options, beefF, "storage", "ready")).toBe(beefR);
  });

  it("falls back to the nearest combination when the exact one does not exist", () => {
    // Lamb only exists frozen: asking for Lamb while on Ready jumps to frozen Lamb.
    expect(resolveSelection(options, beefR, "filling", "Lamb")).toBe(lambF);
    // Chicken only exists ready: asking for it while frozen jumps to ready Chicken.
    expect(resolveSelection(options, beefF, "filling", "Chicken")).toBe(chickenR);
  });

  it("switching storage when the filling has no such version keeps filling priority", () => {
    // Lamb has no ready version: choosing Ready from frozen Lamb picks the nearest ready.
    const result = resolveSelection(options, lambF, "storage", "ready");
    expect(result.storage).toBe("ready");
  });

  it("returns the current option for an unknown value", () => {
    expect(resolveSelection(options, beefF, "filling", "Nope")).toBe(beefF);
  });

  it("prefers ready, then the lower id, on a tie", () => {
    const a = opt("X", "frozen", "", 10);
    const b = opt("X", "ready", "", 11);
    const c = opt("X", "ready", "", 9);
    const current = opt("Y", "frozen", "", 20);
    expect(resolveSelection([a, b, c, current], current, "filling", "X")).toBe(a); // keeps frozen
    const other = opt("Y", "ready", "", 21);
    expect(resolveSelection([b, c, other], other, "filling", "X")).toBe(c);
  });

  it("handles a size axis with sparse combinations", () => {
    const miniMeat = opt("Meat", "ready", "Mini", 31);
    const regMeat = opt("Meat", "ready", "Regular", 32);
    const miniApple = opt("Apple", "ready", "Mini", 33);
    const all = [miniMeat, regMeat, miniApple];
    expect(resolveSelection(all, regMeat, "filling", "Apple")).toBe(miniApple); // no regular apple
    expect(resolveSelection(all, miniApple, "size", "Regular")).toBe(regMeat);
  });
});

describe("isValueAvailable", () => {
  const beefF = opt("Beef", "frozen", "", 1);
  const lambF = opt("Lamb", "frozen", "", 2);
  const beefR = opt("Beef", "ready", "", 3);
  const options = [beefF, lambF, beefR];

  it("is true when the combination exists", () => {
    expect(isValueAvailable(options, beefF, "filling", "Lamb")).toBe(true);
  });

  it("is false when the value only exists with another choice", () => {
    expect(isValueAvailable(options, beefR, "filling", "Lamb")).toBe(false);
  });
});
