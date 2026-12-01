import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/Toast";
import { TooltipProvider } from "@/components/ui/tooltip";

/**
 * The Culling page, actually rendered.
 *
 * A page that compiles is not a page that draws: the two things this catches
 * are a card that throws on an empty board and a chain that offers a button
 * the case is not at yet. Both are one-line mistakes that a type check cannot
 * see and that nobody finds until a farm opens the page.
 */

const board = {
  ok: true,
  animals: [
    {
      name: "A039/26",
      burn_name: "APIJA",
      sex: "Female" as const,
      current_herd: "Lactating group 1",
      breed: "Ayrshire",
      date_of_birth: "2022-04-11",
      image: null,
    },
  ],
  cases: [
    {
      name: "ANI-DISP-2026-00099",
      animal: "A057/22",
      animal_name: "NDAMA",
      herd: "Lactating group 1",
      disposal_date: "2026-09-12",
      disposal_type: "Sold",
      flow: "Sale" as const,
      status: "Awaiting Vet" as const,
      waiting_on: "the vet",
      evidence: "She is below the herd on three of five measures.",
      was_productive: false,
      death_cause: null,
      vet_verdict: null,
      vet_on: null,
      sale_price: 0,
      buyer_name: null,
      gifted_to: null,
    },
  ],
  flagged: [
    { name: "A101/23", burn_name: "SITA", herd: "Lactating group 2", reason: "Three mastitis cases", marked_on: "2026-09-01", marked_by: "x@y.z" },
  ],
  recent: [],
  counts: { awaiting_vet: 1, awaiting_approval: 0, ready_to_post: 0, flagged: 1 },
};

let postReply: Record<string, unknown> | null = null;
const sent: Array<{ method: string; args: Record<string, unknown> }> = [];

vi.mock("@/lib/frappe", async () => {
  const actual = await vi.importActual<typeof import("@/lib/frappe")>("@/lib/frappe");
  return {
    ...actual,
    call: vi.fn(async (method?: string, args?: Record<string, unknown>) => {
      sent.push({ method: method ?? "", args: args ?? {} });
      if (postReply && (method ?? "").includes("post_cull")) return postReply;
      // The signed-in user is linked to an Employee, so posting is not blocked on the operator.
      if (postReply && (method ?? "").includes("employee_options")) return { ok: true, mine: "EMP-0001", employees: [] };
      return board;
    }),
  };
});

const { Culling } = await import("@/pages/Culling");

function draw() {
  return render(
    <TooltipProvider>
      <ToastProvider>
      <Culling />
    </ToastProvider>
    </TooltipProvider>,
  );
}

describe("the culling page", () => {
  beforeEach(() => {
  window.LIVESTOCK = { bootstrap: { roles: ["System Manager"] } };
    vi.clearAllMocks();
    sent.length = 0;
  });

  it("has no old insurance-claim card: the Claims tab replaces it", async () => {
    draw();
    const tab = await waitFor(() => screen.getByRole("tab", { name: /Open a case/ }));
    fireEvent.focus(tab);
    await waitFor(() => expect(screen.getByRole("tab", { name: /Claims/ })).toBeTruthy());
    expect(screen.queryByLabelText("Paid on")).toBeNull();
    expect(screen.queryByRole("button", { name: /Paid in full/ })).toBeNull();
    expect(sent.some((c) => c.method.includes("settle_insurance_claim"))).toBe(false);
  });

  it("tells the farm about the withdrawal warning when a sale is posted", async () => {
    const approved = { ...board.cases[0], name: "ANI-DISP-2026-00100", animal_name: "TOTO",
      status: "Approved", waiting_on: "posting" } as unknown as (typeof board.cases)[number];
    board.cases.unshift(approved);
    postReply = { ok: true, name: approved.name, warnings: ["Inside the withdrawal period until 2026-11-02."] };
    try {
      draw();
      const post = await screen.findByRole("button", { name: "Post it" });
      await waitFor(() => expect((post as HTMLButtonElement).disabled).toBe(false));
      fireEvent.click(post);
      expect(await screen.findByText(/Inside the withdrawal period until/)).toBeTruthy();
    } finally {
      board.cases.shift();
      postReply = null;
    }
  });

  it("draws the queue with the case on it", async () => {
    draw();
    // Twice: once as the row in the queue, once as the heading of the panel it
    // opened. The queue and the case being read are the same page.
    await waitFor(() => expect(screen.getAllByText("NDAMA").length).toBe(2));
    expect(screen.getAllByText(/With the vet/).length).toBeGreaterThan(0);
  });

  it("shows the argument that was made on the day", async () => {
    draw();
    await waitFor(() =>
      expect(screen.getByText("She is below the herd on three of five measures.")).toBeTruthy(),
    );
  });

  it("offers only the verdict, not the approval, on a case still with the vet", async () => {
    // Offering a button the server will refuse is worse than offering none.
    draw();
    await waitFor(() => expect(screen.getByText("Fit for sale")).toBeTruthy());
    expect(screen.queryByText("Approve")).toBeNull();
    expect(screen.queryByText("Post it")).toBeNull();
  });

  it("does not offer 'Recommends disposal' on a sale", async () => {
    draw();
    await waitFor(() => expect(screen.getByText("Fit for sale")).toBeTruthy());
    expect(screen.queryByText("Recommends disposal")).toBeNull();
  });

  it("lists an animal marked for review that has no case yet", async () => {
    draw();
    await waitFor(() => expect(screen.getByText("SITA")).toBeTruthy());
  });

  it("counts what is waiting on whom", async () => {
    draw();
    await waitFor(() => expect(screen.getByText("With the vet")).toBeTruthy());
    expect(screen.getByText("Marked for review")).toBeTruthy();
  });
});
