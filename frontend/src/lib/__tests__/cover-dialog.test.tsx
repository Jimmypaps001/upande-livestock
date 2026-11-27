import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CoverDialog, canEnterCover } from "@/components/animals/CoverDialog";
import * as api from "@/lib/insurance";

vi.mock("@/lib/insurance", async (orig) => ({ ...(await orig<typeof api>()), getCoverForm: vi.fn(), saveAnimalCover: vi.fn() }));

const base = { available: true, asset: "AST-1", policyTypes: ["Miscellaneous", "Theft"], defaultType: "Miscellaneous", insurers: ["Jubilee"] };
const current = {
  policy: "INS-POL-1", policyNumber: "N-9", insurer: "Jubilee", policyType: "Theft", start: "2026-01-01", end: "2026-12-31",
  status: "Active", sumInsured: 90000, premium: 4000, levies: 0, totalPremium: 4000, deductible: 500, notes: "theft",
  premiumLocked: false, animalsOnPolicy: 1, document: { name: "policy.pdf", url: "/private/files/policy.pdf", private: true, kind: "pdf" as const },
};

describe("the insurance cover dialog", () => {
  beforeEach(() => vi.clearAllMocks());

  it("is for the insure roles only", () => {
    expect(canEnterCover(["Livestock Accountant"])).toBe(true);
    expect(canEnterCover(["System Manager"])).toBe(true);
    for (const r of ["Accounts Manager", "Accounts User", "Livestock Manager", "Livestock CEO", "Livestock Vet"]) {
      expect(canEnterCover([r])).toBe(false);
    }
  });

  it("adds cover with a policy document sent as base64", async () => {
    vi.mocked(api.getCoverForm).mockResolvedValue({ ...base, state: "none", current: null } as never);
    vi.mocked(api.saveAnimalCover).mockResolvedValue({ ok: true, policy: "INS-POL-2", document: null } as never);
    const onSaved = vi.fn();
    render(<CoverDialog open onOpenChange={() => {}} animals={["COW 1"]} onSaved={onSaved} />);
    await screen.findByText("Add insurance details");
    await waitFor(() => expect((screen.getByLabelText("Policy type") as HTMLSelectElement).value).toBe("Miscellaneous"));
    fireEvent.change(screen.getByLabelText("Insurer"), { target: { value: "Jubilee" } });
    fireEvent.change(screen.getByLabelText("Policy number"), { target: { value: "N-1" } });
    fireEvent.change(screen.getByLabelText("Cover starts"), { target: { value: "2026-01-01" } });
    fireEvent.change(screen.getByLabelText("Cover ends"), { target: { value: "2026-12-31" } });
    fireEvent.change(screen.getByLabelText("Sum insured"), { target: { value: "80000" } });
    fireEvent.change(screen.getByLabelText("Premium"), { target: { value: "4000" } });
    fireEvent.change(screen.getByLabelText("Deductible"), { target: { value: "500" } });
    const file = new File(["%PDF"], "policy.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByLabelText(/Policy document/), { target: { files: [file] } });
    fireEvent.click(screen.getByRole("button", { name: "Save cover" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    const sent = vi.mocked(api.saveAnimalCover).mock.calls[0][0];
    expect(sent).toMatchObject({ animals: ["COW 1"], insurer: "Jubilee", policy_number: "N-1", sum_insured: 80000, premium: 4000, deductible: 500 });
    expect(sent.file?.name).toBe("policy.pdf");
    expect(sent.file?.content).toBe(btoa("%PDF"));
  });

  it("sends one policy for several animals", async () => {
    vi.mocked(api.getCoverForm).mockResolvedValue({ ...base, state: "none", current: null } as never);
    vi.mocked(api.saveAnimalCover).mockResolvedValue({ ok: true, policy: "P", document: null } as never);
    render(<CoverDialog open onOpenChange={() => {}} animals={["A", "B", "C"]} />);
    await screen.findByText(/One policy covering 3 animals/);
    await waitFor(() => expect((screen.getByLabelText("Policy type") as HTMLSelectElement).value).toBe("Miscellaneous"));
    fireEvent.change(screen.getByLabelText("Insurer"), { target: { value: "Jubilee" } });
    fireEvent.change(screen.getByLabelText("Policy number"), { target: { value: "N-2" } });
    fireEvent.change(screen.getByLabelText("Cover starts"), { target: { value: "2026-01-01" } });
    fireEvent.change(screen.getByLabelText("Cover ends"), { target: { value: "2026-12-31" } });
    fireEvent.click(screen.getByRole("button", { name: "Save cover" }));
    await waitFor(() => expect(api.saveAnimalCover).toHaveBeenCalled());
    expect(vi.mocked(api.saveAnimalCover).mock.calls[0][0].animals).toEqual(["A", "B", "C"]);
  });

  it("edits the existing policy and opens its document in a viewer", async () => {
    vi.mocked(api.getCoverForm).mockResolvedValue({ ...base, state: "insured", current } as never);
    vi.mocked(api.saveAnimalCover).mockResolvedValue({ ok: true, policy: "INS-POL-1", document: null } as never);
    render(<CoverDialog open onOpenChange={() => {}} animals={["COW 1"]} />);
    await screen.findByText("Edit insurance details");
    await waitFor(() => expect((screen.getByLabelText("Policy number") as HTMLInputElement).value).toBe("N-9"));
    fireEvent.click(screen.getByText(/View document/));
    const frame = await screen.findByTestId("policy-pdf");
    expect(frame.getAttribute("src")).toBe("/private/files/policy.pdf");
  });

  it("view mode shows the cover without a save button", async () => {
    vi.mocked(api.getCoverForm).mockResolvedValue({ ...base, state: "insured", current } as never);
    render(<CoverDialog open readOnly onOpenChange={() => {}} animals={["COW 1"]} />);
    await screen.findByText("Insurance cover");
    expect(screen.queryByRole("button", { name: /Save/ })).toBeNull();
  });

  it("shows the server's refusal", async () => {
    vi.mocked(api.getCoverForm).mockResolvedValue({ ...base, state: "none", current: null } as never);
    vi.mocked(api.saveAnimalCover).mockResolvedValue({ error: "Policy number N-1 already exists" } as never);
    render(<CoverDialog open onOpenChange={() => {}} animals={["COW 1"]} />);
    await screen.findByText("Add insurance details");
    fireEvent.change(screen.getByLabelText("Insurer"), { target: { value: "J" } });
    fireEvent.change(screen.getByLabelText("Policy number"), { target: { value: "N-1" } });
    fireEvent.change(screen.getByLabelText("Cover starts"), { target: { value: "2026-01-01" } });
    fireEvent.change(screen.getByLabelText("Cover ends"), { target: { value: "2026-12-31" } });
    fireEvent.click(screen.getByRole("button", { name: "Save cover" }));
    expect(await screen.findByText(/already exists/)).toBeTruthy();
  });
});
