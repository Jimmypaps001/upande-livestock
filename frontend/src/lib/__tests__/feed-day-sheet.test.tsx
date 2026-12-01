import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/Toast";

/**
 * The Day sheet starts a herd's new day from its last recorded day (and says
 * so), and prices every line from the store it is issued from.
 */

const comp = (code: string, planned: number, actual: number, rate: number | null) => ({
  item_code: code,
  item_name: code,
  uom: "Kilogram",
  planned_kg: planned,
  actual_kg: actual,
  planned_per_head: planned / 10,
  actual_per_head: actual / 10,
  removed: planned > 0 && actual <= 0,
  warehouse: "Feed Store",
  unit_rate: rate,
  cost: rate == null ? null : rate * actual,
});

const herd = (over: Record<string, unknown> = {}) => ({
  herd: "Heifers",
  herd_name: "Heifers",
  date: "2026-12-01",
  record: null,
  bom: "BOM-1",
  head_count: 10,
  status: "Amended",
  amended: true,
  planned_kg: 30,
  actual_kg: 40,
  planned_per_head: 3,
  actual_per_head: 4,
  variance_kg: 10,
  components: [comp("Hay", 20, 30, 18), comp("Molasses", 10, 0, 43), comp("Napier", 0, 10, null)],
  draft_entries: [],
  stock: {},
  remarks: null,
  carried_from: { record: "abc", date: "2026-11-30", head_count: 10 },
  total_cost: 540,
  unpriced: 1,
  ...over,
});

let program: Record<string, unknown> = {};
const call = vi.fn(async (method?: string) => {
  if ((method || "").includes("feed_day_program")) return program;
  return { ok: true };
});

vi.mock("@/lib/frappe", async () => {
  const actual = await vi.importActual<typeof import("@/lib/frappe")>("@/lib/frappe");
  return { ...actual, call };
});

const { carriedNote, moneyText } = await import("@/lib/feed-actuals");
const { FeedDay } = await import("@/components/feeding/FeedDay");

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

beforeEach(() => {
  call.mockClear();
  window.LIVESTOCK = { bootstrap: { roles: [] } } as unknown as typeof window.LIVESTOCK;
});
afterEach(cleanup);

describe("carriedNote", () => {
  it("names the day the feed was carried from", () => {
    expect(carriedNote({ head_count: 10, carried_from: { record: "x", date: "2026-11-30", head_count: 10 } })).toBe(
      "Same as 30 Nov 2026",
    );
  });
  it("says when the herd changed size, since the carry is per animal", () => {
    expect(carriedNote({ head_count: 12, carried_from: { record: "x", date: "2026-01-05", head_count: 10 } })).toBe(
      "Same as 5 Jan 2026 (per animal: 10 head then, 12 now)",
    );
  });
  it("is nothing for a day from the recipe", () => {
    expect(carriedNote({ head_count: 10, carried_from: null })).toBeNull();
  });
});

describe("moneyText", () => {
  it("writes the currency and cents", () => {
    expect(moneyText(1234.5, "KES")).toBe("KES 1,234.50");
  });
  it("is a dash when the rate is unknown, never zero", () => {
    expect(moneyText(null, "KES")).toBe("—");
  });
});

describe("the Day sheet", () => {
  it("shows where a carried day came from, each line's store cost and the totals", async () => {
    program = { ok: true, date: "2026-12-01", herds: [herd()], skipped: [], setup: [], costs: true, total_cost: 540, currency: "KES" };
    render(
      <ToastProvider>
        <FeedDay />
      </ToastProvider>,
    );
    expect(await screen.findByText("Same as 30 Nov 2026")).toBeTruthy();
    expect(screen.getByText("Unit cost")).toBeTruthy();
    const hay = screen.getByText("Hay").closest("tr")!;
    expect(within(hay).getByText("KES 18.00/Kilogram")).toBeTruthy();
    expect(within(hay).getByText("KES 540.00")).toBeTruthy();
    const napier = screen.getByText("Napier").closest("tr")!;
    expect(within(napier).getAllByText("—").length).toBe(2);
    expect(screen.getByText("1 item has no store value")).toBeTruthy();
    expect(screen.getByText("Feed cost for the day, at store values:")).toBeTruthy();
    // a carried day can be put back to the recipe though nothing is saved yet
    expect(screen.getByRole("button", { name: "Reset to recipe" })).toBeTruthy();
  });

  it("shows no money to a user the server sent no costs", async () => {
    const plain = herd({ carried_from: null, total_cost: undefined, unpriced: undefined });
    program = { ok: true, date: "2026-12-01", herds: [plain], skipped: [], setup: [], costs: false };
    render(
      <ToastProvider>
        <FeedDay />
      </ToastProvider>,
    );
    await screen.findByText("Hay");
    expect(screen.queryByText("Unit cost")).toBeNull();
    expect(screen.queryByText(/Same as/)).toBeNull();
    expect(screen.queryByText(/Feed cost for the day/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Reset to recipe" })).toBeNull();
  });
});
