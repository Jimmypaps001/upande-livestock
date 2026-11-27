import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Insurance, matches } from "@/pages/Insurance";
import * as api from "@/lib/insurance";
import { viewPermitted } from "@/lib/roles";
import { TooltipProvider } from "@/components/ui/tooltip";

vi.mock("@/lib/insurance", async (orig) => ({
  ...(await orig<typeof api>()),
  getInsuranceOverview: vi.fn(),
  getCoverForm: vi.fn(),
  saveAnimalCover: vi.fn(),
}));

const row = (o: Partial<api.InsuranceRow>): api.InsuranceRow => ({
  id: "A1", name: "A1", sex: "Female", herd: "H", retired: false, asset: "AST", state: "none", policy: null,
  policyNumber: null, insurer: null, start: null, end: null, daysLeft: null, sumInsured: null, document: null,
  claims: 0, claimedAmount: 0, ...o,
});
const data = {
  ok: true,
  available: true,
  stats: { insured: 2, notInsured: 3, noAsset: 1, expiring: 1, claimsOpen: 2, claimsSettled: 4, claimedAmount: 150000, receivedAmount: 90000, premiums: 12000, policies: 2, expiringDays: 30 },
  rows: [
    row({ id: "N1" }),
    row({ id: "N2" }),
    row({ id: "I1", state: "insured", insurer: "Jubilee", policyNumber: "P1", end: "2027-01-01", document: { name: "p.pdf", url: "/private/files/p.pdf", private: true, kind: "pdf" } }),
    row({ id: "E1", state: "expiring", end: "2026-12-05", daysLeft: 8, insurer: "Jubilee", policyNumber: "P1" }),
    row({ id: "C1", state: "none", claims: 1, claimedAmount: 50000 }),
  ],
};

const as = (roles: string[]) => {
  (window as unknown as { LIVESTOCK: unknown }).LIVESTOCK = { bootstrap: { roles, can: null } };
};

const renderPage = () => render(<TooltipProvider><Insurance /></TooltipProvider>);

describe("the Insurance page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    as(["Livestock Accountant"]);
    vi.mocked(api.getInsuranceOverview).mockResolvedValue(data as never);
    vi.mocked(api.getCoverForm).mockResolvedValue({ available: true, asset: "AST", state: "none", current: null, policyTypes: ["Theft"], defaultType: "Theft", insurers: [] } as never);
  });

  it("shows the stats", async () => {
    renderPage();
    await screen.findByTestId("stat-Insured");
    expect(within(screen.getByTestId("stat-Not insured")).getByText("3")).toBeTruthy();
    expect(within(screen.getByTestId("stat-Expiring soon")).getByText("1")).toBeTruthy();
    expect(within(screen.getByTestId("stat-Claims open")).getByText("2")).toBeTruthy();
    expect(within(screen.getByTestId("stat-Claims settled")).getByText("4")).toBeTruthy();
    expect(within(screen.getByTestId("stat-Claimed")).getByText("150,000")).toBeTruthy();
    expect(within(screen.getByTestId("stat-Premiums")).getByText("12,000")).toBeTruthy();
  });

  it("filters the list", async () => {
    renderPage();
    await screen.findByTestId("row-N1");
    fireEvent.click(screen.getByRole("button", { name: "Insured" }));
    expect(screen.getByTestId("row-I1")).toBeTruthy();
    expect(screen.getByTestId("row-E1")).toBeTruthy();
    expect(screen.queryByTestId("row-N1")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Claimed" }));
    expect(screen.getByTestId("row-C1")).toBeTruthy();
    expect(screen.queryByTestId("row-I1")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Expiring" }));
    expect(screen.getByTestId("row-E1")).toBeTruthy();
    expect(matches(row({ state: "expired" }), "not")).toBe(true);
  });

  it("opens the document viewer from the list", async () => {
    renderPage();
    const r = await screen.findByTestId("row-I1");
    fireEvent.click(within(r).getByText("View document"));
    expect((await screen.findByTestId("policy-pdf")).getAttribute("src")).toBe("/private/files/p.pdf");
  });

  it("adds one cover for several selected animals", async () => {
    vi.mocked(api.saveAnimalCover).mockResolvedValue({ ok: true, policy: "P", document: null } as never);
    renderPage();
    await screen.findByTestId("row-N1");
    fireEvent.click(screen.getByLabelText("Select N1"));
    fireEvent.click(screen.getByLabelText("Select N2"));
    fireEvent.click(screen.getByRole("button", { name: /Add insurance cover for 2 selected/ }));
    await screen.findByText(/One policy covering 2 animals/);
    await waitFor(() => expect((screen.getByLabelText("Policy type") as HTMLSelectElement).value).toBe("Theft"));
    fireEvent.change(screen.getByLabelText("Insurer"), { target: { value: "J" } });
    fireEvent.change(screen.getByLabelText("Policy number"), { target: { value: "N" } });
    fireEvent.change(screen.getByLabelText("Cover starts"), { target: { value: "2026-01-01" } });
    fireEvent.change(screen.getByLabelText("Cover ends"), { target: { value: "2026-12-31" } });
    fireEvent.click(screen.getByRole("button", { name: "Save cover" }));
    await waitFor(() => expect(api.saveAnimalCover).toHaveBeenCalled());
    expect(vi.mocked(api.saveAnimalCover).mock.calls[0][0].animals).toEqual(["N1", "N2"]);
  });

  it("is read-only for a Livestock Manager: stats, list, View and View document, no add or edit", async () => {
    as(["Livestock Manager"]);
    renderPage();
    const r = await screen.findByTestId("row-I1");
    expect(screen.getByTestId("stat-Insured")).toBeTruthy();
    expect(within(r).getByText("View")).toBeTruthy();
    expect(within(r).getByText("View document")).toBeTruthy();
    expect(screen.queryByText("Add insurance cover")).toBeNull();
    expect(screen.queryByText("Edit")).toBeNull();
    expect(screen.queryByLabelText("Select N1")).toBeNull();
    expect(screen.queryByRole("button", { name: /Add insurance cover for/ })).toBeNull();
    fireEvent.click(within(r).getByText("View"));
    await screen.findByText("Insurance cover");
    expect(screen.queryByRole("button", { name: /Save/ })).toBeNull();
  });

  it("is open to whoever can read animals, and hidden from those who cannot", () => {
    expect(viewPermitted("insurance", { read: { Animal: true }, create: {}, write: {} } as never)).toBe(true);
    expect(viewPermitted("insurance", { read: { Animal: false }, create: {}, write: {} } as never)).toBe(false);
  });

  it("leaves animals that left the farm out of the list, and offers no add on them", async () => {
    vi.mocked(api.getInsuranceOverview).mockResolvedValue({
      ...data,
      rows: [row({ id: "N1" }), row({ id: "G1", retired: true, state: "none", claims: 1, claimedAmount: 10 })],
    } as never);
    renderPage();
    await screen.findByTestId("row-N1");
    expect(screen.queryByTestId("row-G1")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Claimed" }));
    expect(screen.queryByTestId("row-G1")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Left the farm" }));
    const g = screen.getByTestId("row-G1");
    expect(screen.queryByTestId("row-N1")).toBeNull();
    expect(within(g).queryByText("Add insurance cover")).toBeNull();
    expect(screen.queryByLabelText("Select G1")).toBeNull();
    expect(matches(row({ retired: true }), "not")).toBe(false);
  });

  it("shows 50 at a time, with Show more, and keeps the selection across pages", async () => {
    const many = Array.from({ length: 120 }, (_, i) => row({ id: `M${String(i).padStart(3, "0")}` }));
    vi.mocked(api.getInsuranceOverview).mockResolvedValue({ ...data, rows: many } as never);
    renderPage();
    await screen.findByTestId("row-M000");
    expect(screen.getAllByTestId(/^row-/)).toHaveLength(50);
    expect(screen.getByText("Showing 50 of 120")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Select M001"));
    fireEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(screen.getAllByTestId(/^row-/)).toHaveLength(100);
    fireEvent.click(screen.getByLabelText("Select M060"));
    expect(screen.getByRole("button", { name: /Add insurance cover for 2 selected/ })).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Select all shown"));
    expect(screen.getByRole("button", { name: /Add insurance cover for 100 selected/ })).toBeTruthy();
  });
});
