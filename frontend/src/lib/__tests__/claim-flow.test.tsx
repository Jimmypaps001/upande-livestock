import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/Toast";
import { TooltipProvider } from "@/components/ui/tooltip";

/**
 * The insurance claim routes on the Culling page, rendered.
 *
 * What is protected: each step shows ONLY to the role that can take it (the accountant claims and settles,
 * the manager salvages, the CEO signs), the claim amount reads sum insured minus salvage, and the one claims
 * list lives on this page now that the separate loss screens are gone.
 */

type AnyCase = Record<string, unknown>;

const stats = { awaiting_vet: 0, awaiting_approval: 0, ready_to_post: 0, flagged: 0, claims: 1 };

const claimInfo = {
  name: "INS-CLM-1", status: "Recorded", docstatus: 0, loss_treatment: "Total Loss", incident_type: "Death / Mortality",
  amount_claimed: 100000, amount_approved: null, amount_received: null, outstanding_amount: null,
  insurer: "ZZ", policy_number: "P1", missing_documents: ["Vet report"], url: "/app/insurance-claim/INS-CLM-1",
};

const kase = (over: AnyCase): AnyCase => ({
  name: "ANI-DISP-1", animal: "A1/22", animal_name: "NDAMA", herd: "Lactating group 1", disposal_date: "2026-11-27",
  disposal_type: "Condemned", flow: "Claim", status: "Awaiting Claim", waiting_on: "the accountant", evidence: "Below the herd.",
  was_productive: false, death_cause: null, vet_verdict: "Recommends disposal", vet_on: "2026-11-26", sale_price: 0,
  buyer_name: null, gifted_to: null, sum_insured: 100000, salvage: false, claim: null, claim_info: null, ...over,
});

let cases: AnyCase[] = [];
const sent: Array<{ method: string; args: Record<string, unknown> }> = [];

vi.mock("@/lib/frappe", async () => {
  const actual = await vi.importActual<typeof import("@/lib/frappe")>("@/lib/frappe");
  return {
    ...actual,
    call: vi.fn(async (method?: string, args?: Record<string, unknown>) => {
      sent.push({ method: method ?? "", args: args ?? {} });
      if (method?.includes("cull_board")) {
        return { ok: true, animals: [], cases, flagged: [], recent: [], open_claims: [], counts: stats };
      }
      if (method?.includes("disposal_claims")) {
        return {
          ok: true, incident_types: ["Death / Mortality", "Injury"], default_incident_type: "Death / Mortality",
          claims: [{
            case: "ANI-DISP-1", animal: "A1/22", animal_name: "NDAMA", disposal_date: "2026-11-27", status: "Insurance Claimed",
            salvage: true, sum_insured: 100000, docstatus: 0, claim: "INS-CLM-1", claim_status: "Recorded",
            loss_treatment: "Impairment", amount_claimed: 70000, amount_approved: 0, amount_received: 0,
            outstanding_amount: 0, missing_documents: [],
          }],
        };
      }
      return { ok: true, name: "ANI-DISP-1", status: "Insurance Claimed" };
    }),
  };
});

const { Culling } = await import("@/pages/Culling");

/** Sign in with a role and the capability map the server would send it (what each role is shown). */
const FLAGS: Record<string, Record<string, boolean>> = {
  "Livestock Accountant": { cull_claim: true },
  "Livestock Manager": { cull_manager: true },
  "Livestock Vet": { cull_vet: true },
  "Livestock CEO": { cull_ceo: true },
};
const as = (...roles: string[]) => {
  const flags = Object.assign({ cull_claim: false, cull_manager: false, cull_vet: false, cull_ceo: false }, ...roles.map((r) => FLAGS[r]));
  const can = { read: { "Livestock Disposal": true, Animal: true }, create: {}, write: { "Livestock Disposal": roles.some((r) => r !== "Livestock Accountant") }, ...flags };
  (window as unknown as { LIVESTOCK: unknown }).LIVESTOCK = { bootstrap: { roles, user: "u@x.y", can } };
};

const draw = () =>
  render(
    <TooltipProvider>
      <ToastProvider>
        <Culling />
      </ToastProvider>
    </TooltipProvider>,
  );

const ready = async () => waitFor(() => expect(screen.getAllByText("NDAMA").length).toBeGreaterThan(0));

describe("an insured animal's claim, on the Culling page", () => {
  beforeEach(() => {
    sent.length = 0;
  });
  afterEach(() => {
    cleanup();
    delete (window as unknown as { LIVESTOCK?: unknown }).LIVESTOCK;
  });

  it("after the vet, the accountant may claim the insurer or record that the insurer confirmed the death", async () => {
    cases = [kase({})];
    as("Livestock Accountant");
    draw();
    await ready();
    await waitFor(() => expect(screen.getByTestId("claim-fork")).toBeTruthy());
    expect(screen.getByText("Claim the insurer")).toBeTruthy();
    expect(screen.getByText("Insurer confirms she died")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Raise the claim" }));
    await waitFor(() => expect(sent.some((c) => c.method.includes("raise_disposal_claim"))).toBe(true));
    expect((sent.find((c) => c.method.includes("raise_disposal_claim"))!.args.payload as AnyCase).case).toBe("ANI-DISP-1");
  });

  it("hides the claim buttons from everyone who is not the accountant", async () => {
    cases = [kase({})];
    for (const who of [["Livestock Manager"], ["Livestock Vet"], ["Livestock CEO"]]) {
      as(...who);
      draw();
      await ready();
      expect(screen.queryByTestId("claim-fork"), who.join()).toBeNull();
      expect(screen.queryByRole("button", { name: "Raise the claim" }), who.join()).toBeNull();
      expect(screen.getByText(/It is with the accountant/)).toBeTruthy();
      cleanup();
    }
  });

  it("records the insurer's confirmed death with a cause from the fixed list", async () => {
    cases = [kase({})];
    as("Livestock Accountant");
    draw();
    await ready();
    fireEvent.click(await waitFor(() => screen.getByText("Insurer confirms she died")));
    fireEvent.click(screen.getByRole("button", { name: "Record the death" }));
    await waitFor(() => expect(sent.some((c) => c.method.includes("confirm_insurer_death"))).toBe(true));
    const p = sent.find((c) => c.method.includes("confirm_insurer_death"))!.args.payload as AnyCase;
    expect(p.death_cause).toBe("Disease — mastitis");
  });

  it("offers Salvage only to the manager and a claim without salvage only to the accountant", async () => {
    cases = [kase({ status: "Death Confirmed", death_cause: "Unknown" })];
    as("Livestock Manager");
    draw();
    await ready();
    expect(screen.getByRole("button", { name: "Salvage her" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Claim without salvage" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Salvage her" }));
    await waitFor(() => expect(sent.some((c) => c.method.includes("start_salvage"))).toBe(true));
    cleanup();
    as("Livestock Accountant");
    draw();
    await ready();
    expect(screen.getByRole("button", { name: "Claim without salvage" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Salvage her" })).toBeNull();
  });

  it("records the insurer's decision on a claim, for the accountant only", async () => {
    cases = [kase({ status: "Insurance Claimed", claim: "INS-CLM-1", claim_info: claimInfo })];
    as("Livestock Accountant");
    draw();
    await ready();
    expect(screen.getByText(/Papers still to attach: Vet report/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Amount the insurer approved"), { target: { value: "90000" } });
    fireEvent.click(screen.getByRole("button", { name: "Insurer approved" }));
    await waitFor(() => expect(sent.some((c) => c.method.includes("settle_disposal_claim"))).toBe(true));
    const p = sent.find((c) => c.method.includes("settle_disposal_claim"))!.args.payload as AnyCase;
    expect([p.decision, p.amount_approved]).toEqual(["Approved", 90000]);
    cleanup();
    as("Livestock Manager");
    draw();
    await ready();
    expect(screen.queryByRole("button", { name: "Insurer approved" })).toBeNull();
    expect(screen.getByTestId("claimed")).toBeTruthy();
  });

  it("a rejection needs the insurer's reason", async () => {
    cases = [kase({ status: "Insurance Claimed", claim: "INS-CLM-1", claim_info: claimInfo })];
    as("Livestock Accountant");
    draw();
    await ready();
    const reject = screen.getByRole("button", { name: "Insurer rejected" }) as HTMLButtonElement;
    expect(reject.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Why the insurer rejected it"), { target: { value: "Lapsed" } });
    expect(reject.disabled).toBe(false);
  });

  it("a salvage reads the claim as the sum insured less the sale, and the accountant raises it", async () => {
    cases = [kase({
      status: "Awaiting Payment", salvage: true, approved_value: 30000, claim_amount: 70000, sales_invoice: "SINV-1",
      invoice: { invoice: "SINV-1", docstatus: 0, status: "Draft", grand_total: 30000, outstanding: 30000, paid: false },
    })];
    as("Livestock Accountant");
    draw();
    await ready();
    const box = await waitFor(() => screen.getByTestId("salvage-claim"));
    expect(box.textContent).toMatch(/100,000\.00/);
    expect(box.textContent).toMatch(/30,000\.00/);
    expect(box.textContent).toMatch(/70,000\.00/);
    fireEvent.click(screen.getByRole("button", { name: /Raise the claim \(70,000\.00\)/ }));
    await waitFor(() => expect(sent.some((c) => c.method.includes("raise_disposal_claim"))).toBe(true));
  });

  it("the vet's only verdict on an insured animal is to recommend disposal", async () => {
    cases = [kase({ status: "Awaiting Vet", vet_verdict: null })];
    as("Livestock Vet");
    draw();
    await ready();
    expect(screen.getByRole("button", { name: "Recommends disposal" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Fit for sale" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Not fit for sale" })).toBeNull();
  });

  it("a claim case with no sale tells the CEO there is no delivery note", async () => {
    cases = [kase({ status: "Awaiting CEO Signature", claim: "INS-CLM-1", claim_info: { ...claimInfo, status: "Approved" } })];
    as("Livestock Manager");
    draw();
    await ready();
    expect(screen.getByText(/no delivery note/)).toBeTruthy();
  });

  it("lists every claim on the Claims tab, the one place for them", async () => {
    cases = [kase({})];
    as("Livestock Manager");
    draw();
    const tab = await waitFor(() => screen.getByRole("tab", { name: "Claims" }));
    fireEvent.focus(tab);
    await waitFor(() => expect(screen.getByText("INS-CLM-1")).toBeTruthy());
    expect(screen.getByText("Salvaged (Impairment)")).toBeTruthy();
    expect(screen.getByText("70,000")).toBeTruthy();
  });
});
