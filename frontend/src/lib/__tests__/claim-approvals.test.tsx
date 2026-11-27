import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/Toast";
import { TooltipProvider } from "@/components/ui/tooltip";

/** The CEO signs an insurance disposal's record when nothing was sold: no delivery note, no buyer line. */

const stats = {
  animal: "NDAMA", name: "NDAMA", burn_number: "B1", ear_tag: "T1", photo: null, herd: "Lactating group 1", breed: "Holstein",
  age_years: 5, lactation_status: "L3", lactation_avg_yield: "18", weekly_avg_yield: "17", repro_status: "Open", health: "Okay",
  acquisition_cost: 0,
  finance: { herd: null, cost_per_day: 1, output_per_day: 1, net_per_day: 0, milk_kg_30: 1, milk_kg_7: 1, breakdown: [], basis: "x" },
};

const item = (over: Record<string, unknown>) => ({
  name: "CASE-C", animal: "NDAMA", animal_name: null, status: "Awaiting CEO Signature", action: "sign_form", reason: null,
  evidence: null, buyer_name: null, sale_price: null, sales_invoice: null, invoice: null, delivery_note: null, approved_value: null,
  trail: [], stats, flow: "Claim", has_delivery_note: false, ...over,
});

let items: unknown[] = [];
const sent: string[] = [];

vi.mock("@/lib/frappe", async () => {
  const actual = await vi.importActual<typeof import("@/lib/frappe")>("@/lib/frappe");
  return {
    ...actual,
    call: vi.fn(async (method?: string) => {
      sent.push(method ?? "");
      if (method?.includes("ceo_approvals")) return { ok: true, items, counts: {} };
      return { ok: true };
    }),
  };
});

(window as unknown as { LIVESTOCK: unknown }).LIVESTOCK = { bootstrap: { roles: ["Livestock CEO"], user: "ceo@x.y" } };
const { Approvals } = await import("@/pages/Approvals");
afterEach(cleanup);

describe("signing an insurance disposal", () => {
  it("is the disposal record, with no buyer or delivery note", async () => {
    items = [item({})];
    render(<TooltipProvider><ToastProvider><Approvals /></ToastProvider></TooltipProvider>);
    fireEvent.click(await waitFor(() => screen.getByText("NDAMA")));
    await waitFor(() => expect(screen.getByTestId("claim-record-line")).toBeTruthy());
    expect(screen.getByRole("button", { name: "Sign disposal record" })).toBeTruthy();
    expect(screen.queryByText(/Buyer/)).toBeNull();
  });

  it("stays the disposal form, with its buyer line, when she was salvaged", async () => {
    items = [item({
      has_delivery_note: true, delivery_note: "DN-1", sales_invoice: "SINV-1", buyer_name: "Juma",
      invoice: { invoice: "SINV-1", docstatus: 1, status: "Paid", grand_total: 30000, outstanding: 0, paid: true },
    })];
    render(<TooltipProvider><ToastProvider><Approvals /></ToastProvider></TooltipProvider>);
    fireEvent.click(await waitFor(() => screen.getByText("NDAMA")));
    await waitFor(() => expect(screen.getByRole("button", { name: "Sign disposal form" })).toBeTruthy());
    expect(screen.getByText(/Buyer Juma/)).toBeTruthy();
  });
});
