import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/Toast";
import { TooltipProvider } from "@/components/ui/tooltip";

/**
 * Sending a case to the CEO stands even when her email cannot go: the page says it was
 * sent, and then says why no email left (the server's `mail_warning`), so the manager can
 * tell the CEO another way.
 */

const board = {
  ok: true,
  animals: [],
  cases: [
    {
      name: "ANI-DISP-2026-00200", animal: "A057/22", animal_name: "NDAMA", herd: "Lactating group 1",
      disposal_date: "2026-12-01", disposal_type: "Sold", flow: "Sale" as const, status: "Draft" as const,
      waiting_on: "the manager", evidence: "Low yield", was_productive: false, death_cause: null, vet_verdict: null,
      vet_on: null, sale_price: 0, buyer_name: null, gifted_to: null,
    },
  ],
  flagged: [],
  recent: [],
  counts: { awaiting_vet: 0, awaiting_approval: 0, ready_to_post: 0, flagged: 0 },
};

const WARNING = "No outgoing email account is set up on this site, so no email went.";

vi.mock("@/lib/frappe", async () => {
  const actual = await vi.importActual<typeof import("@/lib/frappe")>("@/lib/frappe");
  return {
    ...actual,
    call: vi.fn(async (method?: string) => {
      if (method?.includes("send_for_ceo_approval"))
        return { ok: true, sent: ["ANI-DISP-2026-00200"], status: "Awaiting CEO", told: ["ceo@x.y"], emailed: [], mail_warning: WARNING };
      return board;
    }),
  };
});

const { Culling } = await import("@/pages/Culling");

describe("sending a case to the CEO", () => {
  it("says it was sent, and warns when the email could not go", async () => {
    render(
      <TooltipProvider>
        <ToastProvider>
          <Culling />
        </ToastProvider>
      </TooltipProvider>,
    );
    fireEvent.click(await waitFor(() => screen.getByRole("button", { name: "Send for approval" })));
    await waitFor(() => expect(screen.getByText("Sent to the CEO for approval.")).toBeTruthy());
    expect(screen.getByText(WARNING)).toBeTruthy();
  });
});
