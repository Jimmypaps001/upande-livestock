import { render, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/animal-money", async (orig) => ({
  ...(await orig<typeof import("@/lib/animal-money")>()),
  getAnimalMilk: async () => ({ milked: true, points: [{ date: "2026-11-01", kg: 18, source: "derived" }, { date: "2026-11-02", kg: 19, source: "actual" }] }),
}));

import { AnimalMilkChart } from "@/components/animals/AnimalFinances";

describe("the animal's milk chart", () => {
  afterEach(() => vi.restoreAllMocks());

  it("is as wide as its box even though the box only appears once the data has arrived", async () => {
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(560);
    const { container } = render(<AnimalMilkChart animal="A1" />);
    await waitFor(() => expect(container.querySelector("svg[role=img]")).toBeTruthy());
    await waitFor(() => expect(container.querySelector("svg[role=img]")?.getAttribute("width")).toBe("560"));
  });
});
