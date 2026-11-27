import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/Toast";
import { TooltipProvider } from "@/components/ui/tooltip";

/**
 * The CEO's Approvals page, rendered: the three queues, what a row shows when
 * opened, and the one button each step offers.
 */

const stats = (name: string) => ({
  animal: name, name, burn_number: "B1", ear_tag: "T1", photo: "/files/x.jpg", herd: "Lactating group 1",
  breed: "Holstein", age_years: 5.2, lactation_status: "Lactation 3 · Open", lactation_avg_yield: "18 kg/day (herd avg)",
  weekly_avg_yield: "17 kg/day (herd avg)", repro_status: "Open", health: "Okay", acquisition_cost: 0,
  finance: {
    herd: "Lactating group 1", cost_per_day: 310, output_per_day: 280, net_per_day: -30, milk_kg_30: 18, milk_kg_7: 17,
    breakdown: [{ label: "Milk income", value: 280, unit: "per day" }], basis: "Animal finances over the last 30 days.",
  },
});

const base = {
  animal_name: null, reason: "Low yield", evidence: null, buyer_name: null, sale_price: null, sales_invoice: null,
  invoice: null, delivery_note: null, approved_value: null, trail: [{ label: "Sent for approval", by: "m@x.y", by_name: "Mary", on: "2026-11-27 09:00:00" }],
};

const board = {
  ok: true,
  counts: { approve_cull: 1, approve_value: 1, sign_form: 1 },
  items: [
    { ...base, name: "CASE-1", animal: "NDAMA", status: "Awaiting CEO", action: "approve_cull", stats: stats("NDAMA") },
    {
      ...base, name: "CASE-2", animal: "SITA", status: "Awaiting CEO Value", action: "approve_value", buyer_name: "Juma",
      sales_invoice: "SINV-1", invoice: { invoice: "SINV-1", docstatus: 0, status: "Draft", grand_total: 80000, outstanding: 80000, paid: false },
      stats: stats("SITA"),
    },
    {
      ...base, name: "CASE-3", animal: "APIJA", status: "Awaiting CEO Signature", action: "sign_form", buyer_name: "Juma",
      sales_invoice: "SINV-2", delivery_note: "MAT-DN-1",
      invoice: { invoice: "SINV-2", docstatus: 1, status: "Paid", grand_total: 90000, outstanding: 0, paid: true },
      stats: stats("APIJA"),
    },
  ],
};

// No capability map on a test page, so the roles decide: this user is the CEO.
(window as unknown as { LIVESTOCK: unknown }).LIVESTOCK = { bootstrap: { roles: ["Livestock CEO"], user: "ceo@x.y" } };

const sent: Array<{ method: string; args: Record<string, unknown> }> = [];

vi.mock("@/lib/frappe", async () => {
  const actual = await vi.importActual<typeof import("@/lib/frappe")>("@/lib/frappe");
  return {
    ...actual,
    call: vi.fn(async (method?: string, args?: Record<string, unknown>) => {
      sent.push({ method: method ?? "", args: args ?? {} });
      if (method?.includes("ceo_approvals")) return board;
      return { ok: true, name: "CASE-1", status: "Awaiting Vet" };
    }),
  };
});

const { Approvals } = await import("@/pages/Approvals");

function draw() {
  return render(
    <TooltipProvider>
      <ToastProvider>
        <Approvals />
      </ToastProvider>
    </TooltipProvider>,
  );
}

async function open(name: string) {
  const row = await waitFor(() => screen.getByText(name));
  fireEvent.click(row);
}

describe("the Approvals page", () => {
  beforeEach(() => {
    sent.length = 0;
  });

  it("lists the three queues with what waits in each", async () => {
    draw();
    await waitFor(() => expect(screen.getByText("NDAMA")).toBeTruthy());
    expect(screen.getByText(/Proposed for culling \(1\)/)).toBeTruthy();
    expect(screen.getByText(/Sale value to approve \(1\)/)).toBeTruthy();
    expect(screen.getByText(/Sign disposal form \(1\)/)).toBeTruthy();
  });

  it("shows photo, key stats, cost against output and the trail when a row is opened", async () => {
    draw();
    await open("NDAMA");
    expect(screen.getByAltText("NDAMA")).toBeTruthy();
    expect(screen.getByText("5.2 yrs")).toBeTruthy();
    expect(screen.getByText("18 kg/day (herd avg)")).toBeTruthy();
    expect(screen.getByText(/Daily cost against daily output/)).toBeTruthy();
    expect(screen.getByText(/Milk income: 280.00 per day/)).toBeTruthy();
    expect(screen.getByText("Sent for approval")).toBeTruthy();
  });

  it("confirms and approves for culling with one button", async () => {
    draw();
    await open("NDAMA");
    fireEvent.click(screen.getByRole("button", { name: /Confirm & approve for culling/ }));
    await waitFor(() => expect(sent.some((c) => c.method.includes("ceo_approve_cull"))).toBe(true));
    expect((sent.find((c) => c.method.includes("ceo_approve_cull"))!.args.payload as { case: string }).case).toBe("CASE-1");
  });

  it("will not reject without a reason", async () => {
    draw();
    await open("NDAMA");
    const reject = screen.getByRole("button", { name: "Reject" }) as HTMLButtonElement;
    expect(reject.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Reason, if rejecting"), { target: { value: "Keep her" } });
    expect(reject.disabled).toBe(false);
    fireEvent.click(reject);
    await waitFor(() => expect(sent.some((c) => c.method.includes("reject_cull"))).toBe(true));
  });

  it("approves the sale value on the draft invoice", async () => {
    draw();
    await open("SITA");
    fireEvent.click(screen.getByRole("button", { name: "Approve sale value" }));
    await waitFor(() => expect(sent.some((c) => c.method.includes("ceo_approve_value"))).toBe(true));
  });

  it("offers 'Sign disposal form' only once a signature is drawn", async () => {
    draw();
    await open("APIJA");
    expect(screen.getByText(/invoice SINV-2/)).toBeTruthy();
    const sign = screen.getByRole("button", { name: "Sign disposal form" }) as HTMLButtonElement;
    expect(sign.disabled).toBe(true);
    expect(screen.queryByRole("button", { name: "Reject" })).toBeNull();
  });
});
