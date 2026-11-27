import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/Toast";

const photos = [
  { name: "f3", url: "/files/c.png", thumb: "/files/c_thumb.jpg", date: "2026-10-03 09:00:00", source: "Profile", ref_doctype: "Animal", ref_name: "A1", caption: "flank", uploaded_by: "Ann" },
  { name: "f2", url: "/files/b.png", thumb: null, date: "2026-10-02 09:00:00", source: "Profile", ref_doctype: "Animal", ref_name: "A1", caption: "", uploaded_by: "Ann" },
  { name: "f1", url: "/files/a.png", thumb: null, date: "2026-09-01 09:00:00", source: "Birth", ref_doctype: "Livestock Event", ref_name: "EV-1", caption: "", uploaded_by: "Bob" },
];
const calls: Array<[string, Record<string, unknown>]> = [];
const call = vi.fn(async (method: string, args: Record<string, unknown>) => {
  calls.push([method, args]);
  return method.endsWith("animal_gallery") ? { ok: true, photos } : { ok: true };
});
let uploads = 0;
const manager = { value: true };
vi.mock("@/lib/frappe", async () => {
  const actual = await vi.importActual<typeof import("@/lib/frappe")>("@/lib/frappe");
  return { ...actual, call, uploadFile: vi.fn(async () => ({ file_url: `/files/new-${++uploads}.png` })) };
});
vi.mock("@/lib/can", () => ({ can: { flag: () => manager.value } }));

const { PhotoGallery } = await import("@/components/animals/PhotoGallery");
const draw = (ui: React.ReactElement) => render(<ToastProvider>{ui}</ToastProvider>);

describe("the photo gallery", () => {
  it("shows a grid of thumbnails and marks the profile photo", async () => {
    draw(<PhotoGallery animal="A1" profileUrl="/files/c.png" />);
    await waitFor(() => expect(screen.getAllByRole("button", { name: /photo, / })).toHaveLength(3));
    expect(screen.getByText("Profile")).toBeTruthy();
    expect(document.querySelector("img[src='/files/c_thumb.jpg']")).toBeTruthy();
  });

  it("adds several photos at once as gallery photos (never as the profile one)", async () => {
    calls.length = 0;
    draw(<PhotoGallery animal="A1" profileUrl="/files/c.png" />);
    await waitFor(() => screen.getByLabelText("Choose photos"));
    const files = [1, 2, 3].map((i) => new File(["x"], `p${i}.png`, { type: "image/png" }));
    fireEvent.change(screen.getByLabelText("Choose photos"), { target: { files } });
    await waitFor(() => expect(screen.getByText("3 photos added.")).toBeTruthy());
    const adds = calls.filter(([m]) => m.endsWith("add_animal_photo"));
    expect(adds).toHaveLength(3);
    expect(adds.every(([, a]) => a.context === "gallery")).toBe(true);
  });

  it("opens a lightbox that steps through the photos, sets one as profile and deletes one", async () => {
    calls.length = 0;
    vi.spyOn(window, "confirm").mockReturnValue(true);
    draw(<PhotoGallery animal="A1" profileUrl="/files/c.png" />);
    await waitFor(() => screen.getAllByRole("button", { name: /photo, / }));
    fireEvent.click(screen.getAllByRole("button", { name: /photo, / })[0]);
    expect(screen.getByText(/1 \/ 3/)).toBeTruthy();
    fireEvent.click(screen.getByText("Older"));
    expect(screen.getByText(/2 \/ 3/)).toBeTruthy();
    fireEvent.keyDown(window, { key: "ArrowRight" });
    expect(screen.getByText(/3 \/ 3/)).toBeTruthy();
    fireEvent.click(screen.getByText("Delete"));
    await waitFor(() => expect(calls.some(([m, a]) => m.endsWith("delete_animal_photo") && a.file === "f1")).toBe(true));
    await waitFor(() => expect(screen.queryByText("Older")).toBeNull());
    fireEvent.click(screen.getAllByRole("button", { name: /photo, / })[1]);
    fireEvent.click(screen.getByText("Set as profile photo"));
    await waitFor(() => expect(calls.some(([m, a]) => m.endsWith("set_animal_profile_photo") && a.file === "f2")).toBe(true));
  });

  it("offers no delete to anyone but a manager", async () => {
    manager.value = false;
    draw(<PhotoGallery animal="A1" />);
    await waitFor(() => screen.getAllByRole("button", { name: /photo, / }));
    fireEvent.click(screen.getAllByRole("button", { name: /photo, / })[1]);
    expect(screen.queryByText("Delete")).toBeNull();
    manager.value = true;
  });
});
