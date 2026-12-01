import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/Toast";
import { TooltipProvider } from "@/components/ui/tooltip";

/**
 * The CEO's Approvals page, rendered: the three groups, what a card shows, the
 * one button each step offers, reject-with-reason, and the empty and loading states.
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
  proposed_by: "Mary Wanjiru", proposed_on: "2026-11-27 09:00:00", flow: "Sale",
  links: [{ label: "Case CASE-1", url: "/app/livestock-disposal/CASE-1" }, { label: "Animal record", url: "/app/animal/NDAMA" }],
};

let board: { ok: boolean; counts: Record<string, number>; items: unknown[] } = { ok: true, counts: {}, items: [] };
const full = {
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

function card(name: string) {
  return screen.getAllByTestId("approval-row").find((c) => within(c).queryByText(name)) as HTMLElement;
}

describe("the Approvals page", () => {
  beforeEach(() => {
    sent.length = 0;
    board = full;
  });
  afterEach(cleanup);

  it("groups what waits by step, with a count for each", async () => {
    draw();
    await waitFor(() => expect(screen.getByText("NDAMA")).toBeTruthy());
    expect(screen.getByText(/Proposed for culling \(1\)/)).toBeTruthy();
    expect(screen.getByText(/Sale value to approve \(1\)/)).toBeTruthy();
    expect(screen.getByText(/Signatures \(1\)/)).toBeTruthy();
    expect(within(screen.getByTestId("approval-summary")).getAllByRole("link")).toHaveLength(3);
  });

  it("shows photo, tag, reason, proposer and date on the card without opening it", async () => {
    draw();
    await waitFor(() => expect(screen.getByText("NDAMA")).toBeTruthy());
    const c = card("NDAMA");
    expect(within(c).getByAltText("NDAMA")).toBeTruthy();
    expect(within(c).getByText(/Tag T1/)).toBeTruthy();
    expect(within(c).getByText("Low yield")).toBeTruthy();
    expect(within(c).getByTestId("proposed").textContent).toMatch(/Mary Wanjiru · 27 Nov 2026, 09:00/);
    expect(within(c).getByText("18 kg/day (herd avg)")).toBeTruthy();
  });

  it("links the records behind the case", async () => {
    draw();
    await waitFor(() => expect(screen.getByText("NDAMA")).toBeTruthy());
    const link = within(card("NDAMA")).getByRole("link", { name: /Animal record/ }) as HTMLAnchorElement;
    expect(link.getAttribute("href")).toBe("/app/animal/NDAMA");
  });

  it("opens the cost breakdown and the trail on demand", async () => {
    draw();
    await waitFor(() => expect(screen.getByText("NDAMA")).toBeTruthy());
    const c = card("NDAMA");
    expect(within(c).queryByText(/Daily cost against daily output/)).toBeNull();
    fireEvent.click(within(c).getByRole("button", { name: /Cost breakdown and trail/ }));
    expect(within(c).getByText(/Milk income: 280.00 per day/)).toBeTruthy();
    expect(within(c).getByText("Sent for approval")).toBeTruthy();
  });

  it("puts the money on the card for the sale value and the signature", async () => {
    draw();
    await waitFor(() => expect(screen.getByText("SITA")).toBeTruthy());
    expect(within(card("SITA")).getByTestId("approval-value").textContent).toMatch(/Sale value.*80,000.00/);
    expect(within(card("APIJA")).getByTestId("approval-value").textContent).toMatch(/Sale amount.*90,000.00/);
    expect(within(card("NDAMA")).queryByTestId("approval-value")).toBeNull();
  });

  it("confirms and approves for culling with one button", async () => {
    draw();
    await waitFor(() => expect(screen.getByText("NDAMA")).toBeTruthy());
    fireEvent.click(within(card("NDAMA")).getByRole("button", { name: /Confirm & approve for culling/ }));
    await waitFor(() => expect(sent.some((c) => c.method.includes("ceo_approve_cull"))).toBe(true));
    expect((sent.find((c) => c.method.includes("ceo_approve_cull"))!.args.payload as { case: string }).case).toBe("CASE-1");
  });

  it("will not reject without a reason", async () => {
    draw();
    await waitFor(() => expect(screen.getByText("NDAMA")).toBeTruthy());
    const c = card("NDAMA");
    fireEvent.click(within(c).getByRole("button", { name: /Reject/ }));
    const reject = within(c).getByRole("button", { name: "Reject" }) as HTMLButtonElement;
    expect(reject.disabled).toBe(true);
    fireEvent.change(within(c).getByLabelText("Why are you rejecting it?"), { target: { value: "Keep her" } });
    expect(reject.disabled).toBe(false);
    fireEvent.click(reject);
    await waitFor(() => expect(sent.some((x) => x.method.includes("reject_cull"))).toBe(true));
    expect((sent.find((x) => x.method.includes("reject_cull"))!.args.payload as { reason: string }).reason).toBe("Keep her");
  });

  it("approves the sale value on the draft invoice", async () => {
    draw();
    await waitFor(() => expect(screen.getByText("SITA")).toBeTruthy());
    fireEvent.click(within(card("SITA")).getByRole("button", { name: "Approve sale value" }));
    await waitFor(() => expect(sent.some((c) => c.method.includes("ceo_approve_value"))).toBe(true));
  });

  it("offers 'Sign disposal form' only once a signature is drawn, and no reject", async () => {
    draw();
    await waitFor(() => expect(screen.getByText("APIJA")).toBeTruthy());
    const c = card("APIJA");
    expect(within(c).getByText(/invoice SINV-2/)).toBeTruthy();
    const sign = within(c).getByRole("button", { name: "Sign disposal form" }) as HTMLButtonElement;
    expect(sign.disabled).toBe(true);
    expect(within(c).queryByRole("button", { name: /Reject/ })).toBeNull();
  });

  it("says plainly when nothing is waiting", async () => {
    board = { ok: true, counts: {}, items: [] };
    draw();
    await waitFor(() => expect(screen.getByTestId("approvals-empty")).toBeTruthy());
    expect(screen.getByText("Nothing is waiting for you")).toBeTruthy();
  });

  it("shows a loading state before the list arrives", () => {
    draw();
    expect(screen.getByTestId("approvals-loading")).toBeTruthy();
  });
});
