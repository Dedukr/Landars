import "@testing-library/jest-dom";
import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import UnavailableItemsNotice from "../UnavailableItemsNotice";

describe("UnavailableItemsNotice", () => {
  it("names each product the order type no longer allows, and removes on request", () => {
    const onRemove = jest.fn();
    render(
      <UnavailableItemsNotice
        orderTypeName="regular"
        onRemove={onRemove}
        items={[
          { product_id: 5, name: "Christmas Cake" },
          { product_id: 6, name: "Festive Box" },
        ]}
      />
    );
    expect(screen.getByRole("alert")).toHaveTextContent("2 items aren't available for regular orders");
    expect(screen.getByText("Christmas Cake")).toBeInTheDocument();

    fireEvent.click(screen.getAllByText("Remove")[1]);
    expect(onRemove).toHaveBeenCalledWith(6);
  });

  it("renders nothing when every line fits", () => {
    const { container } = render(
      <UnavailableItemsNotice orderTypeName="Christmas" items={[]} onRemove={jest.fn()} />
    );
    expect(container).toBeEmptyDOMElement();
  });
});
