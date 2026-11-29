import React, { useState } from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { ShopSearchBar } from "@/components/shop/ShopSearchBar";
import { clearJsonCacheForTests } from "@/lib/jsonCache";

function Harness() {
  const [search, setSearch] = useState("");
  return <ShopSearchBar search={search} setSearch={setSearch} />;
}

function mockApi(rows: Array<{ id: number; name: string; family?: { name: string } | null }>) {
  const fn = jest.fn(async () => ({
    ok: true,
    status: 200,
    json: async () => ({ results: rows, count: rows.length }),
  })) as unknown as jest.Mock;
  global.fetch = fn as unknown as typeof fetch;
  return fn;
}

const type = (value: string) =>
  fireEvent.change(document.getElementById("shop-search-input-desktop") as HTMLInputElement, {
    target: { value },
  });

const flush = async (ms = 0) => {
  await act(async () => {
    jest.advanceTimersByTime(ms);
  });
};

beforeEach(() => {
  clearJsonCacheForTests();
  jest.useFakeTimers();
});
afterEach(() => jest.useRealTimers());

describe("ShopSearchBar suggestions", () => {
  it("asks the API once per pause in typing, not once per keystroke", async () => {
    const fetchMock = mockApi([{ id: 1, name: "Dumplings with Beef" }]);
    render(<Harness />);

    type("pe");
    await flush(50);
    type("pel");
    await flush(50);
    type("pelm");
    expect(fetchMock).not.toHaveBeenCalled();

    await flush(200);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(decodeURIComponent((fetchMock.mock.calls[0][0] as string))).toContain("search=pelm");
  });

  it("does not search for a single character", async () => {
    const fetchMock = mockApi([]);
    render(<Harness />);
    type("p");
    await flush(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("names suggestions after the dish (the card), once each", async () => {
    mockApi([
      { id: 1, name: "Dumplings stuffed with Beef", family: { name: "Pelmeni (Dumplings)" } },
      { id: 2, name: "Dumplings stuffed with Lamb", family: { name: "Pelmeni (Dumplings)" } },
      { id: 3, name: "Borscht", family: null },
    ]);
    render(<Harness />);
    type("dump");
    await flush(300);
    // The bar renders its list for both the desktop and the mobile input.
    const options = [...new Set(screen.getAllByRole("option").map((o) => o.textContent))];
    expect(options).toEqual(["Pelmeni (Dumplings)", "Borscht"]);
  });

  it("reuses an answer it has already seen", async () => {
    const fetchMock = mockApi([{ id: 1, name: "Borscht" }]);
    render(<Harness />);
    type("bor");
    await flush(300);
    type("bors");
    await flush(300);
    type("bor");
    await flush(300);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("a request that is still pending when the text changes never shows its stale answer", async () => {
    let resolveFirst: ((v: unknown) => void) | undefined;
    global.fetch = jest.fn((url: string) => {
      if (decodeURIComponent(url).includes("search=aaa")) {
        return new Promise((resolve) => {
          resolveFirst = () =>
            resolve({ ok: true, status: 200, json: async () => ({ results: [{ id: 1, name: "Stale" }] }) });
        });
      }
      return Promise.resolve({ ok: true, status: 200, json: async () => ({ results: [{ id: 2, name: "Fresh" }] }) });
    }) as unknown as typeof fetch;

    render(<Harness />);
    type("aaa");
    await flush(300);
    type("bbb");
    await flush(300);
    resolveFirst?.(undefined);
    await flush(0);
    expect(screen.queryByText("Stale")).toBeNull();
    expect(screen.getAllByText("Fresh").length).toBeGreaterThan(0);
  });
});
