"use client";

import React, { useMemo } from "react";
import { useTranslations } from "next-intl";
import { Check, Snowflake, UtensilsCrossed } from "lucide-react";
import { cn } from "@/lib/utils";
import type { ProductOption } from "@/components/product/types";
import OptionListbox from "@/components/product/OptionListbox";
import styles from "@/components/product/optionPicker.module.css";
import {
  activeAxes,
  distinctValues,
  findOption,
  isValueAvailable,
  optionValueLabel,
  pricesDifferOn,
  resolveSelection,
  valuePrice,
  type OptionAxis,
} from "@/lib/productOptions";

interface ProductOptionPickerProps {
  options: ProductOption[];
  selectedId: number;
  onSelect: (productId: number) => void;
  fillingLabel?: string;
  sizeLabel?: string;
  /** "sm" = shop card, "md" = product page. */
  size?: "sm" | "md";
  className?: string;
}

/** More values than this open as a list instead of showing every choice. */
const CHOICE_LIMIT: Record<"sm" | "md", number> = { sm: 3, md: 6 };

function axisTitle(
  axis: OptionAxis,
  fillingLabel: string,
  sizeLabel: string,
  storageLabel: string
): string {
  if (axis === "storage") return storageLabel;
  return axis === "filling" ? fillingLabel : sizeLabel;
}

/**
 * Picks a filling, size and / or fresh / frozen version of one dish.
 * Only axes with two or more values are shown. A choice that does not exist together
 * with the current selection is dimmed and says what it needs ("Frozen only");
 * choosing it jumps to the nearest combination that does exist. Prices are shown next
 * to the choices whenever they differ.
 */
export default function ProductOptionPicker({
  options,
  selectedId,
  onSelect,
  fillingLabel,
  sizeLabel,
  size = "sm",
  className,
}: ProductOptionPickerProps) {
  const t = useTranslations("product.options");
  const current = useMemo(() => findOption(options, selectedId), [options, selectedId]);
  const axes = useMemo(() => activeAxes(options), [options]);
  if (axes.length === 0) return null;

  const pick = (axis: OptionAxis, value: string) => {
    const next = resolveSelection(options, current, axis, value);
    if (next.id !== current.id) onSelect(next.id);
  };

  const small = size === "sm";

  return (
    <div className={cn(styles.picker, small ? "gap-2" : "gap-4", className)}>
      {axes.map((axis) => {
        const values = distinctValues(options, axis);
        const title = axisTitle(
          axis,
          fillingLabel || t("filling"),
          sizeLabel || t("size"),
          t("storage")
        );
        const currentValue = current[axis] ?? "";
        const showPrice = pricesDifferOn(options, current, axis);
        const label = small ? (
          <span className="sr-only">{title}</span>
        ) : (
          <p className={styles.label} id={`opt-${axis}-${current.id}`}>
            <span>{title}</span>
          </p>
        );

        const noteFor = (value: string): string | undefined => {
          if (isValueAvailable(options, current, axis, value)) return undefined;
          const target = resolveSelection(options, current, axis, value);
          const needs: string[] = [];
          if (axis !== "storage" && target.storage !== current.storage) {
            needs.push(target.storage === "frozen" ? t("frozenOnly") : t("freshOnly"));
          } else if (axis !== "filling" && target.filling !== current.filling && target.filling) {
            needs.push(t("withFilling", { filling: target.filling }));
          } else if (axis !== "size" && target.size !== current.size && target.size) {
            needs.push(t("withSize", { size: target.size }));
          }
          return needs[0];
        };

        /* ---- Frozen / ready: a tray with a sliding plate ---- */
        if (axis === "storage") {
          const index = Math.max(0, values.indexOf(currentValue));
          return (
            <div key={axis} className="min-w-0">
              {label}
              <div
                role="radiogroup"
                aria-label={title}
                className={cn(styles.tray, small ? styles.traySm : styles.trayMd)}
                style={
                  {
                    "--op-count": values.length,
                    "--op-index": index,
                  } as React.CSSProperties
                }
              >
                <span className={styles.plate} aria-hidden />
                {values.map((value) => {
                  const selected = value === currentValue;
                  const available = isValueAvailable(options, current, axis, value);
                  const full = optionValueLabel(options, axis, value);
                  const Icon = value === "frozen" ? Snowflake : UtensilsCrossed;
                  const text = small
                    ? value === "frozen"
                      ? t("frozenShort")
                      : t("readyShort")
                    : full;
                  return (
                    <button
                      key={value}
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      aria-label={full}
                      data-storage={value}
                      title={available ? full : t("otherChoice", { option: full })}
                      onClick={(e) => {
                        e.preventDefault();
                        e.stopPropagation();
                        if (!selected) pick(axis, value);
                      }}
                      className={cn(styles.segment, !available && !selected && styles.unavailable)}
                    >
                      <span className={styles.segmentIcon}>
                        <Icon className={small ? "h-3 w-3" : "h-3.5 w-3.5"} aria-hidden strokeWidth={2.25} />
                      </span>
                      <span className={styles.segmentText}>
                        <span className={styles.segmentName}>{text}</span>
                        {!small && showPrice ? (
                          <span className={styles.segmentPrice}>
                            {valuePrice(options, current, axis, value)}
                          </span>
                        ) : null}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          );
        }

        /* ---- Many values: a field that opens a list ---- */
        if (values.length > CHOICE_LIMIT[size]) {
          return (
            <div key={axis} className="min-w-0">
              {label}
              <OptionListbox
                title={title}
                size={size}
                value={currentValue}
                onChange={(value) => pick(axis, value)}
                items={values.map((value) => ({
                  value,
                  label: value,
                  price: showPrice ? valuePrice(options, current, axis, value) : undefined,
                  note: noteFor(value),
                }))}
              />
            </div>
          );
        }

        /* ---- A few values: tiles on the product page, pills on a card ---- */
        return (
          <div key={axis} className="min-w-0">
            {label}
            <div
              role="radiogroup"
              aria-label={title}
              className={small ? styles.pills : styles.tiles}
            >
              {values.map((value) => {
                const selected = value === currentValue;
                const available = isValueAvailable(options, current, axis, value);
                const note = noteFor(value);
                return (
                  <button
                    key={value}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    aria-label={value}
                    title={available ? value : t("otherChoice", { option: value })}
                    onClick={(e) => {
                      e.preventDefault();
                      e.stopPropagation();
                      if (!selected) pick(axis, value);
                    }}
                    className={cn(
                      styles.choice,
                      small ? styles.pill : styles.tile,
                      !available && !selected && styles.unavailable
                    )}
                  >
                    <span className={styles.choiceName}>{value}</span>
                    {!small && (showPrice || note) ? (
                      <span className={note && !selected ? styles.choiceNote : styles.choicePrice}>
                        {note && !selected ? note : showPrice ? valuePrice(options, current, axis, value) : ""}
                      </span>
                    ) : null}
                    {!small ? (
                      <span className={styles.tick} aria-hidden>
                        <Check className="h-2.5 w-2.5" strokeWidth={3.5} />
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </div>
          </div>
        );
      })}
    </div>
  );
}
