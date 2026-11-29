import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import ProductOptionPicker from "@/components/product/ProductOptionPicker";
import type { ProductOption } from "@/components/product/types";

const make = (
  id: number,
  filling: string,
  storage: "frozen" | "ready",
  size = ""
): ProductOption => ({
  id,
  name: `${filling} ${storage}`,
  filling,
  size,
  storage,
  storage_label: storage === "frozen" ? "Frozen" : "Ready to eat",
  price: "10.00",
});

describe("ProductOptionPicker", () => {
  it("renders nothing when there is no choice", () => {
    const { container } = render(
      <ProductOptionPicker options={[make(1, "Beef", "frozen")]} selectedId={1} onSelect={jest.fn()} />
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("offers storage and filling chips and reports the nearest product", () => {
    const onSelect = jest.fn();
    const options = [
      make(1, "Beef", "frozen"),
      make(2, "Beef", "ready"),
      make(3, "Lamb", "frozen"),
    ];
    render(<ProductOptionPicker options={options} selectedId={1} onSelect={onSelect} />);

    expect(screen.getByRole("radiogroup", { name: "Filling" })).toBeInTheDocument();
    expect(screen.getByRole("radiogroup", { name: "Frozen or ready to eat" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Beef" })).toHaveAttribute("aria-checked", "true");

    fireEvent.click(screen.getByRole("radio", { name: "Lamb" }));
    expect(onSelect).toHaveBeenCalledWith(3);

    fireEvent.click(screen.getByRole("radio", { name: "Ready to eat" }));
    expect(onSelect).toHaveBeenCalledWith(2);
  });

  it("uses the family's labels and opens a list for many values", () => {
    const options = ["A", "B", "C", "D", "E"].map((f, i) => make(i + 1, f, "frozen"));
    const onSelect = jest.fn();
    render(
      <ProductOptionPicker
        options={options}
        selectedId={1}
        onSelect={onSelect}
        fillingLabel="Flavour"
      />
    );
    const trigger = screen.getByRole("button", { name: "Flavour: A" });
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(trigger);
    const list = screen.getByRole("listbox", { name: "Flavour" });
    expect(screen.getAllByRole("option")).toHaveLength(5);
    fireEvent.click(screen.getByRole("option", { name: "D" }));
    expect(onSelect).toHaveBeenCalledWith(4);
    expect(list).not.toBeInTheDocument();
  });

  it("moves through the list with the keyboard and closes on Escape", () => {
    const options = ["A", "B", "C", "D", "E"].map((f, i) => make(i + 1, f, "frozen"));
    const onSelect = jest.fn();
    render(<ProductOptionPicker options={options} selectedId={1} onSelect={onSelect} />);
    fireEvent.keyDown(screen.getByRole("button", { name: "Filling: A" }), { key: "ArrowDown" });
    const list = screen.getByRole("listbox", { name: "Filling" });
    fireEvent.keyDown(list, { key: "ArrowDown" });
    fireEvent.keyDown(list, { key: "ArrowDown" });
    fireEvent.keyDown(list, { key: "Enter" });
    expect(onSelect).toHaveBeenCalledWith(3);

    fireEvent.click(screen.getByRole("button", { name: "Filling: A" }));
    fireEvent.keyDown(screen.getByRole("listbox"), { key: "Escape" });
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("shows prices next to choices only when they differ", () => {
    const priced = (id: number, filling: string, price: string): ProductOption => ({
      ...make(id, filling, "frozen"),
      price,
    });
    const { rerender } = render(
      <ProductOptionPicker
        options={[priced(1, "Beef", "10.00"), priced(2, "Lamb", "12.50")]}
        selectedId={1}
        onSelect={jest.fn()}
        size="md"
      />
    );
    expect(screen.getByText("£12.50")).toBeInTheDocument();
    rerender(
      <ProductOptionPicker
        options={[priced(1, "Beef", "10.00"), priced(2, "Lamb", "10.00")]}
        selectedId={1}
        onSelect={jest.fn()}
        size="md"
      />
    );
    expect(screen.queryByText("£10.00")).not.toBeInTheDocument();
  });

  it("dims a value that only exists with another choice but still lets you pick it", () => {
    const onSelect = jest.fn();
    const options = [make(1, "Beef", "ready"), make(2, "Beef", "frozen"), make(3, "Lamb", "frozen")];
    render(<ProductOptionPicker options={options} selectedId={1} onSelect={onSelect} size="md" />);
    const lamb = screen.getByRole("radio", { name: "Lamb" });
    expect(lamb.className).toContain("unavailable");
    expect(lamb).toHaveTextContent("Frozen only");
    fireEvent.click(lamb);
    expect(onSelect).toHaveBeenCalledWith(3);
  });

  it("shows a size choice", () => {
    const options = [make(1, "Meat", "ready", "Mini"), make(2, "Meat", "ready", "Regular")];
    render(
      <ProductOptionPicker options={options} selectedId={1} onSelect={jest.fn()} sizeLabel="Size" />
    );
    expect(screen.getByRole("radiogroup", { name: "Size" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Mini" })).toHaveAttribute("aria-checked", "true");
  });
});
