"use client";

import { useEffect, useRef } from "react";
import { AlertTriangle } from "lucide-react";
import { getVisibleFocusables } from "@/lib/focusTrap";
import type { UnavailableItem } from "@/lib/holidayApi";

interface OccasionSwitchDialogProps {
  open: boolean;
  /** Order type being switched to: "Regular", "Christmas", "New Year". */
  orderTypeName: string;
  /** Basket lines that can't be ordered for it. */
  items: UnavailableItem[];
  onConfirm: () => void;
  onCancel: () => void;
}

/**
 * Asked before an order-type switch drops products: lists what would leave the basket and
 * lets the customer keep their current order type. Nothing is removed until they confirm.
 */
export default function OccasionSwitchDialog({
  open,
  orderTypeName,
  items,
  onConfirm,
  onCancel,
}: OccasionSwitchDialogProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const previous = document.activeElement as HTMLElement | null;
    cancelRef.current?.focus();

    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        onCancel();
        return;
      }
      if (e.key !== "Tab" || !dialogRef.current) return;
      const focusables = getVisibleFocusables(dialogRef.current);
      if (focusables.length === 0) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }

    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      previous?.focus?.();
    };
  }, [open, onCancel]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center px-4"
      style={{ background: "rgba(0, 0, 0, 0.25)", backdropFilter: "blur(2px)" }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onCancel();
      }}
    >
      <div
        ref={dialogRef}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="occasion-switch-title"
        aria-describedby="occasion-switch-desc"
        className="w-full max-w-md animate-fade-in-up"
        style={{
          background: "var(--card-bg)",
          borderRadius: "1.25rem",
          boxShadow: "var(--card-shadow)",
          border: "1px solid var(--sidebar-border)",
          padding: "1.5rem",
          color: "var(--foreground)",
        }}
      >
        <div className="flex items-start gap-3">
          <AlertTriangle
            className="mt-0.5 h-6 w-6 shrink-0"
            style={{ color: "var(--warning-text, #92400e)" }}
            aria-hidden="true"
          />
          <div className="min-w-0">
            <h2 id="occasion-switch-title" className="text-lg font-bold">
              Switch to {orderTypeName} orders?
            </h2>
            <p
              id="occasion-switch-desc"
              className="mt-1 text-sm"
              style={{ color: "var(--muted-foreground)" }}
            >
              {items.length === 1
                ? "This item isn't available for"
                : "These items aren't available for"}{" "}
              {orderTypeName} orders and will be removed from your basket:
            </p>
          </div>
        </div>

        <ul
          className="mt-4 max-h-56 space-y-1 overflow-y-auto rounded-xl border px-3 py-2 text-sm"
          style={{
            background: "var(--sidebar-bg)",
            borderColor: "var(--sidebar-border)",
          }}
        >
          {items.map((item) => (
            <li
              key={item.product_id}
              className="flex items-baseline justify-between gap-3"
            >
              <span className="min-w-0 break-words font-medium">{item.name}</span>
              {item.quantity && (
                <span
                  className="shrink-0 tabular-nums"
                  style={{ color: "var(--muted-foreground)" }}
                >
                  × {Number(item.quantity)}
                </span>
              )}
            </li>
          ))}
        </ul>

        <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <button
            ref={cancelRef}
            type="button"
            onClick={onCancel}
            className="min-h-11 rounded-full border px-4 text-sm font-semibold"
            style={{
              borderColor: "var(--sidebar-border)",
              background: "var(--card-bg)",
              color: "var(--foreground)",
            }}
          >
            Keep my current order
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className="min-h-11 rounded-full px-4 text-sm font-semibold"
            style={{
              background: "var(--btn-primary)",
              color: "var(--btn-primary-fg)",
            }}
          >
            Remove and switch
          </button>
        </div>
      </div>
    </div>
  );
}
