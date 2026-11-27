import { describe, expect, it } from "vitest";
import { buildPayload, emptyForm, formNet, validateForm } from "@/lib/milking";
import { previewQuantities, type Calf } from "@/lib/feed-milk";

const calf = (id: string, kg: number | null): Calf => ({
  id, label: id, name: "", herd: "H", herd_label: "H", sex: "Female", age_days: 5, weight_kg: kg,
  suggested_kg: kg ? { Colostrum: kg / 10 } : {},
});

describe("sharing colostrum between picked calves", () => {
  const picked = [calf("A", 30), calf("B", 40), calf("C", null)];
  it("gives each calf the same amount", () => {
    expect(previewQuantities(picked, "each", 2)).toEqual({ A: 2, B: 2, C: 2 });
  });
  it("splits a total and the last calf takes the rounding", () => {
    const q = previewQuantities(picked, "total", 10)!;
    expect(q.A).toBe(3.333);
    expect(q.A + q.B + q.C).toBeCloseTo(10, 3);
  });
  it("by weight needs every calf weighed", () => {
    expect(previewQuantities(picked, "weight", 0)).toBeNull();
    expect(previewQuantities(picked.slice(0, 2), "weight", 0)).toEqual({ A: 3, B: 4 });
  });
  it("says nothing with no calves or no amount", () => {
    expect(previewQuantities([], "each", 2)).toBeNull();
    expect(previewQuantities(picked, "each", 0)).toBeNull();
  });
});

describe("milking purpose", () => {
  const base = { ...emptyForm(), herd: "H", milkingTime: "05:00", totalYieldKg: "12" };
  it("normal milk is sold and sends no cows", () => {
    const p = buildPayload({ ...base, pricePerKg: "50" }, "");
    expect(p.milk_purpose).toBe("Normal");
    expect(p.animals).toBeUndefined();
    expect(formNet({ ...base, pricePerKg: "50" })).toBe(12);
  });
  it("antibiotic milk is all withheld, unpriced, and names its cows", () => {
    const f = { ...base, milkPurpose: "Antibiotic" as const, pricePerKg: "50", cows: [{ animal: "C1", kg: "5" }, { animal: "C2", kg: "" }] };
    const p = buildPayload(f, "");
    expect(p.discarded_kg).toBe(12);
    expect(p.price_per_kg).toBe(0);
    expect(p.animals).toEqual([{ animal: "C1", yield_kg: 5 }, { animal: "C2" }]);
    expect(formNet(f)).toBe(0);
  });
  it("colostrum needs cows, and the cows' kilograms can stand in for the total", () => {
    const f = { ...base, milkPurpose: "Colostrum" as const, totalYieldKg: "" };
    expect(validateForm(f)).toMatch(/yield/i);
    expect(validateForm({ ...f, totalYieldKg: "4" })).toMatch(/Pick the cows/);
    expect(validateForm({ ...f, cows: [{ animal: "C1", kg: "4" }] })).toBeNull();
  });
});
