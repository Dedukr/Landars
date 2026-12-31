import type { LucideIcon } from "lucide-react";
import {
  CheckCircle2,
  Clock,
  Info,
  Package,
  XCircle,
} from "lucide-react";

export type OrderStatusKey =
  | "pending"
  | "paid"
  | "ready_to_ship"
  | "issued"
  | "cancelled";

export interface OrderStatusPresentation {
  label: string;
  description: string;
  Icon: LucideIcon;
  /** Semantic token for badge / border (not progress %) */
  tone: "pending" | "success" | "accent" | "destructive";
}

/** Translator scoped to the ``orders.status`` messages (``useTranslations("orders.status")``). */
export type OrderStatusTranslator = (key: string) => string;

const STATUS_STYLE: Record<OrderStatusKey, Pick<OrderStatusPresentation, "Icon" | "tone">> = {
  pending: { Icon: Clock, tone: "pending" },
  paid: { Icon: CheckCircle2, tone: "success" },
  ready_to_ship: { Icon: Package, tone: "accent" },
  issued: { Icon: Package, tone: "accent" },
  cancelled: { Icon: XCircle, tone: "destructive" },
};

/** The courier-style code ("out_for_delivery") as words, for statuses this page does not know. */
function humanizeRawStatus(status: string): string {
  return status
    .trim()
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

/** Label, description, icon and tone of an order status, worded in the visitor's language. */
export function getOrderStatusPresentation(
  status: string | null | undefined,
  t: OrderStatusTranslator
): OrderStatusPresentation {
  const key = (status || "").toLowerCase() as OrderStatusKey;
  if (key && key in STATUS_STYLE) {
    return {
      label: t(`${key}.label`),
      description: t(`${key}.description`),
      ...STATUS_STYLE[key],
    };
  }
  const raw = humanizeRawStatus(status || "");
  return {
    label: raw || t("received"),
    description: t("unknownDescription"),
    Icon: Info,
    tone: "pending",
  };
}

export function toneSurfaceClass(tone: OrderStatusPresentation["tone"]): {
  border: string;
  bg: string;
  iconWrap: string;
  iconColor: string;
} {
  switch (tone) {
    case "success":
      return {
        border: "var(--success-border)",
        bg: "var(--success-bg)",
        iconWrap: "var(--success)",
        iconColor: "#ffffff",
      };
    case "destructive":
      return {
        border: "color-mix(in srgb, var(--destructive) 45%, var(--sidebar-border))",
        bg: "color-mix(in srgb, var(--destructive) 10%, var(--card-bg))",
        iconWrap: "var(--destructive)",
        iconColor: "#ffffff",
      };
    case "accent":
      return {
        border: "var(--sidebar-border)",
        bg: "color-mix(in srgb, var(--accent) 12%, var(--card-bg))",
        iconWrap: "var(--accent)",
        iconColor: "var(--primary)",
      };
    default:
      return {
        border: "var(--sidebar-border)",
        bg: "var(--sidebar-bg)",
        iconWrap: "var(--accent)",
        iconColor: "var(--primary)",
      };
  }
}
