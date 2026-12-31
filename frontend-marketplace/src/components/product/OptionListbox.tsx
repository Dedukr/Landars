"use client";

import React, { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { createPortal } from "react-dom";
import { Check, ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";
import styles from "./optionPicker.module.css";

export interface ListboxItem {
  value: string;
  label: string;
  price?: string;
  /** Short note under the name, e.g. "Frozen only". */
  note?: string;
}

interface OptionListboxProps {
  title: string;
  items: ListboxItem[];
  value: string;
  onChange: (value: string) => void;
  size: "sm" | "md";
}

const POPOVER_MAX_HEIGHT = 320;
const GAP = 8;

/**
 * Accessible single-select list used when an axis has too many values for tiles.
 * Opens as a popover under the field, or as a bottom sheet on phones. The list is
 * rendered in a portal so a card's `overflow: hidden` never clips it.
 */
export default function OptionListbox({ title, items, value, onChange, size }: OptionListboxProps) {
  const t = useTranslations("product.options");
  const uid = useId();
  const listId = `${uid}-list`;
  const triggerRef = useRef<HTMLButtonElement>(null);
  const popRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const [open, setOpen] = useState(false);
  const [sheet, setSheet] = useState(false);
  const [style, setStyle] = useState<React.CSSProperties>({});
  const [active, setActive] = useState(0);

  const selectedIndex = Math.max(
    0,
    items.findIndex((item) => item.value === value)
  );
  const selected = items[selectedIndex];

  const place = useCallback(() => {
    const trigger = triggerRef.current;
    if (!trigger) return;
    const isSheet =
      typeof window.matchMedia === "function" && window.matchMedia("(max-width: 639px)").matches;
    setSheet(isSheet);
    if (isSheet) {
      setStyle({});
      return;
    }
    const rect = trigger.getBoundingClientRect();
    const below = window.innerHeight - rect.bottom - GAP - 12;
    const above = rect.top - GAP - 12;
    const flip = below < Math.min(POPOVER_MAX_HEIGHT, 220) && above > below;
    const room = Math.max(160, flip ? above : below);
    setStyle({
      left: rect.left,
      width: rect.width,
      maxHeight: Math.min(POPOVER_MAX_HEIGHT, room),
      ...(flip ? { bottom: window.innerHeight - rect.top + GAP } : { top: rect.bottom + GAP }),
      ["--op-origin" as string]: flip ? "bottom" : "top",
    });
  }, []);

  const close = useCallback((refocus: boolean) => {
    setOpen(false);
    if (refocus) triggerRef.current?.focus();
  }, []);

  const choose = useCallback(
    (index: number) => {
      const item = items[index];
      if (item && item.value !== value) onChange(item.value);
      close(true);
    },
    [items, value, onChange, close]
  );

  useLayoutEffect(() => {
    if (!open) return;
    place();
    setActive(selectedIndex);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) return;
    listRef.current?.focus({ preventScroll: true });
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Node;
      if (popRef.current?.contains(target) || triggerRef.current?.contains(target)) return;
      close(false);
    };
    const onViewport = () => place();
    document.addEventListener("pointerdown", onPointerDown, true);
    window.addEventListener("resize", onViewport);
    window.addEventListener("scroll", onViewport, true);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown, true);
      window.removeEventListener("resize", onViewport);
      window.removeEventListener("scroll", onViewport, true);
    };
  }, [open, close, place]);

  useEffect(() => {
    if (!open) return;
    const row = listRef.current?.children[active] as HTMLElement | undefined;
    row?.scrollIntoView?.({ block: "nearest" });
  }, [open, active]);

  const onListKeyDown = (e: React.KeyboardEvent) => {
    switch (e.key) {
      case "ArrowDown":
        e.preventDefault();
        setActive((i) => Math.min(items.length - 1, i + 1));
        break;
      case "ArrowUp":
        e.preventDefault();
        setActive((i) => Math.max(0, i - 1));
        break;
      case "Home":
        e.preventDefault();
        setActive(0);
        break;
      case "End":
        e.preventDefault();
        setActive(items.length - 1);
        break;
      case "Enter":
      case " ":
        e.preventDefault();
        choose(active);
        break;
      case "Escape":
        e.preventDefault();
        e.stopPropagation();
        close(true);
        break;
      case "Tab":
        close(false);
        break;
      default:
        if (e.key.length === 1 && /\S/.test(e.key)) {
          const needle = e.key.toLowerCase();
          const from = items.findIndex((item, i) => i > active && item.label.toLowerCase().startsWith(needle));
          const hit =
            from >= 0 ? from : items.findIndex((item) => item.label.toLowerCase().startsWith(needle));
          if (hit >= 0) setActive(hit);
        }
    }
  };

  const small = size === "sm";

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        aria-label={`${title}: ${selected?.label ?? ""}`}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          setOpen((o) => !o);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            setOpen(true);
          }
        }}
        className={cn(styles.field, small ? styles.fieldSm : styles.fieldMd)}
      >
        <span className={styles.fieldValue}>{selected?.label}</span>
        {!small && selected?.price ? <span className={styles.fieldPrice}>{selected.price}</span> : null}
        <span className={styles.chevron} aria-hidden>
          <ChevronDown className={small ? "h-3 w-3" : "h-4 w-4"} strokeWidth={2.5} />
        </span>
      </button>

      {open && typeof document !== "undefined"
        ? createPortal(
            <div
              onClick={(e) => {
                e.stopPropagation();
              }}
            >
              {sheet ? <div className={styles.scrim} aria-hidden onClick={() => close(false)} /> : null}
              <div
                ref={popRef}
                className={cn(styles.popover, sheet && styles.sheet)}
                style={style}
              >
                {sheet ? (
                  <div className={styles.sheetHead}>
                    <span>{title}</span>
                    <button type="button" className={styles.sheetDone} onClick={() => close(true)}>
                      {t("done")}
                    </button>
                  </div>
                ) : null}
                <ul
                  ref={listRef}
                  id={listId}
                  role="listbox"
                  data-own-style
                  tabIndex={-1}
                  aria-label={title}
                  aria-activedescendant={`${uid}-opt-${active}`}
                  onKeyDown={onListKeyDown}
                  className={styles.list}
                >
                  {items.map((item, index) => (
                    <li
                      key={item.value}
                      id={`${uid}-opt-${index}`}
                      role="option"
                      aria-selected={item.value === value}
                      data-active={index === active}
                      className={styles.row}
                      onMouseMove={() => active !== index && setActive(index)}
                      onClick={() => choose(index)}
                    >
                      <span className={styles.rowMain}>
                        <span className={styles.rowName}>{item.label}</span>
                        {item.note ? <span className={styles.choiceNote}>{item.note}</span> : null}
                      </span>
                      {item.price ? <span className={styles.fieldPrice}>{item.price}</span> : null}
                      <span className={styles.rowCheck} aria-hidden>
                        <Check className="h-3 w-3" strokeWidth={3} />
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>,
            document.body
          )
        : null}
    </>
  );
}
