/** Customer order list item shape from GET `/api/orders/`. */

import type { HolidayEvent } from "@/lib/holidayApi";

export interface OrderListItem {
  id: number;
  product: number;
  product_name: string;
  product_price: string;
  quantity: string;
  total_price: string;
}

export type OrderListStatus =
  | "pending"
  | "paid"
  | "ready_to_ship"
  | "issued"
  | "cancelled";

export interface OrderListEntry {
  id: number;
  customer: number;
  customer_name?: string;
  notes?: string;
  delivery_date: string | null;
  is_home_delivery: boolean;
  delivery_fee: string;
  discount: string;
  promo_discount?: string | number;
  promo_free_units?: number;
  promo_label?: string;
  /** Christmas / New Year occasion chosen at checkout (null = regular). */
  holiday_event?: HolidayEvent | null;
  /** Holiday rate percent snapshot, e.g. "15". */
  holiday_fee?: string | number;
  /** Holiday rate in money, already included in total_price. */
  holiday_fee_amount?: string;
  created_at: string;
  status: OrderListStatus | string;
  invoice_link?: string | null;
  items: OrderListItem[];
  total_price: string;
  total_items: number;
  shipment_status?: string | null;
  shipment_status_code?: string | null;
}

export interface OrdersListResponse {
  results: OrderListEntry[];
  count: number;
  next: string | null;
  previous: string | null;
  limit: number;
  offset: number;
}

export type OrdersStatusFilter =
  | ""
  | "pending"
  | "paid"
  | "ready_to_ship"
  | "issued"
  | "cancelled";

export interface UseOrdersFilters {
  status: OrdersStatusFilter;
  dateFrom: string;
  dateTo: string;
  sort: string;
}

/** Sort choices of the orders page; ``labelKey`` is under ``orders.sort``. */
export const ORDER_SORT_OPTIONS = [
  { value: "-created_at", labelKey: "newest" },
  { value: "created_at", labelKey: "oldest" },
  { value: "-delivery_date", labelKey: "deliveryLatest" },
  { value: "delivery_date", labelKey: "deliveryEarliest" },
  { value: "-total_price", labelKey: "totalHighest" },
  { value: "total_price", labelKey: "totalLowest" },
] as const;

/**
 * Status chips of the orders page. ``labelKey`` is under ``orders.chips`` for the two
 * filters, and is the status itself (``orders.status.<status>.label``) for the rest.
 */
export const ORDER_STATUS_CHIP_OPTIONS: {
  value: OrdersStatusFilter | "active";
  labelKey: string;
}[] = [
  { value: "", labelKey: "chips.all" },
  { value: "active", labelKey: "chips.active" },
  { value: "pending", labelKey: "status.pending.label" },
  { value: "paid", labelKey: "status.paid.label" },
  { value: "ready_to_ship", labelKey: "status.ready_to_ship.label" },
  { value: "issued", labelKey: "status.issued.label" },
  { value: "cancelled", labelKey: "status.cancelled.label" },
];

export const ACTIVE_ORDER_STATUSES: OrderListStatus[] = [
  "pending",
  "paid",
  "ready_to_ship",
];
