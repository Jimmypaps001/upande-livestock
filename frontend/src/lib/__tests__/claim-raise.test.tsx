import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/Toast";
import { TooltipProvider } from "@/components/ui/tooltip";

/** Opening a case: the insurance route is offered only for an animal under cover. */

const animals = [
  { name: "A1/22", burn_name: "INSURED", sex: "Female" as const, current_herd: "Lactating group 1", breed: "Ayrshire", date_of_birth: "2022-03-04", image: null },
  { name: "A2/22", burn_name: "BARE", sex: "Female" as const, current_herd: "Lactating group 1", breed: "Ayrshire", date_of_birth: "2022-03-04", image: null },
];

const evidence = (cover: unknown) => ({
  ok: true, animal: "A1/22", name: "INSURED", herd: "Lactating group 1", status: "Active", measures: [], below: 0, measured: 0,
  was_productive: false, case: "No figures.", book_value: 0, is_capitalised: true, asset: "AST-1", policy: null, cover,
});

vi.mock("@/lib/frappe", async () => {
  const actual = await vi.importActual<typeof import("@/lib/frappe")>("@/lib/frappe");
  return {
    ...actual,
    call: vi.fn(async (method?: string, args?: Record<string, unknown>) => {
      if (method?.includes("cull_board")) {
        return { ok: true, animals, cases: [], flagged: [], recent: [], open_claims: [], counts: { awaiting_vet: 0, awaiting_approval: 0, ready_to_post: 0, flagged: 0 } };
      }
      if (method?.includes("cull_evidence")) {
        return args?.animal === "A1/22" ? evidence({ state: "insured", sumInsured: 100000 }) : evidence({ state: "none", sumInsured: null });
      }
      if (method?.includes("raise_cull")) return { ok: true, name: "ANI-DISP-9", status: "Draft" };
      return { ok: true };
    }),
  };
});

const { Culling } = await import("@/pages/Culling");

afterEach(cleanup);

describe("the insurance claim route when opening a case", () => {
  async function open() {
    render(
      <TooltipProvider>
        <ToastProvider>
          <Culling />
        </ToastProvider>
      </TooltipProvider>,
    );
    fireEvent.focus(await waitFor(() => screen.getByRole("tab", { name: /Open a case/ })));
    await waitFor(() => expect(screen.getByText("Which animal")).toBeTruthy());
  }

  it("is offered for an insured animal and not for an uninsured one", async () => {
    await open();
    fireEvent.click(await waitFor(() => screen.getByText("INSURED")));
    await waitFor(() => expect(screen.getByText("Claim the insurance")).toBeTruthy());
    fireEvent.click(screen.getByText("BARE"));
    await waitFor(() => expect(screen.queryByText("Claim the insurance")).toBeNull());
  });

  it("opens the case as a claim proposal for the CEO", async () => {
    await open();
    fireEvent.click(await waitFor(() => screen.getByText("INSURED")));
    fireEvent.click(await waitFor(() => screen.getByText("Claim the insurance")));
    await waitFor(() => expect(screen.getByText(/Insured for 100,000\.00/)).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /Open the case/ }));
    const { call } = await import("@/lib/frappe");
    await waitFor(() => {
      const raised = (call as unknown as { mock: { calls: unknown[][] } }).mock.calls.find((c) => String(c[0]).includes("raise_cull"));
      expect(raised).toBeTruthy();
      expect(((raised![1] as { payload: Record<string, unknown> }).payload).flow).toBe("Claim");
    });
  });
});
