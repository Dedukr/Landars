import type { ProductOption } from "@/components/product/types";

/** The choices a card can offer. ``storage`` is Frozen / Ready to eat. */
export type OptionAxis = "storage" | "filling" | "size";

/** Preserve order when a choice cannot be kept: storage first, then filling, then size. */
const PRESERVE_ORDER: OptionAxis[] = ["storage", "filling", "size"];

export function optionValue(option: ProductOption, axis: OptionAxis): string {
  return option[axis] ?? "";
}

/** Human label for an axis value (storage uses the API's label, e.g. "Ready to eat"). */
export function optionValueLabel(
  options: ProductOption[],
  axis: OptionAxis,
  value: string
): string {
  if (axis === "storage") {
    return options.find((o) => o.storage === value)?.storage_label ?? value;
  }
  return value;
}

/** Distinct values of an axis in the order the options are listed (ready before frozen). */
export function distinctValues(options: ProductOption[], axis: OptionAxis): string[] {
  const seen: string[] = [];
  for (const option of options) {
    const value = optionValue(option, axis);
    if (value !== "" && !seen.includes(value)) seen.push(value);
  }
  return axis === "storage" ? seen.sort((a, b) => (a === "ready" ? -1 : b === "ready" ? 1 : 0)) : seen;
}

/** Axes that actually give the customer a choice (two or more distinct values). */
export function activeAxes(options: ProductOption[]): OptionAxis[] {
  return PRESERVE_ORDER.filter((axis) => distinctValues(options, axis).length > 1);
}

/** True when a product exists with ``axis = value`` and every other axis as in ``current``. */
export function isValueAvailable(
  options: ProductOption[],
  current: ProductOption,
  axis: OptionAxis,
  value: string
): boolean {
  return options.some(
    (option) =>
      optionValue(option, axis) === value &&
      PRESERVE_ORDER.every(
        (other) =>
          other === axis || optionValue(option, other) === optionValue(current, other)
      )
  );
}

/**
 * The product to show after the customer changes one choice.
 *
 * Candidates are the products with the new value. When the exact combination does not
 * exist (e.g. "Chicken" is only sold frozen), the nearest one wins: keep storage if
 * possible, then filling, then size; ties go to ready-to-eat, then the lower id.
 */
export function resolveSelection(
  options: ProductOption[],
  current: ProductOption,
  axis: OptionAxis,
  value: string
): ProductOption {
  const candidates = options.filter((option) => optionValue(option, axis) === value);
  if (candidates.length === 0) return current;

  const keep = PRESERVE_ORDER.filter((other) => other !== axis);
  const score = (option: ProductOption): number[] =>
    keep.map((other) => (optionValue(option, other) === optionValue(current, other) ? 1 : 0));

  let best = candidates[0];
  for (const option of candidates.slice(1)) {
    const a = score(option);
    const b = score(best);
    let better = false;
    for (let i = 0; i < a.length; i++) {
      if (a[i] !== b[i]) {
        better = a[i] > b[i];
        break;
      }
      if (i === a.length - 1) {
        if (option.storage !== best.storage) better = option.storage === "ready";
        else better = option.id < best.id;
      }
    }
    if (better) best = option;
  }
  return best;
}

/** Look an option up by product id; falls back to the first option. */
export function findOption(options: ProductOption[], id: number): ProductOption {
  return options.find((option) => option.id === id) ?? options[0];
}

/** "£11.00" for an option price; empty string when the price is not a number. */
export function formatOptionPrice(price: string | undefined): string {
  if (price == null || price === "") return "";
  const n = parseFloat(String(price));
  return Number.isFinite(n) ? `£${n.toFixed(2)}` : "";
}

/**
 * Price the customer pays after choosing ``value`` on ``axis`` (the product
 * ``resolveSelection`` would land on). Used to show prices next to the choices.
 */
export function valuePrice(
  options: ProductOption[],
  current: ProductOption,
  axis: OptionAxis,
  value: string
): string {
  return formatOptionPrice(resolveSelection(options, current, axis, value).price);
}

/** True when the choices on ``axis`` do not all cost the same, so showing prices helps. */
export function pricesDifferOn(
  options: ProductOption[],
  current: ProductOption,
  axis: OptionAxis
): boolean {
  const prices = new Set(
    distinctValues(options, axis).map((value) => valuePrice(options, current, axis, value))
  );
  return prices.size > 1;
}
