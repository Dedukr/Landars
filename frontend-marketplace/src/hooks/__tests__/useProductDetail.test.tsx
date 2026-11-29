import { act, renderHook, waitFor } from "@testing-library/react";
import type { ProductDetail, ProductOption } from "@/components/product/types";
import { clearJsonCacheForTests } from "@/lib/jsonCache";
import { seedProductDetail } from "@/lib/productDetailClient";
import { useProductDetail } from "@/hooks/useProductDetail";

const option = (id: number, filling: string, price: string): ProductOption => ({
  id,
  name: `Dumplings with ${filling}`,
  filling,
  size: "",
  storage: "frozen",
  storage_label: "Frozen",
  price,
  description: `${filling} preview`,
  primary_image: `https://cdn.test/${id}.jpg`,
});

const OPTIONS = [option(1, "Beef", "12.00"), option(2, "Lamb", "13.00"), option(3, "Pork", "11.00")];

function detail(id: number): ProductDetail {
  const o = OPTIONS.find((x) => x.id === id)!;
  return {
    id,
    name: o.name,
    description: `${o.filling} full description`,
    price: o.price,
    images: [`https://cdn.test/${id}.jpg`, `https://cdn.test/${id}b.jpg`],
    storage: "frozen",
    family: { id: 9, name: "Pelmeni", filling_label: "Filling", size_label: "Size" },
    options: OPTIONS,
  };
}

function respondWith(handler: (id: number) => { status?: number; delayMs?: number }) {
  const fn = jest.fn(async (url: string) => {
    const id = Number(/products\/(\d+)\//.exec(url)?.[1]);
    const { status = 200, delayMs = 0 } = handler(id);
    if (delayMs) await new Promise((r) => setTimeout(r, delayMs));
    return {
      ok: status >= 200 && status < 300,
      status,
      json: async () => detail(id),
    } as Response;
  });
  global.fetch = fn as unknown as typeof fetch;
  return fn;
}

beforeEach(() => {
  clearJsonCacheForTests();
});

describe("useProductDetail", () => {
  it("starts on the server-rendered product with no request and no loading state", () => {
    const fetchMock = respondWith(() => ({}));
    const { result } = renderHook(() => useProductDetail(1, detail(1)));
    expect(result.current.status).toBe("ready");
    expect(result.current.product?.id).toBe(1);
    expect(result.current.pending).toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows the first load of a product nobody has seen as loading, then ready", async () => {
    respondWith(() => ({}));
    const { result } = renderHook(() => useProductDetail(2, null));
    expect(result.current.status).toBe("loading");
    await waitFor(() => expect(result.current.status).toBe("ready"));
    expect(result.current.product?.name).toBe("Dumplings with Lamb");
  });

  it("switching version never blanks the page: a preview from the option row stands in until the full record arrives", async () => {
    respondWith(() => ({ delayMs: 40 }));
    const { result, rerender } = renderHook(({ id }) => useProductDetail(id, detail(1)), {
      initialProps: { id: 1 },
    });

    rerender({ id: 2 });
    // Immediately: the lamb preview, still "ready" (no skeleton), flagged pending.
    expect(result.current.status).toBe("ready");
    expect(result.current.pending).toBe(true);
    expect(result.current.product).toMatchObject({
      id: 2,
      price: "13.00",
      description: "Lamb preview",
    });
    expect(result.current.product?.family?.name).toBe("Pelmeni");

    await waitFor(() => expect(result.current.pending).toBe(false));
    expect(result.current.product?.description).toBe("Lamb full description");
    expect(result.current.product?.images).toHaveLength(2);
  });

  it("switches to an already-loaded version in the same render, without a request", () => {
    seedProductDetail(detail(3));
    const fetchMock = respondWith(() => ({}));
    const { result, rerender } = renderHook(({ id }) => useProductDetail(id, detail(1)), {
      initialProps: { id: 1 },
    });
    act(() => rerender({ id: 3 }));
    expect(result.current.product?.id).toBe(3);
    expect(result.current.product?.description).toBe("Pork full description");
    expect(result.current.pending).toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("ignores a response for a version the visitor has already moved away from", async () => {
    respondWith((id) => ({ delayMs: id === 2 ? 60 : 5 }));
    const { result, rerender } = renderHook(({ id }) => useProductDetail(id, detail(1)), {
      initialProps: { id: 1 },
    });
    rerender({ id: 2 });
    rerender({ id: 3 });
    await waitFor(() => expect(result.current.pending).toBe(false));
    await new Promise((r) => setTimeout(r, 120));
    expect(result.current.product?.id).toBe(3);
  });

  it("reports not_found for a 404 and failed for other errors", async () => {
    respondWith((id) => ({ status: id === 8 ? 404 : 500 }));
    const missing = renderHook(() => useProductDetail(8, null));
    await waitFor(() => expect(missing.result.current.status).toBe("not_found"));
    const broken = renderHook(() => useProductDetail(9, null));
    await waitFor(() => expect(broken.result.current.status).toBe("failed"));
  });

  it("keeps the preview on screen when the full record cannot be loaded", async () => {
    respondWith(() => ({ status: 500 }));
    const { result, rerender } = renderHook(({ id }) => useProductDetail(id, detail(1)), {
      initialProps: { id: 1 },
    });
    rerender({ id: 2 });
    await waitFor(() => expect(result.current.pending).toBe(false));
    expect(result.current.status).toBe("ready");
    expect(result.current.product?.id).toBe(2);
  });

  it("retry loads again after a failure", async () => {
    let calls = 0;
    respondWith(() => ({ status: ++calls === 1 ? 500 : 200 }));
    const { result } = renderHook(() => useProductDetail(2, null));
    await waitFor(() => expect(result.current.status).toBe("failed"));
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.status).toBe("ready"));
  });

  it("a missing id is not found", () => {
    const { result } = renderHook(() => useProductDetail(null, null));
    expect(result.current.status).toBe("not_found");
  });
});
